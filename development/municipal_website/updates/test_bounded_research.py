"""No provider, permit or live corpus. Exercise the actual coordinator and private consumers."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from test_autonomous_research import Researcher,seed,PRIVATE,web
from municipal_research import assignments,coordinator,contracts as c,investigation,ledger,passages,worker


class Split(Researcher):
    reviews=0

    def __call__(self,p,images,*args):
        raw,usage=super().__call__(p,images,*args)
        if p['task']=='reading_review' and self.reviews==2:
            # This turn was received. On resume it must come from the ledger.
            ledger.control(self.root,self.job,'pause')
        return raw,usage

    def reply(self,p,images):
        task=p['task']
        if task=='repair_context':
            assert p['role']=='author' and 'notebook' not in p and PRIVATE not in c.encode(p)
            assert set(p['errors'])=={'u2','u6'}
            assert p['submitted']['u6']['requires']==['p99:1']
            assert p['submitted']['u5']['page']=='p6'
            # Only the second owner can be resolved. The other must remain blocked.
            return dict(corrections=[dict(id='u6',requires=['u5'],reason='Condition on preceding page')])
        if task=='reading_review':
            self.reviews+=1
            assert len(images)==8
            ids={v['page'] for v in p['disputes'].values()}
            assert ids in ({'p6','p7'},{'p8'})
            return dict(verdicts=[dict(id=k,decision='left',reason='Correct text and source scope')
                                  for k in p['disputes']])
        out=super().reply(p,images)
        if task=='discover' and self.steps==2:
            out['requests'][1]['pages'].append(5)
        if task=='reading':
            old=out.pop('context')
            rows=out['units']
            for row in rows:
                row['requires']=[]
            for group in old:
                for n in group['units']:
                    rows[n-1]['requires']=[rows[j-1]['page']+':'+str(rows[j-1]['lines'][0])
                                            for j in group['requires']]
            if len(images)==8:
                for row in rows:
                    label=row['page']
                    # Padding exercises the serialized limit without altering any figure.
                    if label=='p5':
                        row['english']+=' '*11500
                    if p['role']=='author':
                        if label in ('p2','p7'):
                            row['requires']=['p99:1']
                    elif label in ('p5','p6','p7','p8'):
                        row['english']+='.'+' '*({'p5':0,'p6':6300,'p7':6300,'p8':10600}[label])
                    if label=='p7' and p['role']=='blind':
                        row['requires']=['p6:1']
        if task=='research' and not p['joint_review'] and len(p['passages'])==3:
            assert all(x['physical'] in (6,7,8) for x in p['passages'].values())
            out['findings'].append(dict(kind='fact',subject='861',statement='Paid 999999.',
                                    dates=[],reason='Unsupported amount',cites=list(p['passages'])))
        return out


def exercise_split(root):
    job,readings=seed(root,True)
    script=Split(root,job,readings)
    with patch.object(worker,'signed_in',side_effect=AssertionError('No inference')):
        assert coordinator.run(root,job,simulation=script) is None
        assert ledger.status(root,job)['state']=='paused'
        def findings(db):
            return {k:json.loads(data) for k,data in db.execute('select field,data from findings')}
        with ledger.db(root) as db:
            interrupted=findings(db)
            assert any(v['final'] and not v['adjudication'] for v in interrupted.values())
            assert any(v['final'] and v['adjudication'] for v in interrupted.values())
            assert db.execute('select count(*) from revisions').fetchone()[0]==0
        ledger.control(root,job,'resume')
        rev=coordinator.run(root,job,simulation=script)
        assert rev and script.reviews==2
        assert coordinator.run(root,job,simulation=lambda *a: (_ for _ in ()).throw(AssertionError()))==rev
    with ledger.db(root) as db:
        layer=ledger.validate_revision(db,rev,c.CONTRACT)
        final=findings(db)
        assert all(final[k]==v for k,v in interrupted.items())
        turns=[json.loads(p)['packet'] for p, in db.execute('select packet from turns order by seq')]
        assert len(turns)==len(set(script.turns))==len(script.turns)
        groups=[sorted(t['disputes']) for t in turns if t['task']=='reading_review']
        assert len(set(groups[0]+groups[1]))==3
        pending=[v for v in final.values() if v['result']=='validation_incomplete']
        assert len(pending)==1 and 'Packet limit' in pending[0]['reason'] and pending[0]['initial']['physical']==5
        assert all(x['physical'] not in (2,3,5) for x in layer['units'].values())
        installation,=[x for x in layer['objects'].values() if x['stage']=='installation']
        assert {u['physical'] for u in installation['evidence']}=={6,7}
        assert 'outside cited evidence' in c.encode(layer['holds'])
        assert '999999' not in c.encode(layer['objects'])
        assert not layer['publication_eligible'] and layer['verification']=='partial'
        assert any(t['task']=='discover' for t in turns[turns.index(next(t for t in turns if t['task']=='reading_review'))+1:])
        assert sum(t['task']=='repair_context' for t in turns)==1
    built=web.build(root,rev)
    assert len(built['questions'])==2 and len(built['edges'])==2 and built['encoder_inputs']
    assert '999999' not in c.encode(built) and PRIVATE not in c.encode(built)
    assert not web.ed.lookup(root,'active','Installation report')['hits']
    assert '48,000' in c.encode(built['questions']) and '31000' in c.encode(built['packets'])
    return dict(scripted=True,job=job,revision=rev,groups=groups,pending=pending[0]['reason'],
                decisions_preserved=len(interrupted),calls=script.calls,redispatches=0,
                ledger=str(root/'research.sqlite3'),website=built['questions'],knowledge=built['knowledge'],
                edition=str(root/built['edition']),retrieval=built['packets'],edges=built['edges'],
                encoder_inputs=len(built['encoder_inputs']),embeddings=False,publication_eligible=False)


class Bounded(unittest.TestCase):
    def test_interrupt_and_private_consumer(self):
        with TemporaryDirectory() as tmp:
            exercise_split(Path(tmp).resolve()/'case')

    def test_reference_owner_and_ambiguous_heading(self):
        pages={'p1':dict(document='a'),'p2':dict(document='a'),'p3':dict(document='b')}
        def unit(page,name,*refs):
            return dict(page=page,lines=[1],original=name,requires=list(refs))
        rows=[unit('p1','One'),unit('p1','Two'),unit('p2','Three','p1:1','p1:1 Tw'),
              unit('p3','Four','p1:1 One'),unit('p2','Five','p2:1 Five')]
        groups,errors=passages.references(dict(units=rows),pages)
        self.assertEqual(set(errors),{'u3','u4','u5'})
        self.assertEqual(groups[0]['requires'],[0,2])
        # No deletion, changed known requirement, self link or cross-document correction.
        for names in ([],['u1'],['u2','u1'],['u3','u2'],['u4','u2'],['u1','u1']):
            passages.correct(groups,errors,dict(corrections=[dict(id='u3',requires=names,reason='x')]),rows,pages)
            self.assertIn('u3',errors)
        passages.correct(groups,errors,dict(corrections=[dict(id='u3',requires=['u1','u2'],reason='x')]),rows,pages)
        self.assertNotIn('u3',errors)
        self.assertEqual(groups[0]['requires'],[1,2])
        # A legacy invalid dependent with no anchor has no defensible narrower scope.
        issue,=passages.context_issues(dict(units=rows,context=[dict(units=[99],requires=[100])]),pages)
        self.assertEqual(issue['documents'],['a','b'])

    def test_missing_declaration_is_not_independence(self):
        row=dict(page='p1',lines=[1],original='A',english='A',status='clear',cells=[])
        with self.assertRaises(ValueError):
            c.parse(c.encode(dict(units=[row],limitations=[],reason='Read')),assignments.TASKS['reading'][1],legacy=False)

    def test_review_capacity_and_duplicate_verdicts(self):
        app=object.__new__(investigation.Investigation)
        app.job='test'
        app.scope=dict(horizon='2025-01-01',objective='Inspect')
        app.limits=dict(c.LIMITS,turns=2,characters=4000)
        app.seq=app.views=app.tokens=0
        def ask(task,role,context,images):
            app.seq+=1
            if app.seq==2:
                raise coordinator.InvalidReturn('wrong fields')
            vote=dict(id='a',decision='confirm',reason='confirmed')
            return dict(verdicts=[vote,vote,dict(vote,id='b')])
        app.ask=ask
        groups=[[k] for k in 'abcd']
        def packet(ids):
            return dict(candidates={k:'a'*1650 for k in ids},comparison={'b':'independent'})
        outcome=list(app.adjudicate('comparison',groups,packet,{}))
        self.assertEqual([x[0] for x in outcome],groups)
        self.assertFalse(any(x[1] for x in outcome))
        self.assertIn('Malformed',outcome[1][2])
        self.assertIn('budget exhausted',outcome[2][2])
        self.assertEqual(app.seq,2)

    def test_token_exhaustion_preserves_completed_groups(self):
        class LowBudget(Split):
            def __call__(self,p,images,*args):
                raw,usage=super().__call__(p,images,*args)
                if p['task']=='reading_review':
                    status=ledger.status(self.root,self.job)
                    usage['totalTokens']=status['scope']['limits']['tokens']-status['tokens']
                return raw,usage
        with TemporaryDirectory() as tmp,patch.object(worker,'signed_in',side_effect=AssertionError):
            root=Path(tmp).resolve()/'case'
            job,readings=seed(root,True)
            script=LowBudget(root,job,readings)
            self.assertIsNone(coordinator.run(root,job,simulation=script))
            status=ledger.status(root,job)
            self.assertEqual(status['state'],'partial')
            self.assertEqual(status['tokens'],status['scope']['limits']['tokens'])
            self.assertEqual(script.reviews,1)
            with ledger.db(root) as db:
                records=[json.loads(data) for data, in db.execute('select data from findings')]
                self.assertTrue(any(x['final'] and x['adjudication'] for x in records))
                self.assertTrue(any(x['result']=='validation_incomplete' and 'reserve' in x['reason']
                                    for x in records))
                self.assertFalse(db.execute('select 1 from revisions').fetchone())
            self.assertIsNone(coordinator.run(root,job,simulation=lambda *a:self.fail('Exhausted job restarted')))

def archived_replay():
    """Rebuild only the pre-semantic path. No unsaved adjudicator response."""
    from collections import Counter
    from contextlib import closing
    from hashlib import sha256
    import shutil
    import sqlite3
    from inputs import WORK
    from municipal_research import evidence,lead,regions

    run=WORK/'phase6c9'
    trace=json.loads((run/'trace.json').read_bytes())
    old=json.loads((run/'packet-check.json').read_bytes())
    job=trace['job']
    path=Path(trace['ledger']['file'])
    assert worker.file_sha(path)==trace['ledger']['sha256']
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        snap=ledger.current(db)
        scope=json.loads(db.execute('select scope from jobs where id=?',(job,)).fetchone()[0])
        turns={n:(json.loads(p)['packet'],raw,json.loads(usage)) for n,p,raw,usage in db.execute(
            "select seq,packet,result,usage from turns where state='returned' and job=?",(job,))}
        coverage=json.loads(db.execute("select detail from history where stage='coverage' and job=? "
                                        "order by rowid desc limit 1",(job,)).fetchone()[0])
        logged=[json.loads(x)['units'] for x, in db.execute("select detail from history where "
                "stage='provisional reading' and job=? order by rowid",(job,))]
    assert len(turns)==4
    for i,(_,raw,_) in turns.items():
        assert raw.encode()==(run/f'worker-{i:02d}.json').read_bytes()
    pages=turns[3][0]['pages']
    assert pages==turns[4][0]['pages']==old['packet']['pages']
    chosen=[(p['document'],p['physical']) for p in pages.values()]
    plans=[]
    provisional=[]

    class Replay(investigation.Investigation):
        def dispatch(self,p,images,rules,schema):
            assert self.seq in (3,4) and dict(p,version=turns[self.seq][0]['version'])==turns[self.seq][0]
            assert all(sha256(raw).hexdigest()==pages[tag]['image'] for tag,raw in images.items())
            self.tokens+=turns[self.seq][2]['totalTokens']
            self.views+=len(images)
            return c.parse(turns[self.seq][1],schema)

        def log(self,stage,data):
            if stage=='provisional reading':
                provisional.append(data)
            super().log(stage,data)

        def adjudicate(self,task,groups,build,images):
            assert task=='reading_review'
            with ledger.db(self.root) as db:
                prior=Counter(json.loads(x[0])['result'] for x in db.execute('select data from findings'))
            assert prior=={'confirmed':42,'unable_to_judge':21}
            for ids,issue in self.review_plan(task,groups,build,images):
                assert not issue,issue
                p,rules,schema=self.prepare(task,'adjudicator',build(ids))
                assert images.keys()==pages.keys()
                assert all(sha256(img).hexdigest()==pages[h]['image'] for h,img in images.items())
                assert all(v==old['packet']['disputes'][k] for k,v in p['disputes'].items())
                # Number the unsent plans for inspection only. No actual receipt or token charge.
                p['assignment']=c.digest([job,task,'adjudicator',5+len(plans)])
                plans.append(dict(size=len(c.encode(p))+len(rules),reserve=worker.reserve(p,images,rules,schema),
                                  ids=ids,images=len(images),packet=p,rules=rules,sent=False))
                yield ids,{},'No historical adjudication. Offline inspection only.'

    with TemporaryDirectory() as tmp,patch.object(worker,'signed_in',side_effect=AssertionError):
        root=Path(tmp).resolve()
        ledger.initialize(root)
        for name in {'permissions.json'}|{x['sha']+'.pdf' for x in trace['pages'].values()}:
            shutil.copyfile(path.parent/name,root/name)
        app=object.__new__(Replay)
        app.root,app.job,app.scope,app.inv=root,job,scope,evidence.Inventory(path.parent,snap)
        app.limits,app.provider=scope['limits'],'Offline immutable receipts'
        app.graph,app.initial,app.units,app.pages,app.requires={},{},{},{},{}
        app.groups,app.read_order,app.holds=[],[],[]
        app.cursors,app.reviews,app.decision_keys,app.parent={},{},{},{}
        app.opened,app.stale={d for d,n in chosen},set()
        app.joins=app.views=0
        app.depth,app.searches=coverage['depth'],coverage['searches']
        app.seq,app.tokens=2,sum(turns[j][2]['totalTokens'] for j in (1,2))
        app.notebook=lead.Notebook()
        for j in (1,2):
            app.notebook.remember(j,'discover',json.loads(turns[j][1])['reason'])
        app.receipts=coverage['requests']
        app.presented=len(json.loads(turns[1][1])['requests'])
        for item in app.receipts:
            if item['request']['kind']=='more':
                app.cursors.pop(item['request']['query'])
            if item.get('next'):
                app.cursors[item['next']]=(item['search_kind'],item['literal'],item['offset']+len(item['matches']))
        app.read_batch(chosen)
        assert [v['units'] for v in provisional]==logged
        assert regions.reading_pairs(*logged)==regions.reading_pairs(*(v['units'] for v in provisional))
        with ledger.db(root) as db:
            records={k:json.loads(v) for k,v in db.execute('select field,data from findings')}
            assert all(app.reviews[k]==c.digest(v) for k,v in records.items())
            assert not db.execute('select 1 from turns').fetchone()
        details={h:app.inv.state[d]['passages'][str(n)] for h,(d,n) in zip(pages,chosen)}
        app.notebook.batches.append([d+':'+str(n) for d,n in chosen])
        follow=app.discovery_context(0)
        assert app.receipts[-1]['matches'] in [x.get('matches') for x in follow['previous']]
        assert follow['notebook']['2']['provisional']==json.loads(turns[2][1])['reason']
        assert not app.problem('discover','author',follow)
        assert app.tokens==trace['totals']['reported_tokens'] and app.seq==4
        assert Counter(k for p in plans for k in p['ids'])==Counter(old['packet']['disputes'].keys())
        assert Counter(v['result'] for v in records.values())==dict(confirmed=42,validation_incomplete=46,unable_to_judge=21)
        assert len(app.units)==18 and sum(len(x['withheld']) for x in details.values())==24
        assert all(u['sha']==trace['pages'][chosen[0][0]+':1']['sha'] for u in app.units.values())
        return dict(contract=c.CONTRACT,source=trace['ledger'],plans=plans,records=records,pages=details,
                    eligible=app.units,requires=app.requires,feedback=[x for x in app.holds if x['phase']=='context'],
                    issues=[x['issues'] for x in provisional],unsent_discovery=follow,dispatches=0)


class Archived(unittest.TestCase):
    def test_original_submission_and_ledger_order(self):
        replay=archived_replay()
        self.assertEqual(len(replay['plans']),2)
        self.assertEqual(replay['unsent_discovery']['pending_verification']['reading'],46)
        self.assertEqual(len(replay['feedback']),6)

