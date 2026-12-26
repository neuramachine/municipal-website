"""No inference. Regression against the original response and a separate transport fixture."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sys
import verify_agent_research as web
import verify_investigation as demo
from municipal_research import coordinator,ledger,contracts as c,evidence,investigation as inv,regions
from municipal_research.preflight.live import PREVIOUS,ROOT,load,Run
sys.path.insert(0,str(Path(__file__).resolve().parent))

class Agent(unittest.TestCase):
    def setUp(self):
        self.saved=load(PREVIOUS/'worker-05.json')
        self.pages=self.saved['packet']['pages']
        snap=load(ROOT/'inventory.json')
        bank=evidence.Inventory(ROOT,snap)
        rendered=[evidence.render(ROOT,item,1,*evidence.PROCESS)[1] for item in bank.docs.values()]
        self.bindings={h:next(b for b in rendered if b['image']==x['image']) for h,x in self.pages.items()}
        self.raw=c.parse(self.saved['raw'],c.SCHEMAS['translate'])
        self.provisional=lambda row:inv.provisional(row,self.pages,self.bindings)

    def test_unmodified_provisional(self):
        units,issues=self.provisional(self.raw)
        self.assertEqual((len(units),issues),(16,[]))
        self.assertTrue(all(not x['reason'] and 'id' not in x for x in units.values()))
        self.assertEqual(sum(len(x['cells']) for x in units.values()),15)
        self.assertEqual(json.loads(self.saved['raw']),self.raw)
        row=deepcopy(self.raw)
        del row['units'][0]['reason']
        self.assertEqual(self.provisional(row)[0],units)

    def test_local_hold(self):
        for change in [dict(page='outside'),dict(status='unresolved',reason='fold across the text'),
                       dict(english=''),dict(box=[0,1,3,5])]:
            raw=deepcopy(self.raw)
            raw['units'][0].update(change)
            good,issues=self.provisional(raw)
            self.assertEqual((len(good),len(issues)),(15,1))
        raw=deepcopy(self.raw)
        raw['units'][14]['english']=raw['units'][14]['english'].replace('31','39')
        self.assertEqual(len(self.provisional(raw)[0]),15)

    def test_ownership_condition_and_wrong_translation(self):
        base=self.provisional(self.raw)[0]
        for key in ('amount','owner','omission','negation'):
            raw=deepcopy(self.raw)
            rows=raw['units']
            if key=='omission':
                del rows[8]
            elif key=='negation':
                rows[2]['english']='Safety approval was attached to the installation file'
            else:
                old,new=('861','816') if key=='owner' else ('31','39')
                for field in ('english','original'):
                    rows[14][field]=rows[14][field].replace(old,new)
                rows[14]['cells']=[v.replace(old,new) for v in rows[14]['cells']]
            a,b=regions.align(base,self.provisional(raw)[0])
            self.assertEqual(sum(k in b and b[k]['english']==v['english'] for k,v in a.items()),15)
            if key=='negation':
                self.assertEqual(len(set(a)&set(b)),16)
                self.assertEqual(inv.verdicts({'verdicts':[]},{'r1'}),{})

    def test_rejection_unrelated_and_unverified(self):
        for kind,reason in [('connection','Shared amount alone'),('fact','Interpretation, not direct')]:
            x=dict(kind=kind,cites=['u1','u2'])
            for decision in ['reject','hold']:
                with self.assertRaises(ValueError):
                    inv.admissible(x,{'b1':x},dict(decision=decision,corroboration=['b1'],reason=reason))
            with self.assertRaises(ValueError):
                inv.admissible(x,{'b1':dict(x,cites=['u3'])},dict(decision='confirm',corroboration=['b1']))
        with self.assertRaisesRegex(ValueError,'independent direct'):
            inv.admissible(dict(kind='fact',cites=['u1']),{'b1':dict(kind='inference',cites=['u1'])},
                           dict(decision='confirm',corroboration=['b1']))
        with self.assertRaises(ValueError):
            inv.references(['u2'],{'u1':1})
        with self.assertRaises(ValueError):
            inv.check_values('Spent 39000',[dict(original='31')],['31000'])

    def test_unauthorized_source(self):
        x=next(iter(load(ROOT/'inventory.json')['objects'].values()))
        with self.assertRaises(ValueError):
            evidence.original(ROOT,dict(x,sha='1'*64),*evidence.PROCESS)
        with self.assertRaises(ValueError):
            evidence.original(ROOT,x,'generate')

    def test_finance(self):
        units=list(self.provisional(self.raw)[0].values())
        bank={'u'+str(i):dict(row,id=str(i)) for i,row in enumerate(sorted(units,key=lambda x:x['box'][1]))}
        def find(text):
            return next(k for k,v in bank.items() if text in v['original'])
        t=dict(header=find('הוצאה בפועל'),units=find('באלפי'),period=find('מצטבר'),rows=[find('רכישת תנור לבית')],
               columns=['owner','label','approved','expenditure','balance'],currency='ILS',scale=1000,basis='cumulative',reason='Header')
        money=list(inv.table_rows(t,bank))
        self.assertEqual([m['money']['amount'] for m in money],['48000','31000','17000'])
        self.assertEqual(money[1]['subject'],'861')
        with self.assertRaises(ValueError):
            list(inv.table_rows(dict(t,period=find('ישיבה')),bank))
        with self.assertRaises(ValueError):
            list(inv.table_rows(dict(t,columns=['label']*5),bank))
        other=list(inv.table_rows(dict(t,rows=[find('תיקון תנור במרכז')]),bank))
        self.assertNotEqual(money[0]['subject'],other[1]['subject'])

    def test_coverage_is_not_an_event(self):
        case=object.__new__(inv.Investigation)
        case.scope={'horizon':'2025-06-30'}
        case.holds,case.money,case.deltas=[],[],[]
        case.bank={'u1':dict(id='s',original='הודעה 22/05/2025')}
        case.units,case.aliases={'s':case.bank['u1']},{'s':'u1'}
        case.snapshot,case.reviews,case.graph,case.job={},{},{},'fixture'
        gap=dict(kind='gap',subject='Service',statement='Through 30/06/2025, no evidence of service',
                 cites=['u1'],reason='Record only describes an installation')
        bad=[dict(gap,kind='action',statement='Started 30/06/2025'),
             dict(gap,statement='Missing through 01/07/2025'),dict(gap,statement='Missing 52 forms through 30/06/2025')]
        row,=case.candidates(dict(findings=[gap]+bad,links=[]),'research','author')
        self.assertEqual((len(case.holds),row['coverage_through']),(3,'2025-06-30'))
        with self.assertRaisesRegex(ValueError,'Uncorroborated coverage'):
            inv.admissible(row,{'b':gap},dict(decision='confirm',corroboration=['b']))
        key=case.knowledge('gap','Service',gap['statement'],['u1'],gap['reason'],
                           coverage_through=row['coverage_through'],basis='uncertainty')
        self.assertEqual((case.graph[key]['date'],case.graph[key]['date_role']),('',''))
        self.assertEqual(case.graph[key]['coverage_snapshot'],c.digest(case.snapshot))
        case.graph['event']=dict(kind='event',support=['s'])
        case.validated={'k1':key,'k2':'event'}
        ans=dict(question='האם השירות החל?',answer='עד 2025-06-30 אין תיעוד לכך.',reason='Missing evidence',claims=['k1'])
        output=case.candidates(dict(answers=[ans,dict(ans,claims=['k2'])]),'editorial','author')
        self.assertEqual((len(output),len(case.holds)),(1,4))

    def test_frozen_holds_offline(self):
        case=object.__new__(inv.Investigation)
        before=load(ROOT.parent/'proposal.json')
        case.scope=load(ROOT/'inventory.json')
        case.holds,case.money=[],[]
        case.graph,case.units=before['objects'],before['units']
        rows=sorted(case.units.values(),key=lambda x:(x['sha'],x['physical'],x['box'][1],x['box'][0]))
        case.bank={'u'+str(i):x for i,x in enumerate(rows,1)}
        case.aliases={x['id']:k for k,x in case.bank.items()}
        case.validated={'k'+str(i):k for i,k in enumerate(sorted(case.graph),1)}
        def response(n):
            return json.loads(load(ROOT.parent/('worker-%02d.json'%n))['raw'])
        for seq in (9,10):
            gap,=[x for x in response(seq)['findings'] if x['kind']=='gap']
            item,=case.candidates(dict(findings=[gap],links=[]),'research','offline')
            self.assertEqual(item['coverage_through'],case.scope['horizon'])
        for seq in (12,13):
            pending,=[x for x in response(seq)['answers'] if case.scope['horizon'] in x['answer']]
            self.assertFalse(case.candidates(dict(answers=[pending]),'editorial','offline'))
        self.assertEqual(len(case.holds),2)
        self.assertEqual(case.graph,load(ROOT.parent/'proposal.json')['objects'])

    def test_offline_projection(self):
        with TemporaryDirectory() as folder:
            root=Path(folder).resolve()/'exercise'
            snap,extension=demo.transit.seed(root,demo.FOLDER)
            snap['objects']={'extension':extension,'schedule':snap['objects']['schedule']}
            ledger.initialize(root)
            ledger.observe(root,snap)
            job=ledger.plan(root,demo.transit.OBJECTIVE,investigation=True)
            ids={evidence.page((root/(item['sha']+'.pdf')).read_bytes(),1)[1]:name for name,item in snap['objects'].items()}
            calls=[]
            def submit(p,images,rules,schema,check,receipt):
                task=p['task']
                calls.append(task)
                blind=p['role']=='blind'
                if task=='discover':
                    out=dict(requests=[] if p['checked'] else [
                        dict(kind='read',source_or_query=x['doc'],pages=[1],reason='Read notice') for x in p['inventory']])
                elif task=='reading':
                    units=[]
                    for h,b in images.items():
                        line,english,*_=demo.transit.TRANSCRIPTS[ids[b]+'-1'][0]
                        if blind:
                            english=english.replace('Pilot planned','Trial scheduled')
                        units.append(dict(page=h,lines=list(range(1,len(p['pages'][h]['lines'])+1)),
                                          english=english,original=line,cells=[],status='clear'))
                    out=dict(units=units)
                elif task=='reading_review':
                    out=dict(verdicts=[dict(id=k,decision='equivalent',reason='Same dates and actions') for k in p['disputes']])
                elif task=='research':
                    cites=list(p['passages'])
                    out=dict(findings=[dict(kind='action',subject='047/23',statement=('Extended' if blind else 'Continues')+
                        ' through 31.03.2025',cites=cites,reason='Updated notice')],links=[dict(kind='connection',
                        subject='047/23',target='Extension',statement='Same clinic service',cites=cites,reason='Number and service')],tables=[])
                elif task=='comparison':
                    out=dict(verdicts=[dict(id=k,decision='confirm',corroboration=list(p['comparison']),
                         reason='Same date in the extension') for k in p['candidates']])
                elif task=='editorial':
                    out=dict(answers=[dict(question='עד מתי ההסעה?',answer=('השירות הוארך' if blind else 'ההסעה נמשכת')+
                        ' עד 31.03.2025',claims=list(p['knowledge']),reason='Published extension')])
                else:
                    self.fail(task)
                return c.encode(dict(out,reason='Offline regression')),dict(totalTokens=50)
            rev=coordinator.run(root,job,simulation=submit)
            self.assertTrue(rev)
            before=len(calls)
            self.assertEqual(rev,coordinator.run(root,job,simulation=submit))
            self.assertEqual(before,len(calls))
            prepared=web.build(root,rev)
            self.assertTrue(prepared['encoder_inputs'] and prepared['edges'])
            self.assertTrue(web.rollback_checks(root,prepared)['revoked_rollback_denied'])

