"""Local administrator projections. Never import a worker or modify its recovery ledger."""
from collections import Counter
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import re
import sqlite3
from time import time

from operation_log import filters, PAGE

CLOSED = ('stopped','finished','done','completed')
ERRORS = ('failed','interrupted','uncertain','error','incomplete','invalid','unconfirmed','missing')
PRIVATE = re.compile(r'(?i)sk-[a-z0-9_-]{6,}|bearer\s+\S+|https?://\S+|data:\S+|'
                     r'(?<!\w)(?:password|passphrase|api[_ -]?key|secret|token|cookie|authorization)'
                     r"""["']?\s*[:=]\s*[^\n]+|"""
                     r'[\w.+-]+@[\w.-]+|(?<!\w)\+?\d[\d -]{7,}\d|/Users/\S+|[A-Za-z0-9+/=]{80,}')


def clean(value):
    if isinstance(value,dict):
        return {k:clean(v) for k,v in value.items() if not re.search(
            'secret|cookie|auth|password|passphrase|token|api.?key|reasoning|image_url|path|credential|session',k,re.I)}
    if isinstance(value,list):
        return [clean(v) for v in value[:120]]
    if isinstance(value,str):
        if value.lstrip().startswith(('{','[')):
            try:
                return clean(json.loads(value))
            except ValueError:
                pass
        return PRIVATE.sub('[hidden]', value)
    return value


def preview(value):
    if value is None:
        return 'Not retained'
    if isinstance(value,str):
        try:
            value = json.loads(value)
        except ValueError:
            return 'Unstructured content withheld'
    text = json.dumps(clean(value),ensure_ascii=False,indent=2)
    return text if len(text)<=16000 else text[:16000]+'\n[truncated]'


@contextmanager
def read(path):
    if path.resolve()!=path or not path.is_file() or path.stat().st_nlink!=1:
        raise OSError('Missing ledger')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.1)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        yield db


def captured(folder,key):
    path = folder/'private-inputs/previews.sqlite3'
    if path.exists():
        with read(path) as db:
            row = db.execute('SELECT preview FROM inputs WHERE id=? AND at>?',(key,time()-7*86400)).fetchone()
            if row:
                return PRIVATE.sub('[hidden]',row[0])
    return 'Input text not retained or expired'


def identifier(value):
    return value if isinstance(value,str) and re.fullmatch(r'[\w.:-]{1,150}',value) and not value.startswith('sk-') else None


def response_text(body):
    return [p.get('text') for item in body.get('output',[]) if item.get('type')=='message'
            for p in item.get('content',[]) if p.get('type')=='output_text']


def row(key,stamp,provider,task,state,place,allowed,**fields):
    level = 'error' if state in ERRORS else 'info' if state in ('ok','done','completed','answered') else 'warning'
    return dict(trace=key,at=stamp,service=provider,event=task,level=level,route=place,
                state=state,inspectable=bool(allowed),detail={k:v for k,v in fields.items() if v is not None})


def collection(folder,inspect,issues):
    with read(folder/'runs.sqlite3') as db:
        sql = """SELECT s.*,r.city,r.status run_state,json_extract(r.spec,'$.provider') provider
              FROM steps s JOIN runs r ON r.id=s.run WHERE lane IN ('codex','investigate')
              ORDER BY s.id DESC LIMIT 500"""
        for s in db.execute(sql):
            key = 'plan-'+str(s['id'])
            reply = json.loads(s['detail'] or '{}')
            rec = row(key,s['at'],'OpenAI' if s['provider']=='responses' else 'Codex',
                      'Investigation' if s['lane']=='investigate' else 'Planning',s['status'],
                      s['city']+' · run '+str(s['run']),s['run_state'] in CLOSED and s['status']=='ok',
                      model=identifier(s['label']),input=reply.get('input_tokens'),output=reply.get('output_tokens'),
                      totalTokens=reply.get('tokens') if type(reply.get('tokens')) is int else None)
            if inspect==key and rec['inspectable']:
                data = db.execute('SELECT body FROM transcript WHERE run=? AND event=? AND at=? LIMIT 1',
                                  (s['run'],s['lane']+' input',s['at'])).fetchone()
                rec['content'] = dict(input=preview(data[0] if data else None),output=preview(reply))
            yield rec
        # A saved answer belongs to the last attempt only. A resume that reuses
        # the answer adds transcript lines, but no new verification call.
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='verification_calls'").fetchone():
            sql = """WITH calls AS (
                      SELECT c.*, c.rowid n, CASE WHEN instr(c.step,' / retry ')=0 THEN c.step
                      ELSE substr(c.step,1,instr(c.step,' / retry ')-1) END base
                      FROM verification_calls c ORDER BY c.rowid DESC LIMIT 500)
                    SELECT c.*,j.status,j.city,j.item,j.run,r.status run_state,
                           coalesce(m.model,j.model) model,
                           row_number() OVER (PARTITION BY c.job,c.base ORDER BY c.n DESC) attempt
                    FROM calls c JOIN verification_jobs j ON j.id=c.job
                    LEFT JOIN runs r ON r.id=j.run
                    LEFT JOIN review_rates m ON m.job=c.job AND m.step=c.step
                    WHERE NOT coalesce(j.comparison,0)"""
            for c in db.execute(sql):
                key = 'review-'+str(c['job'])+'-'+sha256(c['step'].encode()).hexdigest()
                if inspect and inspect!=key:
                    continue
                reply = db.execute('SELECT receipt FROM section_reviews WHERE job=? AND step=?',
                                   (c['job'],c['base'])).fetchone() if c['attempt']==1 else None
                receipt = json.loads(reply[0]) if reply else {}
                state = 'completed' if reply else 'pending' if c['status']=='working' and c['attempt']==1 else 'unconfirmed'
                allowed = reply and c['status']=='staged' and (not c['run'] or c['run_state'] in CLOSED)
                provider = 'Codex' if c['model'].startswith('codex:') else 'OpenAI'
                rec = row(key,c['at'],provider,c['step'],state,c['city']+' · #'+str(c['item'])+
                          ' · review '+str(c['job']),allowed,documentState=c['status'],input=c['inputs'],
                          output=c['outputs'],model=identifier(c['model']),response=identifier(receipt.get('response_id')),
                          inputHash=identifier(receipt.get('request_sha256')))
                if inspect==key and allowed:
                    answer = db.execute('SELECT answer FROM section_reviews WHERE job=? AND step=?',
                                        (c['job'],c['base'])).fetchone()[0]
                    rec['content'] = dict(input=captured(folder,key),output=preview(answer))
                yield rec
        items = db.execute("""SELECT f.*,r.city,r.status run_state,r.updated FROM field_work f JOIN runs r
                       ON r.id=f.run WHERE f.calls>0 ORDER BY r.updated DESC,f.item DESC LIMIT 50""").fetchall()
    workers = folder/'field-reviews'
    for item in items:
        i = int(item['item'])
        try:
            with read(workers/f'{i}.sqlite3') as db:
                for a in db.execute("""SELECT r.*,j.detail,j.state js,j.remote FROM requests r
                        JOIN jobs j ON r.job=j.id WHERE r.doc=? ORDER BY r.rowid DESC LIMIT 100""",(i,)):
                    key = 'source-'+str(i)+'-'+a['id']
                    codex = a['job'].startswith('codex_')
                    info = json.loads(a['detail'] or '{}')
                    response = json.loads(a['response'] or '{}')
                    envelope = response.get('response') or {}
                    body = envelope.get('body') or {}
                    usage = (response.get('tokens') if codex else body.get('usage')) or {}
                    fault = info.get('last_error') or {}
                    state = a['state']
                    if a['js']=='uncertain' or a['js']=='submitting' and item['run_state'] in CLOSED:
                        state = 'unconfirmed'
                    if a['error']:
                        state = 'failed'
                    allowed = item['run_state'] in CLOSED and item['status'] in ('staged','outside','done') and state=='done'
                    rec = row(key, info.get('submitted_at') or item['updated'],'Codex' if codex else 'OpenAI',
                              a['stage']+' · '+a['section'],state,item['city']+' · #'+str(i)+' · run '+str(item['run']),
                              allowed,model=identifier(a['model']),documentState=item['status'],
                              thread=identifier(info.get('thread')),turn=identifier(a['remote']) if codex else None,
                              response=identifier(a['remote']) if not codex else None,
                              request=identifier(envelope.get('request_id') or fault.get('request_id')),
                              http=fault.get('http') or envelope.get('status_code'),
                              error=identifier(fault.get('error')) if state!='done' else None,
                              input=usage.get('inputTokens' if codex else 'input_tokens'),
                              output=usage.get('outputTokens' if codex else 'output_tokens'),
                              costUSD=a['cost']/1e9 if not codex and a['cost'] is not None else None,
                              inputHash=identifier(info.get('rendered_sha256')),
                              timeSource='request' if info.get('submitted_at') else 'run update')
                    if inspect==key and allowed:
                        rec['content'] = dict(input=captured(workers,str(i)+':'+a['job']),
                                              output=preview(response.get('text') if codex else response_text(body)))
                    yield rec
        except (OSError,sqlite3.Error,TypeError,ValueError,KeyError):
            issues.add('Some collection receipts are unavailable')


def decisions(folder,inspect,issues):
    with read(folder/'desk.sqlite3') as db:
        sql = """SELECT s.*,r.city,r.state run_state,d.doc,d.stage current_stage
                FROM batch_steps s JOIN batch_files f ON f.id=s.file JOIN batch_runs r ON r.id=f.run
                JOIN docs d ON d.key=f.key
                WHERE s.provider IN ('responses','codex') ORDER BY s.id DESC LIMIT 250"""
        for s in db.execute(sql):
            key = 'decision-'+str(s['id'])
            info = json.loads(s['receipt'] or '{}')
            paid = s['provider']=='responses'
            rec = row(key,s['started'],'OpenAI' if paid else 'Codex',s['stage'],s['state'],
                      s['city']+' · '+s['doc'],s['run_state'] in CLOSED and s['current_stage']=='done' and s['state']=='done',
                      input=s['input'],output=s['output'],model=identifier(s['model']),
                      receipt=identifier(info.get('id')),costUSD=s['charge']/1e6 if paid and s['input'] is not None else None,
                      reservedUSD=s['charge']/1e6 if paid and s['input'] is None else None)
            if inspect==key and rec['inspectable']:
                job = db.execute('SELECT packet,response FROM jobs WHERE token=?',(s['token'],)).fetchone()
                packet = json.loads(job['packet'] or '{}')
                rec['content'] = dict(input=preview({k:packet[k] for k in ('task','instructions','pages','municipality') if k in packet}),
                                      output=preview(job['response']))
            yield rec
    home = folder/'hebrew'
    if not home.exists():
        return
    for path in sorted(home.glob('*/job.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:30]:
        if path.resolve()!=path or not re.fullmatch('[a-f0-9]{16}',path.parent.name):
            continue
        job = json.loads(path.read_bytes())
        manifest = job['manifest']
        mode = manifest['spec']['mode']
        # Paired candidates, evaluator input, roles and assignments stay blind.
        if mode not in ('hebrew_api','hebrew_direct') or job['id']!=path.parent.name:
            continue
        cities = {d['doc']:d['city'] for d in manifest['documents']}
        api = mode=='hebrew_api'
        arm = 'api' if api else 'direct'
        with read(path.parent/arm/'ledger.sqlite3') as db:
            for r in db.execute('SELECT * FROM '+('requests' if api else 'turns')+' ORDER BY rowid DESC LIMIT 200'):
                key = 'hebrew-'+job['id']+'-'+r['rid']
                if api:
                    saved = db.execute("""SELECT kind,request_id,http,raw FROM events WHERE rid=? AND
                            kind IN ('create','create_error','count_error','retrieve','retrieve_error')
                            ORDER BY seq DESC LIMIT 1""",(r['rid'],)).fetchone()
                    info = json.loads(r['receipt'] or '{}')
                    state = 'unconfirmed' if r['held'] is not None and r['cost'] is None else 'pending'
                    if r['accepted']:
                        body = json.loads(db.execute('SELECT raw FROM events WHERE seq=? AND rid=?',
                                                    (r['accepted'],r['rid'])).fetchone()[0])
                        state = body['status']
                    elif saved and saved['kind'].endswith('_error') and state!='unconfirmed':
                        state = 'failed'
                    fields = dict(request=identifier(saved['request_id']) if saved else None,
                                  http=saved['http'] if saved else None,response=identifier(r['remote']),
                                  clientRequest=r['rid'],costUSD=r['cost']/1e9 if r['cost'] is not None else None,
                                  reservedUSD=r['held']/1e9 if state=='unconfirmed' else None)
                    if saved and saved['kind'].endswith('_error'):
                        try:
                            error = json.loads(saved['raw'])
                            fields.update(error=identifier(error['error']),phase=identifier(error.get('phase')))
                        except ValueError:
                            fields['error'] = identifier(saved['raw'])
                    hashed = sha256(json.dumps([r['doc'],r['role'],r['turn']],ensure_ascii=False,
                                              separators=(',',':')).encode()).hexdigest()
                else:
                    state = r['state']
                    body = json.loads(r['output'] or '{}')
                    info = body.get('usage',{})
                    fields = dict(thread=identifier(body.get('thread')),turn=identifier(body.get('turn')),
                                  seconds=r['elapsed'],credits=info.get('estimated_credits'))
                    hashed = r['rid']
                rec = row(key,job['started'],'OpenAI' if api else 'Codex',r['role'],state,
                          cities[r['doc']]+' · '+r['doc'],job['state']=='finished' and state=='completed',
                          model=identifier(manifest['model']),input=info.get('input'),output=info.get('output'),
                          timeSource='job start',**fields)
                if inspect==key and rec['inspectable']:
                    prompt = captured(home,job['id']+':'+hashed)
                    if not api:
                        original = db.execute("SELECT raw FROM events WHERE rid=? AND kind='input' LIMIT 1",
                                              (r['rid'],)).fetchone()
                        if original and 'packet' in json.loads(original[0]):
                            prompt = preview(original[0])
                    rec['content'] = dict(input=prompt,output=preview(response_text(body) if api else body.get('answer')))
                yield rec


def enrichment(desk,inspect,issues):
    path = desk.folder/'queue.sqlite3'
    with read(path) as db:
        for r in db.execute("""SELECT w.*,j.remote,j.status FROM (SELECT * FROM work UNION ALL
                  SELECT * FROM previous) w JOIN jobs j ON w.job=j.id ORDER BY j.id DESC LIMIT 500"""):
            key = 'batch-'+str(r['job'])+'-'+r['k']
            raw = json.loads(r['raw'] or '{}')
            response = raw.get('response') or {}
            body = response.get('body') or {}
            usage = body.get('usage') or {}
            state = 'failed' if r['problem'] else 'completed' if r['result'] else r['status']
            rec = row(key,body.get('created_at') or path.stat().st_mtime,'OpenAI',r['stage'],state,
                      'Enrichment · job '+str(r['job']),state=='completed',model=identifier(body.get('model')),
                      batch=identifier(r['remote']),request=identifier(response.get('request_id')),
                      input=usage.get('input_tokens'),output=usage.get('output_tokens'),
                      costUSD=r['charged']/1e9 if r['charged'] is not None and usage else None,
                      reservedUSD=r['reserved']/1e9 if not usage else None,
                      timeSource='response' if body.get('created_at') else 'queue update')
            if inspect==key and rec['inspectable']:
                if not desk.lock.acquire(timeout=.1):
                    raise OSError('Enrichment is busy')
                try:
                    payload = desk.db.execute('SELECT payload FROM active WHERE k=?',(r['k'],)).fetchone()
                finally:
                    desk.lock.release()
                rec['content'] = dict(input=preview(payload[0] if payload else None),output=preview(r['result']))
            yield rec


def query(root,desk,data,inspect=None):
    days,offset,level,_,service,search = filters(data)
    if not root:
        raise OSError('Local workspaces unavailable')
    issues = set()
    records = {}
    for name,source,folder in (('Collection',collection,root/'municipal_data/collection/state'),
                               ('Decision',decisions,root/'runs/municipal_decisions'),
                               ('Enrichment',enrichment,desk)):
        try:
            for rec in source(folder,inspect,issues):
                if inspect:
                    if rec['trace']==inspect and rec['inspectable']:
                        return rec['content']
                    continue
                if (rec['at']>=time()-days*86400 and (not level or level==rec['level'])
                    and (not service or service==rec['service']) and
                    (not search or search.casefold() in json.dumps(rec,ensure_ascii=False).casefold())):
                    records[rec['trace']] = rec
        except (sqlite3.Error,OSError,ValueError,KeyError,TypeError,IndexError,AttributeError,RecursionError):
            issues.add(name+' history unavailable')
    if inspect:
        raise PermissionError('Unavailable or still under review')
    rows = sorted(records.values(),key=lambda r:r['at'],reverse=True)
    return dict(rows=rows[offset:offset+PAGE],more=len(rows)>offset+PAGE,
                counts=Counter(r['level'] for r in rows),error=' · '.join(sorted(issues)))
