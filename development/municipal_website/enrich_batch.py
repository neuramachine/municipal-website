"""Run one bounded offline action. Only submit, collect and recover contact OpenAI."""
import argparse
from contextlib import closing
from decimal import Decimal
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import secrets

import answer_timing
import enrichment as e
from enrichment import check, encode


class API:
    def __init__(self, key=None):
        self.key = key or os.environ.get('OPENAI_API_KEY')
        check(self.key, 'set OPENAI_API_KEY for network operations')
        check(isinstance(self.key, str) and re.fullmatch(r'[!-~]{1,1024}', self.key), 'invalid API key')

    def send(self, path, data=None, mime='application/json'):
        with answer_timing.span('OpenAI') as timing:
            return self._send(path,data,mime,timing)

    def _send(self,path,data,mime,timing):
        client_id = secrets.token_hex(16)
        if timing is not None:
            timing['request'] = client_id
        conn = HTTPSConnection('api.openai.com', timeout=120)
        try:
            conn.request('GET' if data is None else 'POST', '/v1/'+path, data,
                         {'Authorization':'Bearer '+self.key, 'Content-Type':mime, 'X-Client-Request-Id':client_id})
            response = conn.getresponse()
            if timing is not None:
                timing['http'] = response.status
                timing['request'] = response.getheader('x-request-id') or client_id
            check(200 <= response.status < 300, f'OpenAI HTTP {response.status} for {path}')
            return response.read()
        finally:
            conn.close()

    def upload(self, payload):
        boundary = secrets.token_hex(20)
        prefix = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nbatch\r\n'
                  f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="input.jsonl"'
                  '\r\nContent-Type: application/jsonl\r\n\r\n')
        data = prefix.encode()+payload+f'\r\n--{boundary}--\r\n'.encode()
        return json.loads(self.send('files',data,'multipart/form-data; boundary='+boundary))['id']

    def create(self, upload):
        body = dict(input_file_id=upload, endpoint='/v1/responses', completion_window='24h')
        return json.loads(self.send('batches',encode(body).encode()))['id']

    def get(self, remote):
        check(re.fullmatch(r'batch_[\w-]+',remote), 'invalid batch ID')
        return json.loads(self.send('batches/'+remote))

    def cancel(self, remote):
        check(re.fullmatch(r'batch_[\w-]+',remote), 'invalid batch ID')
        return json.loads(self.send('batches/'+remote+'/cancel', b''))

    def lines(self, file_id):
        check(re.fullmatch(r'file[\w-]+',file_id), 'invalid file ID')
        for line in self.send('files/'+file_id+'/content').splitlines():
            if line.strip():
                yield json.loads(line)


def plan(db, stage, expand, limit, budget):
    check(1 <= limit <= 1000 and budget.is_finite() and budget > 0, 'invalid batch limit or budget')
    remaining = int(budget * 10**9) - e.exposure(db)
    payload = bytearray()
    items = {}
    for key, body in e.eligible(db,stage,expand):
        args, cost = e.request(key,stage,body)
        line = encode(args).encode()+b'\n'
        if cost > remaining or len(payload)+len(line) > 16_000_000:
            break
        remaining -= cost
        payload.extend(line)
        items[key] = cost
        if len(items) == limit:
            break
    return bytes(payload), items


def submit(db, api, stage, expand, limit, budget, *, expected=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        check(not db.execute("SELECT 1 FROM jobs WHERE status!='closed'").fetchone(),
              'collect or reconcile the existing job first')
        data, items = plan(db,stage,expand,limit,budget)
        if expected is not None:
            check(expected == e.digest([stage,expand,limit,str(budget),items]),
                  'The plan changed. Preview it again before submitting.')
        check(items, 'no eligible requests within budget')
        job = db.execute("INSERT INTO jobs(stage,status,manifest) VALUES(?,'uploading',?)",
                         (stage,e.digest(list(items)))).lastrowid
        db.executemany('INSERT INTO work(k,stage,job,reserved) VALUES(?,?,?,?)',
                       ((key,stage,job,cost) for key,cost in items.items()))
    # Persist the reservation BEFORE either network side effect. No automatic POST retries.
    upload = api.upload(data)
    with db:
        db.execute("UPDATE jobs SET upload=?,status='creating' WHERE id=?",(upload,job))
    remote = api.create(upload)
    with db:
        db.execute("UPDATE jobs SET remote=?,status='submitted' WHERE id=? AND status='creating'",
                   (remote,job))
    return dict(job=job,batch=remote,requests=len(items),reserved_usd=sum(items.values())/1e9)


def reconcile(db, job, api=None, remote=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
        check(row and row['status'] in ('uploading','creating'), 'no uncertain submission')
        if remote:
            check(row['upload'] and api.get(remote)['input_file_id']==row['upload'],
                  'remote batch does not belong to this job')
            db.execute("UPDATE jobs SET status='submitted',remote=? WHERE id=?",(remote,job))
        else:
            # Only after the operator has verified that no batch was created.
            db.execute('DELETE FROM work WHERE job=?',(job,))
            db.execute("UPDATE jobs SET status='closed',terminal='confirmed unsent' WHERE id=?",(job,))
    return dict(job=job,recovered=remote or 'unsent')


def decode(db, key, stage, raw, reserve):
    model, _ = e.STAGES[stage]
    response = raw.get('response') or {}
    body = response.get('body') or {}
    usage = body.get('usage') or {}
    charged = reserve
    tokens = [usage.get(k) for k in ('input_tokens','output_tokens')]
    if all(type(n) is int and n>=0 for n in tokens):
        charged = sum(n*r for n,r in zip(tokens,e.RATES[model]))
    if (raw.get('error') or response.get('status_code')!=200 or body.get('status')!='completed'
            or body.get('error') or not re.fullmatch(re.escape(model)+r'(?:-\d{4}-\d\d-\d\d)?',
                                                    body.get('model',''))):
        return None, 'failed or incomplete response', charged
    try:
        parts = [part for out in body['output'] if out['type']=='message' for part in out['content']]
        check(len(parts)==1 and parts[0]['type']=='output_text', 'missing output or refusal')
        data = json.loads(parts[0]['text'])
    except (KeyError, TypeError, ValueError):
        return None, 'invalid or refused response', charged
    try:
        e.validate(data)
    except (KeyError, TypeError, ValueError):
        return None, 'invalid '+stage, charged
    return encode(data), 'ambiguous' if data['ambiguous'] else '', charged


def collect(db, api, job):
    row = db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
    check(row and row['status']=='submitted', 'job unavailable or already collected')
    batch = api.get(row['remote'])
    check(batch['input_file_id']==row['upload'] and batch['id']==row['remote'], 'wrong batch')
    status = batch['status']
    if status not in ('completed','expired','cancelled','failed'):
        return dict(job=job,status=status,counts=batch.get('request_counts') or {})
    expected = dict(db.execute('SELECT k,reserved FROM work WHERE job=?',(job,)))
    outputs = {}
    for field in ('output_file_id','error_file_id'):
        if batch.get(field):
            for raw in api.lines(batch[field]):
                key = raw['custom_id']
                check(key in expected and key not in outputs, 'foreign or duplicate batch ID')
                outputs[key] = raw
    with db:
        check(db.execute("""UPDATE jobs SET status='closed',terminal=?
                         WHERE id=? AND status='submitted'""",(encode(batch),job)).rowcount == 1,
              'already collected')
        for key,reserve in expected.items():
            # Require the edition used to submit, even for failed tasks.
            check(db.execute('SELECT 1 FROM active WHERE k=?',(key,)).fetchone(),
                  'use the same decision sources as the submitted job')
            raw = outputs.get(key, {})
            values = decode(db,key,row['stage'],raw,reserve) if raw else (None,'missing result',reserve)
            db.execute('UPDATE work SET raw=?,result=?,problem=?,charged=? WHERE job=? AND k=?',
                       (encode(raw),*values,job,key))
    return dict(job=job,status=status,received=len(outputs),expected=len(expected),
                outcomes=dict(db.execute('SELECT problem,count(*) FROM work WHERE job=? GROUP BY problem',
                                         (job,))),reserved_or_spent_usd=e.exposure(db)/1e9)


def retry(db,job):
    """Requeue transport failures once, preserving evidence and prior charges."""
    with db:
        db.execute('BEGIN IMMEDIATE')
        rows = db.execute("""INSERT INTO previous SELECT w.* FROM work w JOIN active a USING(k)
            WHERE w.job=? AND w.problem IN ('missing result','failed or incomplete response')
            AND NOT EXISTS(SELECT 1 FROM previous p WHERE p.stage=w.stage AND p.k=w.k)""",(job,)).rowcount
        check(rows,'no retryable requests')
        db.execute('DELETE FROM work WHERE job=? AND k IN (SELECT k FROM previous WHERE job=?)',(job,job))
    return dict(requeued=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--index', type=Path, required=True)
    p.add_argument('--state', type=Path)
    p.add_argument('--parity',type=Path,help='approved packing-parity.json from this edition')
    p.add_argument('--web-records',type=Path,help='independently reviewed official excerpts')
    p.add_argument('--desk-export',type=Path,help='verified Decision Desk export folder')
    commands = p.add_subparsers(dest='action',required=True)
    commands.add_parser('status')
    for name in ('plan','submit'):
        sub = commands.add_parser(name)
        sub.add_argument('stage',choices=list(e.STAGES))
        sub.add_argument('--expand',action='store_true')
        sub.add_argument('--limit',type=int,default=100)
        sub.add_argument('--budget',type=Decimal,default=Decimal('20'))
        if name=='submit':
            sub.add_argument('--allow-paid-upload',required=True,action='store_true')
    commands.add_parser('collect').add_argument('job',type=int)
    commands.add_parser('retry').add_argument('job',type=int)
    recover = commands.add_parser('recover')
    recover.add_argument('job',type=int)
    option = recover.add_mutually_exclusive_group(required=True)
    option.add_argument('--batch')
    option.add_argument('--confirmed-unsent',action='store_true')
    packet = commands.add_parser('packet')
    packet.add_argument('--archive',type=Path,required=True)
    packet.add_argument('--limit',type=int,default=10)
    packet.add_argument('output',type=Path)
    commands.add_parser('review').add_argument('records',type=Path)
    commands.add_parser('build').add_argument('output',type=Path)
    a = p.parse_args()
    os.umask(0o077)
    if a.action not in ('plan','status','build') and not a.state:
        p.error('supply a persistent private --state path')
    if a.state and a.state.resolve()==a.index.resolve():
        p.error('state must be separate from the research index')
    with closing(e.connect(a.index,a.state or ':memory:',a.parity,a.desk_export,a.web_records)) as db:
        if a.action=='status':
            return e.inventory(db)
        if a.action=='plan':
            payload, items = plan(db,a.stage,a.expand,a.limit,a.budget)
            return dict(**e.inventory(db),stage=a.stage,requests=len(items),bytes=len(payload),
                        reservation_usd=sum(items.values())/1e9,budget_usd=float(a.budget))
        if a.action=='submit':
            return submit(db,API(),a.stage,a.expand,a.limit,a.budget)
        if a.action=='collect':
            return collect(db,API(),a.job)
        if a.action=='retry':
            return retry(db,a.job)
        if a.action=='recover':
            return reconcile(db,a.job,API() if a.batch else None,a.batch)
        import enrichment_review as review
        if a.action=='packet':
            return review.packet(db,a.archive,a.output,a.limit)
        if a.action=='review':
            with a.records.open(encoding='utf8') as f:
                return review.record(db,[json.loads(line) for line in f if line.strip()])
        return review.build(db,a.output)


if __name__ == '__main__':
    print(json.dumps(main(),ensure_ascii=False,indent=2))
