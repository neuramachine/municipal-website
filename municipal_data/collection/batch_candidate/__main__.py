"""Run one authorized dispatch and monitor its receipts. Preparation is offline."""
import argparse
from decimal import Decimal
import json
from . import store as S, report as R, workflow as W, transport, quality, monitor
import ledger as L
from . import history

HOLDOUT=(32775,32334,32335,31850,12602,27125,30445,32453)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sample',choices=['candidate','holdout','recovery'],default='candidate')
    sub=parser.add_subparsers(dest='cmd',required=True)
    init=sub.add_parser('prepare',help='Prepare the local sample with GPT-6.2 Sol Low')
    init.add_argument('--mode',choices=W.pricing.MODES,default='standard')
    init.add_argument('--verify-classification',action='store_true',
                      help='Plan independent source validation for approval review')
    # Retain explicit Low arguments from earlier run commands without advertising overrides.
    for option in ('model','reviewer','adjudicate-model','proof-model'):
        init.add_argument('--'+option,choices=('gpt-6.2-sol',),help=argparse.SUPPRESS)
    for option in ('effort','review-effort','adjudicate-effort','proof-effort'):
        init.add_argument('--'+option,choices=('low',),help=argparse.SUPPRESS)
    sub.add_parser('history')
    sub.add_parser('document-review',help='Compare historical receipts with new offline source plans')
    context=sub.add_parser('context-review',help='Replay seven saved cases offline, without modifying the archive')
    context.add_argument('--search',help='Find literal text in the private context preview')
    sub.add_parser('replay',help='Read frozen holdout receipts and validated checks offline')
    recover=sub.add_parser('reconcile',help='GET a known response for an unmatched local job')
    recover.add_argument('job')
    recover.add_argument('response_id')
    sub.add_parser('offline')
    sub.add_parser('summary')
    sub.add_parser('changes').add_argument('ids',type=int,nargs='+')
    for command in ('status','pause','resume','poll'):
        sub.add_parser(command)
    item=sub.add_parser('inspect')
    item.add_argument('id',type=int)
    pages=sub.add_parser('pages',help='Open original page references and verified passages in a private candidate')
    pages.add_argument('id',type=int)
    pages.add_argument('--search',help='Search each verified range separately')
    sub.add_parser('pairs',help='Show paired predictions only after the source review')
    audit=sub.add_parser('score',help='Read independently validated checks for matched outputs')
    audit.add_argument('assessments')
    start=sub.add_parser('run',help='Poll, recover, clean up and submit eligible requests once')
    start.add_argument('--approved-usd',required=True,type=Decimal)
    start.add_argument('--send-public-evidence',action='store_true',required=True)
    start.add_argument('--queued-tokens',required=True,type=int)
    start.add_argument('--stall-minutes',type=int,default=monitor.DEFAULT_MINUTES,
                       help='Warn about inactivity in minutes. Never cancel automatically')
    args=parser.parse_args()
    if args.cmd=='context-review':
        from . import context_review
        result=context_review.replay()
        if args.search is not None:
            result=context_review.search(result['documents'],args.search)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return
    if args.cmd=='document-review':
        from . import document_review
        print(json.dumps(document_review.run(HOLDOUT),ensure_ascii=False,indent=2))
        return
    if args.cmd=='replay':
        from . import replay
        print(json.dumps(replay.run(HOLDOUT),ensure_ascii=False,indent=2))
        return
    if args.cmd=='offline':
        from . import offline
        print(json.dumps(offline.run(HOLDOUT),ensure_ascii=False,indent=2))
        return
    if args.cmd=='history':
        print(json.dumps(history.replay(),ensure_ascii=False,indent=2))
        return
    if args.cmd in ('run','poll','reconcile'):
        started=False
        try:
            with S.open_pilot(args.sample) as db:
                if not S.setting(db,'config'):
                    parser.error('Run prepare first')
                if args.cmd=='run':
                    amount=args.approved_usd
                    L.require(amount.is_finite() and 0<amount<=3 and amount==amount.quantize(Decimal('.01')),
                              'This isolated pilot permits at most $3 total, in whole cents')
                    L.running()
                    L.require(not S.setting(db,'paused'),'Paused. Use poll for receipts only.')
                api=transport.API()
                if args.cmd=='run':
                    W.authorize(db,int(amount*W.DOLLAR),args.queued_tokens,args.stall_minutes)
                if args.cmd=='reconcile':
                    W.responses.reconcile(db,api,args.job,args.response_id,W.recheck)
                started=True
                W.tick(db,api,run=args.cmd=='run')
        except Exception:
            # An earlier job may already have been accepted before a later upload failed.
            if started:
                W.follow(args.sample,api)
            raise
        W.follow(args.sample,api,run=args.cmd=='run')
    with S.open_pilot(args.sample) as db:
        if args.cmd=='prepare' and args.sample=='recovery':
            from . import recovery
            if args.mode!='8h' or args.verify_classification:
                parser.error('Recovery uses its own 8h Sol Low plan')
            recovery.prepare(db)
        elif args.cmd=='prepare':
            S.prepare(db,HOLDOUT if args.sample=='holdout' else S.E.PILOT,
                      mode='verify' if args.verify_classification else 'primary')
            if args.sample=='candidate':
                R.freeze(db)
            W.plan(db,W.models(),args.mode)
        if not S.setting(db,'config'):
            parser.error('Run prepare first')
        if args.cmd=='changes':
            print(json.dumps(list(S.changes(db,args.ids)),indent=2,ensure_ascii=False))
            return
        if args.cmd in ('pause','resume'):
            with db:
                S.setting(db,'paused',args.cmd=='pause')
                S.event(db,args.cmd,'dispatch only')
        if args.cmd in ('pairs','score'):
            pairs=R.pairs(db)
            if args.cmd=='score':
                score=quality.summarize(pairs,L.read(args.assessments))
                score['excluded']=sorted({r[0] for r in db.execute('SELECT id FROM docs')}-set(score['reviewed']))
                print(json.dumps(score,indent=2))
            else:
                print(json.dumps([dict(pair=v,prediction_sha256=R.E.digest(v))
                                  for v in pairs.values()],ensure_ascii=False,indent=2))
            return
        if args.cmd=='pages':
            from . import context_review
            p=S.packet(db,args.id)
            raw=db.execute('SELECT result FROM docs WHERE id=?',(args.id,)).fetchone()[0]
            result=json.loads(raw) if raw else {}
            proof=result.get('proof') or W.preview_proof(db,p)
            print(json.dumps(context_review.page_preview(p,proof,args.search),ensure_ascii=False,indent=2))
            return
        if args.cmd=='inspect':
            record=db.execute('SELECT id,state,detail,result FROM docs WHERE id=?',(args.id,)).fetchone()
            L.require(record,'Outside the pilot')
            result=dict(record)
            result['result']=json.loads(record['result'] or 'null')
            if record['state']=='blocked':
                result['inventory']=S.setting(db,'blocked/'+str(args.id))
            else:
                p=S.packet(db,args.id)
                result['evidence']={k:v for k,v in p.items() if k not in ('images','proof_images')}
            result['stages']=[dict(section=r['section'],stage=r['stage'],state=r['state'],error=r['error'],
                                   answer=json.loads(r['answer'] or 'null')) for r in db.execute(
                                       'SELECT * FROM requests WHERE doc=? AND seal=(SELECT seal FROM docs WHERE id=?) ORDER BY rowid',(args.id,args.id))]
            print(json.dumps(result,ensure_ascii=False,indent=2))
            return
        info=R.report(db)
        if args.cmd=='summary':
            print(json.dumps(info,ensure_ascii=False,indent=2))
            return
        records=info.pop('documents')
        print(S.ROOT/(args.sample+'.sqlite3'))
        print(json.dumps(info,ensure_ascii=False,indent=2))
        for r in records:
            print(r['id'],r['state'],r.get('detail') or r.get('reason') or '',
                  r.get('diagnostics') or '')
        for kind,detail in db.execute('SELECT kind,detail FROM events ORDER BY rowid DESC LIMIT 5'):
            print(kind,detail)


if __name__=='__main__':
    main()
