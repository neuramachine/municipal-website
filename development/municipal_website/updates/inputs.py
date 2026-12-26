"""Read the owner ledgers without opening a writer or running either Desk."""
from collections import defaultdict
from contextlib import closing, contextmanager, ExitStack, nullcontext
from datetime import date
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sqlite3
import sys
from time import monotonic, sleep

HERE = Path(__file__).resolve().parent
SITE = HERE.parent
DOCS = Path.home()/'Desktop/projects/DocSegmantation'
REFRESH = DOCS/'development/municipal_intelligence_refresh'
COLLECTION = DOCS/'municipal_data/collection/state'
WORK = DOCS/'runs/website-updates'
PACKAGE = Path.home()/'.codex/worktrees/reader-native-1219/verified-live'
CITY = 'municipality-katzrin'
NAME = 'Katzrin'
CODE = 4100
sys.path[:0] = [str(SITE/'weekly'), str(SITE/'deployment/macos'), str(SITE/'deployment'),
                str(SITE), str(SITE.parent), str(REFRESH/'decision_pipeline')]
import store as decisions

FILES = (decisions.CORPUS, COLLECTION/'collection.sqlite3', COLLECTION/'runs.sqlite3',
         REFRESH/'progress_pilot/pilot.sqlite3', decisions.BASE, DOCS/'runs/municipal_decisions/desk.sqlite3')


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def digest(value):
    return sha256(encode(value).encode()).hexdigest()


def sha(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def ro(path):
    if path in FILES:
        return live_reader(path)
    if path.name=='updates.sqlite3':
        # macOS temporary and private directories may have a canonical parent
        # such as /private/var. Keep the database itself subject to the link check.
        return live_reader(path.parent.resolve(strict=True)/path.name)
    return closing(sqlite3.connect(path.resolve(strict=True).as_uri()+'?mode=ro&immutable=1', uri=True))


def stamp(path):
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


def live_reader(path,*,timeout=5):
    """Use SQLite's read locks and committed view when owner ledgers may be active."""
    check(path.resolve(strict=True)==path,"Unexpected ledger path")
    conn=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=timeout)
    conn.execute('pragma query_only=on')
    conn.execute('begin')
    return closing(conn)


def live_epoch(paths=None):
    """Only for ordinary committed reads. An immutable snapshot still requires checkpoint()."""
    result=[]
    for path in FILES if paths is None else paths:
        check(not path.is_symlink(),"Unexpected ledger link")
        result.append(stamp(path))
        for suffix in ('-wal','-journal'):
            side=Path(str(path)+suffix)
            try:
                check(not side.is_symlink(),"Unexpected journal link")
                marker=stamp(side)
            except FileNotFoundError:
                marker=None
            result.append(marker if marker and marker[1] else None)
    return result


def read_attempts():
    """Short, bounded window to acquire a stable view during a burst of commits."""
    end=monotonic()+2
    for attempt in range(12):
        if attempt:
            # Retry after closing the old handles. A tight loop can use the
            # entire allowance during a single writer's commit burst.
            remaining=end-monotonic()
            if remaining<=0:
                break
            sleep(min(.025*attempt,.2,remaining))
            if monotonic()>=end:
                break
        yield


def pinned_epoch(paths,epoch):
    """A rollback journal can grow while a shared read lock forbids a commit.

    Within a pinned read, compare the database file and WAL for every ledger.
    Keep the journal in the returned signal to trigger checks after release.
    """
    now=live_epoch(paths)
    if epoch[::3]==now[::3] and epoch[1::3]==now[1::3]:
        return now
    return None


@contextmanager
def owner_snapshot(paths=None):
    """Pin committed views together, releasing partial locks before retrying."""
    paths=FILES if paths is None else paths
    for _ in read_attempts():
        with ExitStack() as stack:
            epoch=live_epoch(paths)
            try:
                dbs=[stack.enter_context(live_reader(path,timeout=.2)) for path in paths]
                for db in dbs:
                    # BEGIN alone is deferred until a database page has been read.
                    db.execute("select 1 from sqlite_master limit 1").fetchone()
            except sqlite3.OperationalError as exc:
                if (getattr(exc,"sqlite_errorcode",0)&255) not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
                    raise
                continue
            epoch=pinned_epoch(paths,epoch)
            if epoch is None:
                continue
            yield dbs,epoch
            return
    raise ValueError("Owner data changed while opening the ledgers. Check again.")


def checkpoint():
    # immutable=1 is safe only for quiescent, checkpointed inputs. Never create shm files.
    result = []
    for path in FILES:
        for suffix in ('-wal', '-journal'):
            side = Path(str(path)+suffix)
            check(not side.exists() or not side.stat().st_size, f'Uncheckpointed {path.name}. Retry after the merge.')
        result.append(stamp(path))
    return result


def municipality(archive, collection, pilot, history, desk, resident):
    website = read(resident/'municipalities.json')['municipalities']
    check(set(website)=={CITY} and int(website[CITY]['authority_code'])==CODE, 'Wrong Reader municipality')
    label = website[CITY]['name_he']
    for db, query in [
        (archive, 'select municipality,registry_name_he from municipal_authority_catalog where authority_code=?'),
        (collection, 'select city,he from authorities where code=?')]:
        check(db.execute(query,(CODE,)).fetchall()==[(NAME,label)], 'Authority binding changed')
    check(pilot.execute('select label from cities where id=?',(CITY,)).fetchall()==[(label,)], 'Pilot city mismatch')
    old = history.execute('select id,city,authority_code from cities where city=? or authority_code=?',
                          (NAME,CODE)).fetchall()
    if old:
        check(len(old)==1 and old[0][1:]==(NAME,CODE), 'Conflicting historical city')
        key = old[0][0]
    else:
        # This is the Desk's optional expansion identifier, never a request to enable it.
        history.row_factory = sqlite3.Row
        key = decisions.additional_authorities(archive, history, COLLECTION/'collection.sqlite3',
                                               reader=lambda _:collection.cursor())
        key, = [k for k,v in key.items() if v['name']==NAME and v['code']==CODE]
    active = desk.execute('select count(*) from docs where active and city in (?,?)',(key,CITY)).fetchone()[0]
    records = register_inputs(desk,key)
    return dict(collection=NAME, code=CODE, pilot=CITY, reader=CITY, desk=key,
                active=active, records=len(records), register=records, imports='unavailable' if not active else 'pending')


def register_inputs(desk, key):
    """Read-only handoff for a future decision processor. Never import raw Hebrew candidates."""
    return [dict(id=ident,doc=doc,sha=h,rules=rules,content=digest(raw)) for ident,doc,h,rules,raw in
            desk.execute("""select r.id,d.doc,d.sha,d.rules,r.data from records r join docs d using(key)
                where d.active and d.stage='done' and d.city=? and not exists
                (select 1 from issues i where i.key=d.key and i.blocking and i.closed is null)
                order by r.id""",(key,))]


def operator_receipt(doc, signature, revision, stored, events, payload):
    """Verify a completed one-item archive operation without a batch run."""
    try:
        receipt=json.loads(stored)
        approval=receipt['approval']
        source=json.loads(payload)['item']
        return (receipt['verification']=='collection-fields-1' and receipt['document_id']==doc
                and approval['method']=='operator' and approval['run'] is None
                and approval['simulated'] is False and not approval.get('opinion')
                and approval['signature']==signature and type(approval['revision']) is int
                and approval['revision']+2==revision and approval['source_revision']==source['revision']
                and events==[('storage_approved',approval),('operator_merge',approval)])
    except (ValueError, KeyError, TypeError):
        return False


def receipts(collection, runs, *, hashes=None):
    # The signed proposal includes the old metadata. A worker result alone is never a merge.
    selected=tuple(sorted(hashes)) if hashes is not None else ()
    check(hashes is None or selected,"Missing receipt selection")
    clause=" and i.sha in ("+",".join("?" for _ in selected)+")" if selected else ""
    events = defaultdict(list)
    for item, action, raw in collection.execute("""select i.id,e.action,e.info from items i cross join events e on e.ref=i.id
            where i.city=? and e.entity='item' and e.action in ('storage_approved','operator_merge')"""
            +clause+" order by e.id",(NAME,*selected)):
        events[item].append((action,json.loads(raw)))
    known = None
    result = {}
    for item, doc, h, run, sig, raw, rev, stored in collection.execute("""
            select i.id,i.doc,i.sha,p.run,p.signature,p.payload,i.revision,i.receipt
            from items i join merge_proposals p on p.item=i.id
            where i.city=? and i.step='done' and i.stage='stored'"""+clause,(NAME,*selected)):
        if run is not None and known is None:
            known = {n for n, in runs.execute("select id from runs where city=?", (NAME,))}
        valid=operator_receipt(doc,sig,rev,stored,events[item],raw) if run is None else run in known
        merges=[info for action,info in events[item] if action=='operator_merge']
        result[doc,h,sig] = (item, run, valid, merges, raw)
    return result


FIELDS = {'title':'publisher_title','date':'catalog_date','topics':'source_topics','role':'document_type'}


def review(row, meta, signed):
    receipt = meta.get('collection_field_completion') or {}
    approval = receipt.get('approval') or meta.get('collection_approval') or {}
    h, doc = row['sha256'], row['id']
    sig = approval.get('signature')
    entry = signed.get((doc,h,sig))
    check(entry, 'Missing matching stored proposal')
    item, run, known, merges, raw = entry
    check(approval in merges and approval.get('simulated') is False and approval.get('run')==run and known,
          'Missing non-simulated merge')
    payload = json.loads(raw)
    proof = payload['field_review']
    result = proof['resolution']
    label = result['label']
    binding = receipt or meta['collection_review']
    check(digest(payload)==sig and digest(proof)==binding['review_sha256']
          and proof['packet_sha256']==binding['packet_sha256'] and proof['city']==NAME
          and h==proof['original_sha256']==payload['item']['sha']==result['sha256']
          and payload['item']['id']==item and result['validation']=='independently_reviewed',
          'Review receipt or original binding failed')
    admission = dict(format=proof.get('format_extension'))
    if label.get('relationship')=='municipal' and result.get('classification')=='verified':
        from admission import verified_fields
        try:
            check(not approval.get('opinion'),'Operator opinion needs separate website review')
            check(payload['item']['url']==proof['url']
                  and proof['binding']['id']==item and proof['binding']['city']==NAME,
                  'Mismatched publisher binding')
            admission['admission'] = verified_fields(doc,h,meta,proof)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            admission['admission_error'] = 'Admission evidence unavailable · '+str(exc)
    if not receipt:
        check(binding['approved_signature']==sig, 'Archive approval changed')
        return dict(item=item, run=run, receipt=sig, source_review=result['validation'], relationship=label['relationship'], **admission)
    update = payload['update']
    check(not approval.get('opinion') and update['complete'] and h==receipt['sha256']
          and doc==payload['item']['doc']==proof['binding']['archive']
          and update['fields']==receipt['fields']==payload['changes'], 'Unsupported or stale field receipt')
    expected = json.loads(update['encoded'])
    expected['collection_field_completion']['approval'] = approval
    check(expected==meta and result['classification']=='verified' and label['decision']=='retain'
          and label['municipality']==NAME, 'Archive or review scope changed')
    fields = set(receipt['fields'])
    check(fields and fields <= FIELDS.keys(), 'Unsupported field completion')
    basis = label['year_field']
    judgments = result['judgments']
    def confirmed(name, value):
        j = judgments.get(name,{})
        check(j.get('result') in ('confirmed','corrected') and j.get('final')==value,
              'Unresolved or changed judgment for '+name)
    confirmed('use','clear')
    evidence = {}
    for field in sorted(fields):
        value = meta[FIELDS[field]]
        if field=='date':
            check(basis in ('issued','meeting') and result['date_gate_passed'] and label['dates'][basis]==value
                  and date.fromisoformat(value).isoformat()==value and meta['date_validation']=='source_reviewed',
                  'Unsupported date role')
            confirmed(field,basis+':'+value)
        else:
            check(value and value==label[field], 'Field differs from reviewed value')
            if field=='topics':
                for topic in value:
                    confirmed('topic/'+topic,topic)
            else:
                confirmed(field,value)
        for name in (['topic/'+t for t in value] if field=='topics' else [field]):
            claim = result['claims'][name]
            check(claim.get('evidence'), 'Missing source locator for '+name)
            evidence[name] = dict(reason=judgments[name]['reason'], pages=sorted({
                v['page'] for v in claim['evidence'].values() if isinstance(v,dict) and v.get('page')}))
    check(all(v['pages'] and set(v['pages'])<=set(proof['pages']) for v in evidence.values()),
          'No reviewed source page for a proposed field')
    return dict(item=item, run=run, receipt=sig, **admission, fields=sorted(fields), date_role=basis,
                relationship=label['relationship'], source_review=result['validation'], evidence=evidence,
                before={k:v for k,v in json.loads(update['snapshot'][0]).items()
                        if k in ('catalog_title','publisher_title','publisher_link_text')})


def normalize(meta):
    relevant = ('catalog_title publisher_title title catalog_date catalog_date_role date_validation '
        'catalog_year_role catalog_year_strings catalogue_year_basis verified_source_dates reviewed_source_dates '
        'verified_document_type document_type original_document_role document_type_validation document_subtype '
        'source_topics collection_topic_coverage collection_withheld_topics issuer_relationship actual_publisher '
        'source_url final_url source_urls municipal_context_source source_review text_validation retrieval_text_extent '
        'collection_evidence collection_approval collection_field_completion source_permissions restrictions').split()
    data = {k:meta[k] for k in relevant if k in meta}
    for key in ('source_topics','source_urls','catalog_year_strings'):
        if isinstance(data.get(key),list):
            data[key] = sorted(set(data[key]))
    for k in ('original_source_field_review','collection_review','verified_public_source_excerpts',
              'verified_written_source_review','source_capture_receipt'):
        if k in meta:
            data[k] = digest(meta[k])
    return data


def indexed_metadata(arc,col,row,meta,proof):
    """Authenticate the independent information-period index separately from the governing date."""
    if meta.get('catalogue_year_basis')!='information_dates' or not proof.get('admission'):
        return None
    import desk_scope
    live=desk_scope.review(col,row,meta,archive=arc)
    check(live['signature']==proof['receipt'] and live['review_sha256']==proof['admission']['review'],
          'Different archive receipt')
    return desk_scope.fingerprint(meta)


def observe(resident,*,hashes=None,snapshot=None):
    """A live preview checks the same fields for its approved hashes, including every alias."""
    with (owner_snapshot() if snapshot is None else nullcontext(snapshot)) as (dbs,epoch):
        arc, col, runs, pilot, hist, desk = dbs
        mapping = municipality(arc,col,pilot,hist,desk,resident)
        signed = receipts(col,runs,hashes=hashes)
        holds = [dict(item=i,run=n,state=s,reason=r) for i,n,s,r in runs.execute("""
            select w.item,w.run,w.status,w.message from field_work w join runs r on w.run=r.id
            where r.city=? and w.status in ('failed','held') order by w.run,w.item""",(NAME,))]
        excluded = {(doc,h):reason for doc,h,reason in
                    arc.execute('select document_id,source_sha256,reason from context_document_exclusions')}
        selected=tuple(sorted(hashes)) if hashes is not None else ()
        check(hashes is None or selected,"Missing source selection")
        clause=" and d.sha256 in ("+",".join("?" for _ in selected)+")" if selected else ""
        reviews = defaultdict(list)
        for doc,page,raw in arc.execute("""select r.document_id,r.page,r.review_json from corpus_source_reviews r
                where r.document_id in (select d.id from documents d where d.municipality=?"""+clause+
                ") order by r.item_id,r.page",(NAME,*selected)):
            reviews[doc].append([page,digest(json.loads(raw))])
        rows = {}
        arc.row_factory = sqlite3.Row
        for row in arc.execute('select * from documents d where d.municipality=?'+clause+' order by id',
                               (NAME,*selected)):
            doc,h = row['id'],row['sha256']
            meta = json.loads(row['metadata_json'] or '{}')
            retrieval = row['retrieval_status']
            path = Path(row['source_path'] or '')
            error = ''
            actual = None
            if not retrieval.startswith(('sealed','excluded')):
                try:
                    if path.resolve(strict=True).is_relative_to(DOCS/'municipal_data/sources') and not path.is_symlink():
                        actual = sha(path)
                except OSError:
                    pass
                if actual!=h:
                    error = 'Original hash mismatch' if actual else 'Missing original file'
            completion = meta.get('collection_field_completion') or {}
            grant = completion.get('approval') or meta.get('collection_approval') or {}
            proof = {}
            reviewed = None
            if grant:
                try:
                    proof = review(row,meta,signed)
                    reviewed=indexed_metadata(arc,col,row,meta,proof)
                except (ValueError, KeyError, TypeError, IndexError) as exc:
                    error = error or 'Review unavailable · '+str(exc)
            access = decisions.archive_access(meta,row['metadata_status'],h,retrieval,reviewed_metadata=reviewed)
            restricted = (access=='context' or (doc,h) in excluded or retrieval.startswith(('sealed','excluded'))
                          or meta.get('municipal_context_source') or meta.get('restrictions')
                          or meta.get('source_permissions') is not None)
            if (doc,h) in excluded:
                proof['exclusion']=excluded[doc,h]
            pages = sha256()
            for page,text in arc.execute('select page,raw_text from pages where document_id=? order by page',(doc,)):
                pages.update(encode([page,text]).encode())
            rows[doc] = dict(sha=h, actual=actual, meta=normalize(meta), retrieval=retrieval,
                  marker=row['metadata_status'], semantic=row['semantic_status'], pages=pages.hexdigest(),
                  passages=digest((meta.get('collection_review') or {}).get('passages',[])),
                  reviews=reviews[doc], access=access or 'legacy', restricted=bool(restricted or proof.get('relationship','municipal')!='municipal'),
                  run=grant.get('run'), completion=bool(completion), proof=proof, error=error)
    # The caller checks that this pinned inventory is still current before use.
    return rows, mapping, holds, epoch


def project(current, row):
    """Apply reviewed gaps only. A custom title or conflicting date stays with its editor."""
    proof, meta = row['proof'], row['meta']
    previous = proof['before']
    changed = {}
    for field in proof['fields']:
        value = meta[FIELDS[field]]
        if field=='title':
            fallback = previous.get('catalog_title') or previous.get('publisher_title') or previous.get('publisher_link_text')
            check(current.get('catalog_title') in (fallback,value), 'Retained wording differs from the archive')
            changed.update(catalog_title=value,publisher_title=value)
        elif field=='date':
            check(not current.get('catalog_year_strings') or value[:4] in current['catalog_year_strings'],
                  'Retained year conflicts')
            changed.update(catalog_date=value,catalog_date_role=proof['date_role'],catalog_year_strings=[value[:4]])
        else:
            changed[FIELDS[field]] = value
    for key,v in changed.items():
        if key!='catalog_title' and current.get(key) and current[key]!=v:
            raise ValueError('Preserve existing website '+key)
    return {k:v for k,v in changed.items() if current.get(k)!=v}
