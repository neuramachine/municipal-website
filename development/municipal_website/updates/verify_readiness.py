"""Bounded offline replay with an independently authored parent and one additional Hebrew notice."""
from hashlib import sha256
import argparse
import json
import os
from pathlib import Path
import subprocess
import verify_investigation as demo
from verify_investigation import ledger,coordinator,transit,ed,evidence,read,encode,digest,check,CITY
from research_targets import row

BASE=demo.WORK/'phase6c0'
QUESTION='clinic-bus'
PAYMENT='annual-payment'

def legacy(root,s):
    demo.parent(root)
    base=read(root/'website.json')
    t=base['timeline']
    def source(name,pages):
        h=s['objects'][name]['sha']
        t['source_copies'][h]='doc-'+h[:20]
        t['source_formats'][h]='pdf'
        return dict(sha=h,pages=pages,title='מסמך מקור',format='pdf')
    wording='ניסוי ההסעה למרפאה מתוכנן עד סוף דצמבר.'
    title='עד מתי תפעל ההסעה למרפאה?'
    t['questions'].append(dict(id=QUESTION,city=CITY,title=title,answer=wording,records=[],issue='transit',
        citations=[],parts=[dict(text=wording,refs=[],sources=[source('schedule',[1])],basis='מסמכים')],category='מידע לתושב'))
    t['menu_questions'].append(dict(id=QUESTION,city=CITY,title=title,audience='resident',kind='question',
        terms=title,detail={},priority_order=1,rank=2,records=[]))
    t['events'][PAYMENT]=dict(id=PAYMENT,issue='transit',record=None,kind='evidence',heading='תשלומים להסעה',
         body='פורסם דיווח שנתי',observed='2024',display_date='2024',issuer='קצרין',seq=1,
         source=source('statement',[16,17]),source_title='מסמך מקור',date_role='reporting year',role='reporting year',
         pages=[16,17])
    base['history']=[dict(id=QUESTION,review='Prior simulated editorial approval')]
    (root/'website.json').write_text(encode(base))
    return base

def confirmation(root,s,provider):
    script=Path(transit.__file__).with_name('confirmation.py')
    tmp=root/'confirmation.pdf'
    subprocess.run([str(Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3'),
                    str(script),str(tmp)],check=True)
    raw=tmp.read_bytes()
    h=sha256(raw).hexdigest()
    tmp.rename(root/(h+'.pdf'))
    image=evidence.page(raw,1)[1]
    (root/'confirmation.png').write_bytes(image)
    provider.known[sha256(image).hexdigest()]=[('מוקד עירוני | אישור מועד סיום הניסוי הסעה למרפאה 047/23 מועד הסיום המתוכנן נשאר 31.03.2025 20.01.2025',
        'Hotline confirmation 20.01.2025. Clinic 047/23 planned end remains 31.03.2025.',[],[40,155,970,880])]
    grant=dict(city=4100,uses=s['objects']['schedule']['rights'],revision=1)
    permissions=read(root/'permissions.json')
    permissions[h]=grant
    (root/'permissions.json').write_text(encode(permissions))
    s['objects']['notice']=dict(kind='source',grant=digest(grant),rights=grant['uses'],sha=h,
                                 publisher='4100',publisher_date='2025-01-20')
    provider.discovery="""
if not p['previous']:
    doc=p['changed'][0]
elif len(p['previous'])==1:
    doc=next(src['doc'] for x in p['affected'] if x['kind']=='chronology' for src in x['originals']
             if not any(y['kind']=='condition' and src in y['originals'] for y in p['affected']))
else:
    emit('The new notice corroborates the date',requests=[])
emit('Verify dates',requests=[dict(kind='read',query='',doc=doc,pages=[1],reason='Check both notices')])
"""

def changes(proposal,site,mode):
    result={}
    for k,x in proposal['objects'].items():
        if x['kind']=='answer':
            ident=QUESTION
        elif x['kind']=='event_copy' and x['key']=='payments':
            ident=PAYMENT
        else:
            continue
        result[k]=dict(id=ident,before=digest(row(site,ident)),revision=x['revision'],
            action=('correct' if mode=='A' else 'extend' if mode=='B' and ident==QUESTION else 'confirm'),
            reason='Simulated source and date comparison of this exact parent row')
    return result

def run(root,after_research=None):
    s,extension=transit.seed(root,demo.FOLDER)
    ledger.initialize(root)
    base=legacy(root,s)
    parent=None
    prior=base['timeline']
    result={}
    for mode in 'ABC':
        provider=transit.Provider(demo.FOLDER)
        provider.ambiguous=True
        if mode=='B':
            s['objects']['extension']=extension
        if mode=='C':
            confirmation(root,s,provider)
        ledger.observe(root,s)
        def plan():
            return ledger.plan(root,transit.OBJECTIVE,'B' if parent else 'A',parent,limits=dict(group_pages=2))
        job=plan()
        rev=coordinator.run(root,job,simulation=provider)
        check(rev,ledger.status(root,job)['reason'])
        count=len(provider.seen)
        check(plan()==job and coordinator.run(root,job,simulation=provider)==rev and len(provider.seen)==count,'Replay')
        with ledger.db(root) as db:
            proposal=ledger.seal(db,rev)
            judgments={k:json.loads(x) for k,x in db.execute('select field,data from findings where job=?',(job,))}
        edits=changes(proposal,prior,mode)
        if after_research:
            after_research(root,rev,mode,edits)
        ed.propose(root,rev,digest(base),edits)
        key=demo.project(root,rev)
        site=read(root/key/'timeline.json')
        with ledger.db(root) as db:
            files=json.loads(db.execute('select files from editions where id=?',(key,)).fetchone()[0])
        check(site['records']==prior['records'] and row(site,'vote')==row(prior,'vote') and
              row(site,'library-status')==row(prior,'library-status'),'Changed unrelated content')
        if mode=='C':
            check(site==prior,'Confirmation changed website')
        report=root/(mode+'.json')
        report.write_text(json.dumps(dict(proposal,judgments=judgments,manifest=files,status=ledger.status(root,job)),
                                     ensure_ascii=False,indent=2))
        packet=root/(mode+'-retrieval.json')
        packet.write_text(json.dumps(ed.lookup(root,key,'047/23'),ensure_ascii=False,indent=2))
        result[mode]=dict(edition=key,revision=rev,job=job,question=QUESTION,turns=count,replay_turns=0,
             packet=str(packet),report=str(report),website=str(root/key/'timeline.json'),
             knowledge=str(root/key/'knowledge.sqlite3'),holds=proposal['holds'],
             url=f'http://127.0.0.1:{32273+"ABC".index(mode)}/?question={QUESTION}&layer=2')
        prior=site
        parent=rev
    (root/'results.json').write_text(json.dumps(result,indent=2))
    return result

if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['run','serve'])
    parser.add_argument('--example',default='readiness')
    args=parser.parse_args()
    check(args.example.isalnum(),'Select a verification directory')
    root=BASE/args.example
    if args.action=='run':
        print(run(root))
    else:
        demo.serve(root,ports=[('A',32273),('B',32274),('C',32275)])
