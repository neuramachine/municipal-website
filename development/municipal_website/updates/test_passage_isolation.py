"""Local verification only. No permit, dispatch or generation of missing reviews."""
import json
import shutil
import sqlite3
import unittest
from copy import deepcopy
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from inputs import WORK
from municipal_research import contracts as c, coordinator, evidence, investigation as inv, ledger, passages, regions, worker
from municipal_research.fixtures import progressive as fx
import verify_agent_research as web


def archived():
    """Exercise the pre-semantic path with the six original, immutable returns."""
    run=WORK/'phase6c6'
    trace=json.loads((run/'trace.json').read_bytes())
    file=Path(trace['ledger']['file'])
    assert worker.file_sha(file)==trace['ledger']['sha256']
    with closing(sqlite3.connect(file.as_uri()+'?mode=ro',uri=True)) as db:
        snap=ledger.current(db)
        job=trace['job']
        scope=json.loads(db.execute('select scope from jobs where id=?',(job,)).fetchone()[0])
        sent={i:json.loads(p)['packet'] for i,p in db.execute('select seq,packet from turns where job=?',(job,))}
        replies=dict(db.execute("select seq,result from turns where state='returned' and job=?",(job,)))
    assert len(sent)==len(replies)==6
    for i,x in replies.items():
        assert x.encode()==(run/f'worker-{i:02d}.json').read_bytes()
    bank=evidence.Inventory(file.parent,snap)
    report=dict(ledger=trace['ledger']['sha256'],contract=c.CONTRACT,recorded_turns=6)
    class Replay(inv.Investigation):
        def __init__(self,root):
            self.root,self.job,self.scope,self.inv=root,job,scope,bank
            self.limits=scope['limits']
            self.size=self.limits['group_pages']
            self.graph,self.initial,self.units,self.pages,self.requires={},{},{},{},{}
            self.groups,self.queue,self.receipts,self.read_order,self.holds=[],[],[],[],[]
            self.cursors,self.reviews,self.decision_keys,self.parent={},{},{},{}
            self.opened,self.stale,self.tried=set(),set(),set()
            self.depth=self.joins=self.searches=self.seq=self.views=self.tokens=self.presented=0
            self.provider='archived responses only'

        def dispatch(self,packet,images,rules,schema):
            i=self.seq
            assert len(c.encode(packet))+len(rules)<=self.limits['characters']
            if i==7:
                assert packet['task']=='research' and not images
                report['eligible_english']=packet['passages']
                report['partial_pages']=packet['partial_pages']
                raise EndOfRecord
            if i<6:
                same=dict(packet,version=sent[i]['version'])
                assert same==sent[i],(i,[k for k in packet if same[k]!=sent[i].get(k)])
                self.tokens+=trace['submissions'][i-1]['tokens']
                return c.parse(replies[i],schema)
            assert i==6 and packet['pages']==sent[i]['pages']
            # The regenerated dispute IDs can differ. No matching by slot,
            # partial text, English similarity or the expected outcome.
            old={c.encode(d):k for k,d in sent[i]['disputes'].items()}
            verdicts={v['id']:v for v in c.parse(replies[i],schema)['verdicts']}
            mapped=[]
            pending=[]
            for k,d in packet['disputes'].items():
                prior=old.get(c.encode(d))
                if prior:
                    mapped.append(dict(verdicts.pop(prior),id=k))
                else:
                    pending.append(d)
            assert not verdicts
            report.update(reused_verdicts=len(mapped),no_saved_verdict=pending)
            return dict(verdicts=mapped)

    class EndOfRecord(Exception):
        pass
    with TemporaryDirectory() as temp:
        root=Path(temp).resolve()
        ledger.initialize(root)
        for name in ['permissions.json']+[s['sha']+'.pdf' for s in trace['pages'].values()]:
            if not (root/name).exists():
                shutil.copyfile(file.parent/name,root/name)
        app=Replay(root)
        with patch.object(worker,'signed_in',side_effect=AssertionError('No inference')):
            try:
                app.discover()
            except EndOfRecord:
                pass
        assert 'eligible_english' in report
        report['pages']={}
        for label,p in sent[4]['pages'].items():
            d,n=p['document'],p['physical']
            state=app.inv.state[d]
            report['pages'][label]=dict(document=d,physical=n,source=trace['pages'][label]['file'],
                translated=n in state['translated'],**state['passages'][str(n)])
        report.update(holds=app.holds,units=app.units,requires=app.requires,
                      aliases=app.aliases,review_count=len(app.reviews))
        with ledger.db(root) as db:
            checks={}
            for field,data in db.execute('select field,data from findings where job=? order by field',(job,)):
                record=json.loads(data)
                assert c.digest(record)==app.reviews[field]
                u=record['initial'] or record['independent']
                final=record['final']
                key=c.digest(dict(final,grant=bank.docs[bank.handles[final['sha']]]['grant'])) if final else None
                checks[field]=dict(physical=u['physical'],lines=u['lines'],result=record['result'],
                                   reason=record['reason'],reading=key,eligible=key in app.units)
            report['review_trace']=checks
        report['recall']=app.recall(sent[4]['pages']['p1']['document'],[3,9])
        report['continuation_available']=bool(app.discovery_context(0)['continuations'])
        report['payload_characters']=len(c.encode(report['eligible_english']))
    assert worker.file_sha(file)==trace['ledger']['sha256']
    return report


class Isolation(unittest.TestCase):
    def test_archived(self):
        replay=archived()
        self.assertEqual(replay['reused_verdicts'],45)
        self.assertTrue(replay['continuation_available'])
        self.assertTrue(all(not p['translated'] for p in replay['pages'].values()))
        def line(page,n):
            return [u for u in replay['units'].values() if u['physical']==page and n in u['lines']]
        self.assertFalse(line(3,6) or line(3,7))
        self.assertFalse(any('adding two' in x['english'] for x in replay['recall']))
        self.assertTrue(all(line(9,i) for i in (8,9,10)))
        self.assertFalse(line(9,3))
        row,=[u for u in line(19,10) if u['cells'][0]=='344']
        self.assertFalse(any(u['cells'][0]=='535' for u in line(19,10)))
        needs=[replay['units'][k] for k in replay['requires'][row['id']]]
        self.assertEqual({n for u in needs for n in u['lines']},{7,8,9,10})
        self.assertTrue(any(u['cells'] for u in needs))
        pending=replay['no_saved_verdict']
        self.assertEqual(len(pending),2)
        outstanding=[x for x in replay['review_trace'].values() if x['result']=='validation_incomplete']
        self.assertEqual(len(outstanding),len(pending))
        self.assertTrue(all(not x['eligible'] and x['reading'] is None for x in outstanding))
        self.assertEqual({x['reading'] for x in replay['review_trace'].values() if x['eligible']},
                         set(replay['units']))
        self.assertTrue(any('right_original' in item and item['page']=='p2' for item in pending))
        self.assertTrue(any('3-on-3' in item['left'] and '3-on-3' in item['right'] for item in pending))
        self.assertNotIn(3,replay['pages']['p1']['uncovered'])
        self.assertNotIn('535',c.encode(replay['eligible_english']))
        self.assertEqual(set(replay['aliases']),set(replay['units']))

    def test_signed_values_and_columns(self):
        self.assertEqual(inv.numbers('3-on-3, -3, −3, 3 -3, 003'),['3','3','-3','-3','3','-3','003'])
        row=dict(original='001 | 23 | -7',english='001 | -7 | 23',cells=['001','23','-7'],
                 lines=[1],page='p',status='clear')
        with self.assertRaisesRegex(ValueError,'ownership'):
            inv.reading(row,{'p':dict(lines=[[0,5,500,70]])})

    def test_partial_through_projection(self):
        class Partial(fx.Script):
            def reply(self,p,images):
                task=p['task']
                if task=='reading_review':
                    assert len(p['disputes'])==1
                    key,dispute=next(iter(p['disputes'].items()))
                    assert dispute['right_original']==fx.ARCHIVE[5][0][0]
                    return dict(verdicts=[dict(id=key,decision='right',reason='Printed title has no question mark')])
                if task in ('research','editorial','comparison','discover'):
                    assert 'Power point prepared' not in c.encode(p)
                    assert 'workshop room was selected' not in c.encode(p)
                    assert 'location marked' not in c.encode(p)
                out=super().reply(p,images)
                if task=='reading' and len(p['pages'])==8:
                    keys={v['physical']:h for h,v in p['pages'].items()}
                    if p['role']=='blind':
                        out['units'][3]['status']='uncertain: unclear location'
                        out['dependencies']=[dict(page=keys[3],line=1,needs_page=keys[4],needs_line=1)]
                    else:
                        out['units'][4]['original']+='?'
                        out['dependencies']=[dict(page=keys[2],line=1,needs_page=keys[3],needs_line=1)]
                return out

        with TemporaryDirectory() as tmp,patch.object(worker,'signed_in',side_effect=AssertionError):
            root=Path(tmp).resolve()/'case'
            snapshot,_,readings=fx.seed(root)
            ledger.initialize(root)
            ledger.observe(root,snapshot)
            job=ledger.plan(root,fx.OBJECTIVE,investigation=True)
            script=Partial(readings)
            rev=coordinator.run(root,job,simulation=script)
            self.assertTrue(rev)
            with ledger.db(root) as db:
                data=ledger.validate_revision(db,rev,c.CONTRACT)
                self.assertEqual(data['verification'],'partial')
                self.assertFalse(data['publication_eligible'])
                self.assertEqual(data['coverage'][snapshot['objects']['archive']['sha']]['incomplete'],[2,3,4])
                self.assertTrue(any(x['physical']==5 and x['original']==fx.ARCHIVE[5][0][0]
                                    for x in data['units'].values()))
                self.assertFalse(any(x['physical'] in (2,3,4) for x in data['units'].values()))
                self.assertTrue(any(x['stage']=='delivery' for x in data['objects'].values()))
            self.assertEqual(rev,coordinator.run(root,job,simulation=lambda *a:self.fail('Repeated dispatch')))
            stage=web.build(root,rev)
            self.assertTrue(stage['questions'] and stage['encoder_inputs'])
            self.assertTrue(web.ed.lookup(root,'active','861',kind='money')['hits'])
            self.assertFalse(web.ed.lookup(root,'active','Power point prepared')['hits'])
            # Removing required context or injecting evidence outside the projected
            # membership must fail even before the website's independent hash checks.
            broken=deepcopy(data)
            unit=next(iter(broken['units'].values()))
            broken['coverage'][unit['sha']]['passages'][str(unit['physical'])]['eligible'].remove(unit['id'])
            with self.assertRaisesRegex(ValueError,'Ineligible'):
                ledger.validate_evidence(broken)
            broken=deepcopy(data)
            item=next(x for x in broken['objects'].values() if x['kind']=='fact')
            broken['requires'][item['support'][0]].append(next(k for k in data['units'] if k not in item['support']))
            with self.assertRaisesRegex(ValueError,'missing context'):
                ledger.validate_evidence(broken)

    def test_table_requires_heading_and_units(self):
        # One header and two rows in distinct line regions. A missing data
        # row leaves its neighbour intact. A missing heading blocks both.
        def project(which):
            raw={}
            rows={}
            for i,cells in enumerate([[],['Account','Paid'],['023','30'],['032','40']]):
                u=dict(lines=[i+1],sequence=i,id=str(i),cells=cells,
                       original=' | '.join(cells) or 'Thousands.',english=' | '.join(cells) or 'Thousands.')
                raw[i]=u
                rows[str(i)]=(u,u,None if i==which else u)
            return passages.project(dict(lines=[None]*4),rows,[],[raw,raw])
        for missing in (0,1):
            eligible,_,detail=project(missing)
            self.assertFalse(detail['complete'])
            self.assertFalse({'2','3'} & eligible.keys())
        eligible,needs,detail=project(2)
        self.assertEqual(set(eligible),{'0','1','3'})
        self.assertEqual(needs['3'],['0','1'])
        self.assertFalse(detail['complete'])

    def test_conflicting_original_requires_visual_choice(self):
        u=dict(lines=[1],box=[12,34,512,67],original='Grant 031',english='Grant 031',
               sha='a'*64,physical=3,image='b'*64,renderer='test',status='supported',cells=[],ordinal=1,reason='')
        different=dict(u,original='Grant 013',english='Grant 013')
        a,b,disputes=regions.reading_pairs({'one':u},{'two':different})
        self.assertEqual(disputes,{'one'})
        self.assertNotEqual(a['one']['original'],b['one']['original'])
        for alternative in ({'x':dict(different,physical=4)}, {'x':different,'y':different}):
            left,right,conflicts=regions.reading_pairs({'one':u},alternative)
            self.assertFalse(conflicts or left.keys() & right.keys())

    def test_finance_isolates_foreign_row_and_header(self):
        def unit(key,original,cells=None):
            return dict(id=key,sha='a'*64,original=original,cells=cells or [])
        case=object.__new__(inv.Investigation)
        case.bank={'r':unit('r','401 | 17',['401','17']),
                   'h':unit('h','Account | Paid',['Account','Paid']),
                   'other':unit('other','Account | Budget',['Account','Budget']),
                   'period':unit('period','31.01.2026'),'scale':unit('scale','Thousands of ILS')}
        case.requires={k:[] for k in case.bank}
        case.requires['r']=['h','period','scale']
        table=dict(header='h',units='scale',period='period',rows=['held','r'],
                   columns=['owner','expenditure'],currency='ILS',basis='cumulative',
                   scale=1000,reason='Printed heading and reporting units')
        with self.assertRaisesRegex(ValueError,'another table'):
            list(inv.table_rows(dict(table,header='other',rows=['r']),case.bank,case.requires))
        case.holds,case.money=[],[]
        with patch.object(case,'record'),patch.object(case,'knowledge') as admit:
            case.finance([dict(tables=[table]),dict(tables=[table])])
            self.assertEqual(admit.call_count,1)
            self.assertEqual(admit.call_args.kwargs['money']['amount'],'17000')
            self.assertEqual([item['row'] for item in case.holds],['held','held'])
