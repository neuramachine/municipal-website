#!/usr/bin/env python3
"""One bounded unit at a time. The dashboard uses the same bounded workers."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sys
import time

import ledger as L
from bootstrap import initialize
import intake
import process
import review

def output(value):
    print(json.dumps(value,ensure_ascii=False,indent=2),flush=True)

def brief(db,city):
    authority = db.execute('SELECT * FROM authorities WHERE city=?',(city,)).fetchone()
    L.require(authority,'Use an exact municipality from the scope')
    def rows(sql):
        return [dict(x) for x in db.execute(sql,(city,))]
    return dict(city=city,code=authority['code'],home=authority['home'],paused=L.paused(),
        known_at_checkpoint=json.loads(authority['baseline']),
        open_gaps=rows('SELECT kind,group_concat(year) AS years FROM gaps WHERE city=? AND closed_by IS NULL GROUP BY kind'),
        next_originals=rows("""SELECT id,step,title,url,hints,years FROM items WHERE city=?
                           AND step IN ('process','initial','independent','adjudicate','proof','store') ORDER BY priority,id LIMIT 6"""),
        publisher_routes=rows("""SELECT id,url,title,status,hints FROM sources WHERE city=? AND kind!='file'
                                 ORDER BY status='ready' DESC, priority,id LIMIT 6"""),
        issues=rows('SELECT id,category,message FROM issues WHERE city=? AND resolved IS NULL ORDER BY id DESC LIMIT 5'))

def schedule(db,kind,city):
    if kind in ('process','store'):
        row = db.execute("""SELECT * FROM items WHERE step=? AND (? IS NULL OR city=?)
                    AND NOT EXISTS (SELECT 1 FROM issues WHERE entity='item' AND ref=items.id
                                    AND category='Storage' AND resolved IS NULL)
                    ORDER BY priority,id LIMIT 1""",(kind,city,city)).fetchone()
    else:
        group = "kind IN ('register','json','table','sitemap')" if kind=='register' else "kind IN ('file','article')"
        row = db.execute(f"""SELECT * FROM sources WHERE status='ready' AND {group} AND due<=?
                    AND (? IS NULL OR city=?) ORDER BY priority,due,id LIMIT 1""",(time.time(),city,city)).fetchone()
    return dict(row) if row else None

def do_work(db,kind,row,pages=(),*,check_catalogue=False):
    L.running()
    L.require(shutil.disk_usage(L.STATE).free>=intake.DOWNLOAD_DISK_RESERVE,'Archive disk reserve reached')
    try:
        with db:
            if kind=='process':
                return process.process(db,row,pages,check_catalogue=check_catalogue)
            if kind=='store':
                with L.worker_write(db):
                    return review.store(db,row)
            return {'source':row['id'],**intake.poll(db,row)}
    except Exception as exc:
        with L.worker_write(db):
            if kind=='process':
                if row['step']=='process':
                    L.change(db,row['id'],'downloaded','repair',str(exc)[:450])
                L.problem(db,row['city'],'item',row['id'],'Processing',exc)
            elif kind=='store':
                L.problem(db,row['city'],'item',row['id'],'Storage',exc)
            else:
                intake.failure(db,row,exc)
        raise

def submit_review(db,agent,answer,auto_store=True,checkpoint=None):
    """Keep the proof receipt durable, even if the separately committed import fails."""
    with L.desk_slot(),L.worker_write(db):
        result=review.submit(db,agent,answer,checkpoint)
        if result['stage']!='verified' or not auto_store:
            return result
        item=L.get(db,'items',result['id'])
        try:
            L.running()
            L.require(shutil.disk_usage(L.STATE).free>=intake.DOWNLOAD_DISK_RESERVE,'Archive disk reserve reached')
            receipt=review.store(db,item)
        except Exception as exc:
            # Commit the issue independently of the failing writer transaction.
            db.rollback()
            with db:
                L.problem(db,item['city'],'item',item['id'],'Storage',str(exc)[:400])
            raise
        return dict(receipt,stage='stored',step='done',detail='Imported and verified by archive readback.')

def cycle(db,args):
    L.running()
    # Rotate the starting lane even for callers doing only one operation per run.
    lanes = ['process','file','register'] if args.lane=='all' else [args.lane]
    if args.store_verified:
        lanes.insert(0,'store')
    completed = failed = 0
    for _ in range(args.limit):
        L.running()
        with L.exclusive('.worker.lock'):
            cursor = db.execute("SELECT value FROM meta WHERE key='lane'").fetchone()
            start = int(cursor[0]) if cursor else 0
            for offset in range(len(lanes)):
                index = (start+offset)%len(lanes)
                kind = lanes[index]
                row = schedule(db,kind,args.city)
                if row:
                    break
            else:
                break
            with db:
                db.execute("INSERT OR REPLACE INTO meta VALUES('lane',?)",(str((index+1)%len(lanes)),))
            try:
                output(do_work(db,kind,row))
                completed += 1
            except Exception as exc:
                L.running()
                output(dict(error=str(exc),lane=kind,id=row['id']))
                failed += 1
                if failed>=3:
                    break
        if kind in ('file','register'):
            time.sleep(1.25)
    output(dict(completed=completed,failed=failed))
    return failed

def edit_source(db,args):
    L.running()
    row = db.execute('SELECT hosts FROM authorities WHERE city=?',(args.city,)).fetchone()
    L.require(row,'Authority is outside the approved scope')
    hosts = json.loads(row[0])
    L.require(L.allowed(args.url,[L.domain(args.url)]) and args.evidence.strip(),'Require a public URL and exact publisher evidence')
    if args.kind=='json':
        L.require(args.field,'Set the public attachment field path')
    with db:
        if args.approve_host and L.domain(args.url) not in hosts:
            hosts.append(L.domain(args.url))
            db.execute('UPDATE authorities SET hosts=? WHERE city=?',(L.encode(hosts),args.city))
        ident = L.add_source(db,args.city,args.kind,args.url,args.title,[args.family] if args.family else [],
                             [],'manual',{'evidence':args.evidence,'field':args.field},hosts)
        if not ident:
            ident = db.execute('SELECT id FROM sources WHERE city=? AND url=? AND kind=?',
                               (args.city,args.url,args.kind)).fetchone()[0]
            if args.approve_host:
                db.execute("UPDATE sources SET status='ready',due=0 WHERE id=? AND status='check'",(ident,))
        L.event(db,'source',ident,'registered',dict(evidence=args.evidence,hosts=hosts))
        return L.get(db,'sources',ident)

def parser():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest='cmd',required=True)
    for cmd in ('init','status','pause'):
        subs.add_parser(cmd)
    subs.add_parser('serve').add_argument('--classification-worker',type=L.Path,
        help='Read completed source reviews from this local worker database. Requires operator approval.')
    subs.add_parser('brief').add_argument('city')
    run = subs.add_parser('run')
    run.add_argument('--city')
    run.add_argument('--lane',choices=['all','register','file','process'],default='all')
    run.add_argument('--limit',type=int,default=1)
    run.add_argument('--every-minutes',type=int)
    run.add_argument('--store-verified',action='store_true',help='Also store items that have completed source and text verification')
    view = subs.add_parser('page')
    view.add_argument('id',type=int)
    view.add_argument('number',type=int)
    for cmd in ('poll','process','store','retry','release'):
        tool = subs.add_parser(cmd)
        tool.add_argument('id',type=int)
        if cmd=='process':
            tool.add_argument('--ocr',type=int,nargs='+',default=[])
        if cmd=='release':
            tool.add_argument('--agent',required=True)
    take = subs.add_parser('take')
    take.add_argument('step',choices=review.STEPS)
    take.add_argument('--agent',required=True)
    take.add_argument('--id',type=int)
    take.add_argument('--city')
    submit = subs.add_parser('submit')
    submit.add_argument('path',type=Path)
    submit.add_argument('--agent',required=True)
    submit.add_argument('--defer-import',action='store_true',help='Leave a successful proof queued for a later import')
    storage = subs.add_parser('approve-storage')
    storage.add_argument('id',type=int)
    storage.add_argument('scope',help='Observed HTTPS object or a restricted directory ending in /')
    storage.add_argument('--evidence',required=True)
    add = subs.add_parser('add')
    add.add_argument('city')
    add.add_argument('kind',choices=['register','file','json','article','sitemap'])
    add.add_argument('url')
    add.add_argument('--title',default='')
    add.add_argument('--evidence',required=True)
    add.add_argument('--family',choices=['protocols','finance','audit','planning','work_plans','procurement','other'])
    add.add_argument('--field')
    add.add_argument('--approve-host',action='store_true')
    return p

def main():
    args = parser().parse_args()
    cmd = args.cmd
    if cmd=='pause':
        L.STATE.mkdir(exist_ok=True)
        (L.STATE/'PAUSE').touch()
        output(L.paused())
        return
    if cmd in ('init','serve'):
        initialize()
    if cmd=='serve':
        from dashboard import serve
        serve(args.classification_worker)
        return
    with closing(L.ledger()) as db:
        if cmd in ('init','status'):
            output(dict(paused=L.paused(),ledger=str(L.STATE/'collection.sqlite3'),
                steps=dict(db.execute('SELECT step,count(*) FROM items GROUP BY step')),
                source_status=dict(db.execute('SELECT status,count(*) FROM sources GROUP BY status')),
                gaps=dict(db.execute('SELECT kind,count(*) FROM gaps WHERE closed_by IS NULL GROUP BY kind'))))
        elif cmd=='brief':
            output(brief(db,args.city))
        else:
            L.running()
            if cmd=='run':
                L.require(1<=args.limit<=500 and (args.every_minutes is None or args.every_minutes>=5),
                          'Set 1 to 500 steps, with at least five minutes between passes.')
                while True:
                    failures = cycle(db,args)
                    if failures>=3 or not args.every_minutes:
                        return int(bool(failures))
                    for _ in range(args.every_minutes*60):
                        L.running()
                        time.sleep(1)
            elif cmd=='page':
                import pymupdf
                item = L.get(db,'items',args.id)
                L.require(item['step'] not in ('inspect','prior_review') and not item['doc'],'Use the existing source review path')
                with pymupdf.open(L.original(item),filetype='pdf') as pdf:
                    L.require(1<=args.number<=len(pdf),'Choose a physical page in the original')
                    page = pdf[args.number-1]
                    zoom = min(2.5,2600/max(page.rect.width,page.rect.height))
                    raw = page.get_pixmap(matrix=pymupdf.Matrix(zoom,zoom)).tobytes('png')
                L.running()
                output(dict(original=item['sha'],page=args.number,render=str(L.save_bytes(raw,'.png'))))
            elif cmd=='take':
                output(review.take(db,args.agent,args.step,args.id,args.city))
            elif cmd=='submit':
                output(submit_review(db,args.agent,L.read(args.path.resolve()),not args.defer_import))
            elif cmd=='release':
                with db:
                    L.require(db.execute('UPDATE items SET owner=NULL,expires=NULL WHERE id=? AND owner=?',
                                         (args.id,args.agent)).rowcount,'No matching claim')
            elif cmd=='approve-storage':
                import delegated_storage
                output(delegated_storage.approve(db,args.id,args.scope,args.evidence))
            elif cmd=='add':
                output(edit_source(db,args))
            else:
                with L.exclusive('.worker.lock'):
                    row = L.get(db,'sources' if cmd in ('poll','retry') else 'items',args.id)
                    if cmd=='retry':
                        L.require(row['status']=='failed','Only failed routes can be retried')
                        hosts = db.execute('SELECT hosts FROM authorities WHERE city=?',(row['city'],)).fetchone()
                        L.require(hosts and L.allowed(row['url'],json.loads(hosts[0])),'Verify the official host first')
                        with db:
                            db.execute("UPDATE sources SET status='ready',due=0,attempts=0 WHERE id=?",(row['id'],))
                            L.event(db,'source',args.id,'retry_queued',{})
                    else:
                        L.require(cmd!='poll' or row['status']=='ready','Source is on hold')
                        output(do_work(db,cmd,row,getattr(args,'ocr',())))

if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(1)

