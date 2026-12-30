"""Local attachment lookup. The relationship never supplies the child's own date."""
from contextlib import closing
from datetime import date
import json
import re
import sqlite3
from itertools import chain
from pathlib import Path
from urllib.parse import urldefrag

import attribution
import ledger as L
import process
import reader
from batch_candidate.document import dated_line


def init(db):
    # One URL can be listed in many registers. Preserve each edition independently
    # of the unique download queue and the signed capture on the file itself.
    db.execute("""CREATE TABLE IF NOT EXISTS publication_members(
        city TEXT, url TEXT, register INTEGER, capture TEXT, base TEXT, title TEXT,
        PRIMARY KEY(city,url,register,capture,title))""")
    db.execute("""CREATE TABLE IF NOT EXISTS meeting_links(
        item INTEGER PRIMARY KEY, city TEXT, number TEXT, original TEXT,
        parent TEXT, evidence TEXT)""")
    db.execute('CREATE INDEX IF NOT EXISTS meeting_candidates ON meeting_links(city,number)')


def number(title):
    # A number is a lookup hint only. Do not split dates, composite IDs or editions.
    if not isinstance(title,str):
        return
    ids=re.findall(r'\d+',title)
    if len(ids)==1 and len(ids[0])<=6 and not 1900<=int(ids[0])<=2100:
        return ids[0]


def groups(db,item,link,hosts):
    """Find exact listings including pre-index captures. Authenticate bytes before using labels."""
    from document_links_2020 import extract
    city,url=item['city'],item['url']
    captures={}
    if link.get('literal_parent_receipt'):
        path=Path(link['literal_parent_receipt']).resolve()
        if path.is_relative_to(L.DATA):
            c=L.read(path)['capture']
            captures[c['sha256']]=c
    for row in db.execute("SELECT proof FROM sources WHERE city=? AND url=? AND kind='file' AND origin='register'",(city,url)):
        c=json.loads(row[0]).get('receipt',{})
        if c.get('sha256'):
            captures[c['sha256']]=c
    for sha,base in db.execute("""SELECT DISTINCT m.capture,m.base FROM publication_members m
            JOIN sources s ON s.id=m.register AND s.city=m.city WHERE m.city=? AND m.url=?""",(city,url)):
        if re.fullmatch('[0-9a-f]{64}',sha):
            captures.setdefault(sha,dict(path=L.STATE/'objects'/sha[:2]/(sha+'.response'),final_url=base))
    for sha,c in captures.items():
        base=c['final_url']
        path=Path(c['path']).resolve()
        if not L.allowed(base,hosts) or not path.is_relative_to(L.DATA) or not path.is_file():
            continue
        raw=path.read_bytes()
        if L.sha(raw)!=sha or c.get('http_status',200)!=200 or c.get('authentication','none')!='none':
            continue
        files=[(urldefrag(x['resolved_url']).url,x['publisher_link_text'])
               for x in extract(raw,base,hosts)['items'] if x['route_kind'] in ('file','attachment_external')]
        if any(u==url and number(label)==number(link['title_hint']) for u,label in files):
            yield sha,files


def phrases(text):
    # Numeric references, punctuation and contact details alone are never a match.
    words=re.findall(r'\w+',text.casefold())
    for i in range(len(words)-9):
        phrase=tuple(words[i:i+10])
        if len(set(phrase))>=8 and all(w.isalpha() for w in phrase):
            yield phrase


def find(db,item,ref,link):
    city=item['city']
    hosts=json.loads(db.execute('SELECT hosts FROM authorities WHERE city=?',(city,)).fetchone()[0])
    if not L.allowed(item['url'],hosts):
        return
    if not attribution.publisher(db,item,resolve_base=True):
        return
    candidate=process.candidate(item)
    if candidate['extension']!='.pdf':
        return
    text='\n'.join(v for k,v in candidate['sections'].items() if int(k) not in candidate['ocr'])
    years=set(re.findall(r'(?<!\d)20\d{2}(?!\d)',text))
    registered=attribution.register_date(db,item)
    if registered:
        years.add(registered['printed'][-4:])
    shared=set(phrases(text))
    if not shared:
        return
    siblings={}
    for sha,files in groups(db,item,link,hosts):
        for url,label in files:
            if url!=item['url'] and number(label)==ref:
                siblings[url]=sha
    matches=[]
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        if not reader.visible(arc,item):
            return
        # Parent may predate the attachment, have a different URL or arrive later.
        for row in arc.execute("""SELECT id,sha256,source_path,metadata_json FROM documents
                WHERE municipality=? AND sha256<>? AND retrieval_status!='sealed_not_opened'
                AND instr(metadata_json,?)>0""",(city,item['sha'],ref)):
            meta=json.loads(row['metadata_json'])
            dates=meta.get('verified_source_dates') or meta.get('reviewed_source_dates') or {}
            if not isinstance(dates,dict):
                continue
            meeting=dates.get('meeting') or dates.get('meeting_date')
            stamp=meeting or meta.get('catalog_date')
            title=meta.get('publisher_title') or meta.get('catalog_title')
            if not stamp or number(title)!=ref:
                continue
            try:
                date.fromisoformat(stamp)
            except (TypeError,ValueError):
                continue
            group=next((siblings[url] for url, in arc.execute(
                'SELECT url FROM source_urls WHERE document_id=?',(row['id'],)) if url in siblings),None)
            # Unreviewed catalogue dates require a shared, authenticated publisher
            # listing as well as the full printed date and numbered heading.
            if not meeting:
                from bootstrap import survey_tools
                if not group or 'protocols' not in survey_tools().register_types(title,''):
                    continue
            pages=arc.execute('SELECT page,raw_text FROM pages WHERE document_id=? ORDER BY page',(row['id'],))
            first=pages.fetchone()
            if not first or first[0]!=1:
                continue
            header=(first[1] or '')[:600]
            if not dated_line(stamp,header,full_year=True) or not any(
                    number(line)==ref and len(re.findall(r'[^\W\d_]{2,}',line))>=2 for line in header.splitlines()):
                continue
            for page,body in chain([first],pages):
                match=next((p for p in phrases(body or '') if p in shared),None)
                if match:
                    if len(matches):
                        return  # Competing meetings or editions. Let ordinary review proceed.
                    path=Path(row['source_path']).resolve()
                    if not path.is_relative_to(L.DATA) or L.digest(path)!=row['sha256']:
                        return
                    matches.append(dict(parent=row['id'],sha256=row['sha256'],number=ref,date=stamp,
                                        capture=group,page=page,match=L.sha(L.encode(match).encode()),
                                        possibleYears=sorted(years)))
                    break
    if matches:
        return matches[0]


def refresh(db,item):
    try:
        return _refresh(db,item)
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,sqlite3.Error) as exc:
        # Missing context cannot veto a source review or change an approval.
        L.event(db,'item',item['id'],'meeting_lookup_unavailable',dict(reason=str(exc)[:180]))


def outside(evidence,years):
    return evidence and not years.intersection(
        [int(evidence['date'][:4]),*map(int,evidence['possibleYears'])])


def reconcile(db,item,evidence):
    """Only move an undated, unapproved context proposal. Keep its signed revision intact."""
    import merge_queue
    row=db.execute('SELECT * FROM merge_proposals WHERE item=?',(item['id'],)).fetchone()
    if not row or not row['run'] or item['doc'] or item['owner']:
        return
    data=json.loads(row['payload'])
    from batch_candidate import agent_source
    if (data.get('field_review',{}).get('resolution',{}).get('agent_policy')==agent_source.V5
            and (evidence or {}).get('relationship')!='attachment'):
        return  # A local similarity hint cannot exclude an agent-reviewed record.
    if (data.get('dates') or data.get('field_review',{}).get('resolution',{}).get('classification')!='context_only'
            or data['item']['sha']!=item['sha'] or merge_queue.digest(data)!=row['signature']):
        return
    with closing(L.connect(L.STATE/'runs.sqlite3','ro')) as control:
        job=control.execute('SELECT spec FROM runs WHERE id=? AND city=?',(row['run'],item['city'])).fetchone()
        if not job or control.execute("""SELECT 1 FROM verification_jobs WHERE item=?
                AND status IN ('queued','working')""",(item['id'],)).fetchone():
            return
        spec=json.loads(job[0])
    if spec.get('reviewFile') or not (spec.get('start') and spec.get('end')):
        return
    # A changing coverage gap must not narrow the historical selection.
    years=set(range(spec['start'],spec['end']+1))
    skip=outside(evidence,years) and not db.execute("""SELECT 1 FROM events
        WHERE entity='item' AND ref=? AND action='meeting_return'
        AND json_extract(info,'$.signature')=?""",(item['id'],row['signature'])).fetchone()
    reason=(f"Related meeting {evidence['number']} on {evidence['date']} outside selected years "
            f"({spec['start']}–{spec['end']})." if skip else merge_queue.WAIT)
    step='meeting_skip' if skip else 'merge'
    if item['step']==step and (not skip or item['detail']==reason):
        return
    changed=db.execute('UPDATE items SET step=?,detail=? WHERE id=? AND step=? AND revision=?',
                       (step,reason,item['id'],item['step'],item['revision']))
    if changed.rowcount:
        L.event(db,'item',item['id'],'meeting_scope',dict(signature=row['signature'],run=row['run'],
                step=step,reason=reason,meeting=evidence))


def restore(db,body):
    import merge_queue
    with L.worker_write(db):
        db.execute('BEGIN IMMEDIATE')
        item=L.get(db,'items',body.get('item'))
        row=db.execute('SELECT signature,payload FROM merge_proposals WHERE item=?',(item['id'],)).fetchone()
        L.require(item['step']=='meeting_skip' and row and row['signature']==body.get('signature')
                  and merge_queue.digest(json.loads(row['payload']))==row['signature'],'Refresh the skipped list.')
        db.execute("UPDATE items SET step='merge',detail=? WHERE id=?",(merge_queue.WAIT,item['id']))
        L.event(db,'item',item['id'],'meeting_return',dict(signature=row['signature']))
    return dict(ok=True)


def _refresh(db,item):
    """Run in a ledger write transaction. Never change a proposal, receipt or item revision."""
    prior=related(db,item)
    if prior and prior.get('relationship')=='attachment':
        return prior
    if not item['extraction'] or item['step'] in ('inspect','prior_review') or item['years']!='[]':
        return
    link=db.execute('SELECT proof FROM links WHERE item=? AND city=? AND url=?',
                    (item['id'],item['city'],item['url'])).fetchone()
    if not link:
        return
    link=json.loads(link[0])
    ref=number(link.get('title_hint'))
    if not ref:
        return
    init(db)
    evidence=find(db,item,ref,link)
    db.execute('INSERT OR REPLACE INTO meeting_links VALUES(?,?,?,?,?,?)',
               (item['id'],item['city'],ref,item['sha'],evidence and evidence['parent'],
                L.encode(evidence) if evidence else None))
    if item['step'] in ('merge','meeting_skip'):
        reconcile(db,item,evidence)
    return evidence


def related(db,item):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='meeting_links'").fetchone():
        return
    row=db.execute('SELECT evidence FROM meeting_links WHERE item=? AND city=? AND original=?',
                   (item['id'],item['city'],item['sha'])).fetchone()
    if row and row[0]:
        e=json.loads(row[0])
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            if e.get('relationship')=='attachment' and not confirmed(item,[e],e['parent']):
                return
            if arc.execute("""SELECT 1 FROM documents WHERE id=? AND sha256=? AND municipality=?
                    AND retrieval_status!='sealed_not_opened'""",(e['parent'],e['sha256'],item['city'])).fetchone():
                return e


def parent_arrived(db,city,doc):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='meeting_links'").fetchone():
        return
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        row=arc.execute('SELECT metadata_json FROM documents WHERE municipality=? AND id=?',(city,doc)).fetchone()
    if row:
        meta=json.loads(row[0])
        ref=number(meta.get('publisher_title') or meta.get('catalog_title'))
        for i, in db.execute('SELECT item FROM meeting_links WHERE city=? AND number=?',(city,ref)).fetchall():
            refresh(db,L.get(db,'items',i))


def catalogue(item):
    """Freeze eligible local parent titles for a reader's optional lookup."""
    rows=[]
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        for did,sha,raw in arc.execute("""SELECT id,sha256,metadata_json FROM documents
                WHERE municipality=? AND sha256<>? AND retrieval_status!='sealed_not_opened'
                AND metadata_json LIKE '%verified_source_dates%' ORDER BY id""",(item['city'],item['sha'])):
            try:
                meta=json.loads(raw)
            except (ValueError,TypeError):
                continue
            if not isinstance(meta,dict) or not isinstance(meta.get('verified_source_dates'),dict):
                continue
            stamp=meta['verified_source_dates'].get('meeting')
            name=meta.get('publisher_title') or ''
            if (not stamp or not isinstance(name,str) or not isinstance(meta.get('collection_evidence'),dict)
                    or meta['collection_evidence'].get('archive_class')!='verified'):
                continue
            try:
                if date.fromisoformat(stamp).isoformat()!=stamp:
                    continue
            except (ValueError,TypeError):
                continue
            if name.strip():
                rows.append(dict(parent=did,sha256=sha,title=name,date=stamp))
    return rows


def candidates(item, title=None, *, catalogue_rows=None):
    """Index hints only. A number never proves a relationship."""
    hints=set(re.findall(r'\d+', (item.get('title') or '') if title is None else title))
    if not hints:
        return []
    choices=[]
    for row in catalogue_rows if catalogue_rows is not None else catalogue(item):
        for ref in sorted(hints.intersection(re.findall(r'\d+',row['title']))):
            if len(ref)>6 or 1900<=int(ref)<=2100:
                continue
            choices.append(dict(row,number=ref))
    return choices if len(choices)<=12 else []


def confirmed(item,choices,parent):
    selected=[c for c in choices if c['parent']==parent]
    if len(selected)!=1:
        return
    pick=selected[0]
    if pick['number']:
        current=candidates(item,pick['number'])
    else:
        current=[dict(row,number='') for row in catalogue(item) if row['title']==pick['title']]
    if (not any(all(pick.get(k)==v for k,v in c.items()) for c in current)
            or any(c['date']!=pick['date'] for c in current)):
        return
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        row=arc.execute("""SELECT source_path FROM documents WHERE id=? AND municipality=? AND sha256=?
                        AND retrieval_status!='sealed_not_opened'""",(parent,item['city'],pick['sha256'])).fetchone()
        if not row:
            return
        path=Path(row[0]).resolve()
        if path.is_relative_to(L.DATA) and path.is_file() and L.digest(path)==pick['sha256']:
            return dict(pick,page=1,possibleYears=[],relationship='attachment',original=item['sha'])


def reader_link(item,packet,result):
    from batch_candidate import agent_source
    choices=packet.get('meeting_candidates')
    if packet.get('agent_policy') == agent_source.V5 and undated_context(result):
        readings=[result['readings'][stage].get('attachment') for stage in ('initial','independent')]
        if not all(readings) or readings[0]['value'] != readings[1]['value']:
            return
        parent=readings[0]['value']
        picked=[c for c in packet.get('meeting_index',[]) if c['parent']==parent]
        if len(picked)!=1:
            return
        choice=picked[0]
        # A reused number with conflicting dates remains unresolved.
        refs={c['number'] for c in choices or () if c['parent']==parent}
        if len(refs)>1:
            return
        return confirmed(item,[dict(choice,number=next(iter(refs),number(choice['title']) or ''))],parent)
    if not choices or not undated_context(result):
        return
    votes=[]
    for stage in ('initial','independent'):
        reading=result['readings'][stage]
        notes=[s for s in reading['notes'] if s.startswith('attachment/')]
        title=reading['rows'].get('title',{})
        if len(notes)!=1 or not title.get('refs') or title.get('status')!='supported':
            return
        votes.append(notes[0].split('/',1)[1])
    if votes[0]==votes[1]:
        return confirmed(item,choices,votes[0])


def undated_context(result):
    return (result.get('classification')=='context_only' and not result.get('context_year') and not result.get('information_dates')
            and not result['label']['dates'] and not result['label']['year_field']
            and not any(n['status'] in ('supported','conflict') for n in result['date_notes']))


def remember(db,item,link):
    init(db)
    db.execute('INSERT OR REPLACE INTO meeting_links VALUES(?,?,?,?,?,?)',
        (item['id'],item['city'],link['number'],item['sha'],link['parent'],L.encode(link)))


def reviewed_link(db,item):
    """Local, independently reviewed backfills. Never infer consent to store."""
    row=db.execute("""SELECT info FROM events WHERE entity='item' AND ref=?
        AND action='attachment_review' ORDER BY id DESC LIMIT 1""",(item['id'],)).fetchone()
    if row:
        link=json.loads(row[0])['link']
        if link['original']==item['sha'] and confirmed(item,[link],link['parent'])==link:
            return link


def record_review(db,item,first,second):
    """Record two independent original-page readings, without altering classification."""
    keys=('original','parent','sha256','date','number')
    L.require(first['reviewer']!=second['reviewer'] and first['reason'] and second['reason']
              and all(first[k]==second[k] for k in keys),'Unresolved relationship')
    link=confirmed(item,candidates(item,first['number']),first['parent'])
    L.require(link and all(link[k]==first[k] for k in keys),'Unverified parent or conflicting meeting')
    L.original(item)
    remember(db,item,link)
    L.event(db,'item',item['id'],'attachment_review',dict(link=link,initial=first,independent=second))
    return link
