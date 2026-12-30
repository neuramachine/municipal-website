"""Derived year lookup. Never used for admission, proof of coverage or decision eligibility."""
from collections import Counter
from contextlib import closing, nullcontext
import json
import re
import sqlite3

import ledger as L
from batch_candidate import date_index


def publication(result):
    """Keep one corroborated publication observation, never infer issuance from it."""
    from batch_candidate import agent_review as review
    readings=result.get('readings',{})
    votes=[]
    for stage in ('initial','independent'):
        observations=readings.get(stage,{}).get('rows',{}).get('date',{}).get('observations',[])
        candidates=[o for o in observations if o.get('function')=='publication']
        if len(candidates)!=1:
            return None
        o=candidates[0]
        value=o.get('normalized','')
        refs=o.get('refs',[])
        if o.get('error') or not refs or not re.fullmatch(r'\d{4}-\d\d-\d\d',value):
            return None
        # Publication of a record cannot predate the sitting or its issue.
        if any(value<stamp for k,stamp in result['label'].get('dates',{}).items()
               if k in ('meeting','issued')):
            return None
        literal=o.get('printed','')
        # PDF text can present an entire day-month-year token in reverse reading order.
        parts=re.findall(r'\d+|[^\W\d_]+',literal)
        reverse=(len(parts)==3 and parts[0]==value[:4] and parts[1].isalpha()
                 and parts[2].isdigit() and review.printed_day(value,' '.join(reversed(parts))))
        if not (review.printed_day(value,literal) or reverse):
            return None
        # A cited act or a timetable can have its own publication date. Require
        # an independent link to this edition in both accepted title citations.
        title=readings[stage]['rows'].get('title',{})
        if (title.get('status')!='supported' or title.get('value')!=result['label'].get('title')
                or not re.search(r'(?<!\d)'+value[:4]+r'(?!\d)',title['value'])):
            return None
        votes.append((value,set(refs).intersection(title.get('evidence',{}))))
    if votes[0][0]==votes[1][0] and votes[0][1]&votes[1][1]:
        return votes[0][0]


def projection(meta,result):
    dates=meta.get('verified_source_dates') or {}
    years=set(meta.get('catalog_year_strings') or [])
    roles={k:[v] for k,v in dates.items() if k in ('issued','meeting','reporting','edition') and v}
    if published:=publication(result):
        roles['publication']=[published]
    for group in meta.get('information_dates',[]):
        # Preserve the precision and role of accepted information, including document
        # dates that the content-year selector deliberately omits from scope checks.
        kind=group['kind']
        if kind=='document' and group.get('scope')!='document':
            continue
        values=roles.setdefault(kind,[])
        for d in group['dates']:
            if d['value'] not in values:
                values.append(d['value'])
        years.update(map(str,date_index.years([group])))
    for kind in ('issued','meeting','reporting','edition','publication'):
        years.update(v[:4] for v in roles.get(kind,[]))
    return sorted(years),roles


def save(db,item,signature,years,roles):
    db.execute("""CREATE TABLE IF NOT EXISTS document_date_search(
        item INTEGER PRIMARY KEY, doc TEXT UNIQUE, sha TEXT, signature TEXT, years TEXT, roles TEXT)""")
    db.execute("""INSERT INTO document_date_search VALUES (?,?,?,?,?,?)
        ON CONFLICT(item) DO UPDATE SET doc=excluded.doc,sha=excluded.sha,
        signature=excluded.signature,years=excluded.years,roles=excluded.roles""",
        (item['id'],item['doc'],item['sha'],signature,L.encode(years),L.encode(roles)))


def available(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='document_date_search'").fetchone())


def for_archive(db,city=None,*,evidence=False):
    if not available(db):
        return {}
    return {(doc,sha,sig):((item,json.loads(years),json.loads(roles)) if evidence else json.loads(years))
            for doc,sha,sig,years,item,roles in db.execute("""
        SELECT d.doc,d.sha,d.signature,d.years,d.item,d.roles FROM document_date_search d JOIN items i ON i.id=d.item
        WHERE i.step='done' AND i.doc=d.doc AND i.sha=d.sha
        AND json_extract(i.receipt,'$.approval.signature')=d.signature
        AND (? IS NULL OR i.city=?)""",(city,city))}


def reviewed_relevance(item,packet_hash):
    """Trust only the exact review packet bound to the archive record."""
    from batch_candidate import approval, contract
    if not packet_hash:
        return False
    try:
        with closing(approval.open_managed(item)) as worker:
            row=worker.execute('SELECT packet FROM docs WHERE id=? AND seal=?',
                               (item,packet_hash)).fetchone()
            if row:
                packet=json.loads(row[0])
                return (isinstance(packet,dict) and packet.get('date_relevance')==1
                        and contract.digest(packet)==packet_hash)
    except (OSError,sqlite3.Error,ValueError,TypeError):
        pass
    return False


def coverage_leads(entry,packet_hash,requested,dates):
    """Separate legacy information years from independently supported search leads."""
    if not entry:
        return set(),set()
    item,years,roles=entry
    leads=set(requested).intersection(map(int,years))-dates
    if not leads or not dates or max(dates)>=min(requested):
        return leads,set()
    publication={int(v[:4]) for v in roles.get('publication',[]) if v[:4].isdigit()}
    pending=leads-publication
    if pending and reviewed_relevance(item,packet_hash):
        pending=set()
    return leads-pending,pending


def rebuild(db,*,apply=False):
    """Replay approved originals in bounded batches. Never call a model or edit a receipt."""
    from batch_candidate import approval as A
    import merge_queue
    counts=Counter()
    pending=[]
    def flush():
        if apply and pending:
            with L.worker_write(db):
                db.execute('BEGIN IMMEDIATE')
                for item,sig,years,roles in pending:
                    if db.execute("""SELECT 1 FROM items WHERE id=? AND revision=? AND step='done'
                          AND doc=? AND sha=? AND json_extract(receipt,'$.approval.signature')=?""",
                          (item['id'],item['revision'],item['doc'],item['sha'],sig)).fetchone():
                        save(db,item,sig,years,roles)
                    else:
                        counts['changed']+=1
        pending.clear()
    ids=[i for i, in db.execute("""SELECT id FROM items WHERE step='done'
        AND json_extract(receipt,'$.verification')=? ORDER BY id""",(A.FORMAT,))]
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        for i in ids:
            try:
                item,row,data,approval,done=A._operation(db,i)
                if not done or 'update' in data or 'field_review' not in data:
                    counts['outside']+=1
                    continue
                proof=data['field_review']
                stored=arc.execute("""SELECT metadata_json FROM documents WHERE id=? AND sha256=?
                    AND municipality=? AND retrieval_status!='sealed_not_opened'""",
                    (item['doc'],item['sha'],item['city'])).fetchone()
                meta=json.loads(stored[0]) if stored else {}
                review=meta.get('collection_review') or {}
                if (not review.get('review_sha256')
                        or proof['resolution'].get('validation')!='independently_reviewed'):
                    counts['outside']+=1
                    continue
                L.require(meta.get('collection_approval')==approval and review.get('approved_signature')==row['signature']
                          and review.get('original_sha256')==item['sha']==proof.get('original_sha256')
                          and review['review_sha256']==merge_queue.digest(proof),'Receipt mismatch')
                result=proof['resolution']
                groups=result.get('information_dates') or []
                if revision:=meta.get('catalogue_revision'):
                    event=db.execute("SELECT info FROM events WHERE entity='item' AND ref=? "
                        "AND action='catalogue_revision' ORDER BY id DESC LIMIT 1",(i,)).fetchone()
                    L.require(event and json.loads(event[0])==revision,'Revision does not match ledger')
                    previous=dict(meta,**revision['previous'])
                    L.require((previous.get('information_dates') or [])==groups
                              and A.revised_catalogue(previous,revision)==meta,'Changed revision evidence')
                else:
                    L.require((meta.get('information_dates') or [])==groups,'Changed information dates')
                L.require(meta.get('verified_source_dates')==result['label']['dates'],'Changed governing dates')
                years,roles=projection(meta,result)
                counts['checked']+=1
                if set(years)!=set(meta['catalog_year_strings']):
                    counts['expanded']+=1
                pending.append((item,row['signature'],years,roles))
            except (ValueError,KeyError,TypeError) as exc:
                counts['skipped']+=1
                print(i,str(exc)[:100])
            if len(pending)>=50:
                flush()
    flush()
    return counts


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    with (L.exclusive('.worker.lock') if args.apply else nullcontext(),
          closing(L.ledger('rw' if args.apply else 'ro')) as db):
        print(rebuild(db,apply=args.apply))
