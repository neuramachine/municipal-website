"""Integration checks with scripted replies only. No provider access and no municipal inventory."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import verify_progressive as demo
from municipal_research import ledger,coordinator,qualification,investigation as inv,evidence,contracts as c
from municipal_research.fixtures import progressive as fx
from verify_agent_research import ed

class Progressive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.path=Path(cls.tmp.name).resolve()
        cls.base=cls.path/'base'
        cls.exercise=demo.run(cls.base)
        cls.a,cls.b=cls.exercise['A'],cls.exercise['B']
        cls.seed,cls.extra,cls.images=fx.seed(cls.path/'seed')

    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve()/'case'
        shutil.copytree(self.base,self.root)
        with ledger.db(self.root) as db:
            self.snap=ledger.current(db)

    def begin(self,snap):
        ledger.observe(self.root,snap)
        return ledger.plan(self.root,fx.OBJECTIVE,'B',self.b['revision'],investigation=True)

    def no_work(self,job):
        result=coordinator.run(self.root,job,simulation=lambda *args:self.fail('Unneeded worker'))
        self.assertIsNone(result)
        self.assertEqual(ledger.status(self.root,job)['state'],'no semantic work')

    def test_history_replay_and_synchronized_delta(self):
        a,b=self.a,self.b
        self.assertEqual(b['proposal']['parent'],a['revision'])
        self.assertTrue(b['verified_prior_until_switch'])
        self.assertEqual(len(b['settings']['reused_objects']),13)
        self.assertEqual(len(b['settings']['written_objects']),3)
        self.assertEqual(len(b['settings']['removed_objects']),1)
        self.assertEqual(len(self.exercise['summary']['unchanged_objects']),14)
        self.assertEqual(b['replay']['new_assignments'],0)
        self.assertEqual([x['images'] for x in b['calls'] if x['task']=='reading'],[1,1])
        self.assertFalse(b['settings']['generation'])
        gap,=ed.lookup(self.root,'active','861',kind='gap')['hits']
        self.assertIn('classes',gap['item']['value'])
        self.assertTrue(ed.lookup(self.root,a['edition'],'861',kind='gap')['hits'])
        self.no_work(self.begin(self.snap))
        with patch.object(ed.knowledge,'prepare',side_effect=AssertionError('Rebuilt an unchanged edition')):
            self.assertEqual(ed.build(self.root,b['revision']),b['edition'])

    def test_groups_follow_and_independence(self):
        data=self.a['proposal']
        self.assertEqual([x['images'] for x in self.a['calls'] if x['task']=='screen'],[8,8,8,8,1])
        cover=next(x for x in data['coverage'].values() if x['total']==33)
        self.assertEqual(cover['screened'],list(range(1,34)))
        self.assertEqual(cover['translated'],sorted(fx.ARCHIVE))
        self.assertEqual((cover['searchable'],cover['uninspected']),([],[]))
        self.assertEqual(len(cover['screened_only']),23)
        self.assertEqual(cover['unverified'],cover['screened_only'])
        self.assertEqual(sum(x['joint'] for x in data['groups']),1)
        lead,=[x for x in data['requests'] if x.get('question')]
        self.assertEqual(lead['outcome'],'supporting')
        self.assertTrue(any(data['requests'][i].get('matches') for i in lead['results']))
        self.assertEqual(len(self.a['calls']),31)
        with ledger.db(self.root) as db:
            packets=[json.loads(x[0])['packet'] for x in db.execute('select packet from turns')]
            self.assertNotIn('FORBIDDEN_OLD_ANSWER',c.encode(packets))
            for p in packets:
                if p['role']=='blind':
                    self.assertFalse({'candidates','previous','affected','strategy','findings'} & p.keys())
                    self.assertNotIn('AUTHOR_ONLY',c.encode(p))
            self.assertTrue(all(p['pages'] for p in packets if p.get('joint_review')))
            self.assertTrue(any('gap' in x[0] and 'adjudication' in x[0] for x in db.execute(
                "select data from findings where field like 'research/%'")))

    def test_typed_edges_and_exact_period(self):
        edges=self.b['edges']
        x,=[v for v in edges if v['relation']=='distinct']
        linked,=[v for v in edges if v['relation']=='connection']
        event=self.b['proposal']['objects'][linked['dst']]
        self.assertEqual(event['stage'],'delivery')
        self.assertEqual(event['revision'],self.b['proposal']['objects'][linked['id']]['claims'][linked['dst']])
        self.assertNotEqual(x['src'],x['dst'])
        self.assertEqual(x['dst'],c.digest([4100,'subject','816']))
        self.assertFalse(ed.lookup(self.root,'active','861',kind='money',period='2025-06-30')['hits'])
        m,=ed.lookup(self.root,'active','861',kind='money',stage='expenditure',period='2025-05-31')['hits']
        self.assertEqual({u['physical'] for u in m['originals']},{16,17})
        self.assertEqual(m['item']['money'][0]['amount'],'31000')
        self.assertNotIn('english',c.encode(m))

    def test_metadata_reclassification_and_new_reading(self):
        src=self.snap['objects']['delivery']
        src['metadata']={'catalogue':'Updated'}
        self.no_work(self.begin(self.snap))
        src['role']='delivery note'
        job=self.begin(self.snap)
        self.assertEqual(ledger.status(self.root,job)['scope']['changes'][0]['cause'],'reclassification')
        def revisit(p,images,*rest):
            self.assertFalse(images,'Repeated reading')
            if p['task']=='discover':
                value=dict(requests=[] if p['checked'] else
                    [fx.req('read',next(x['doc'] for x in p['inventory'] if x['publication']=='2025-06-15'),[1])])
            else:
                self.assertEqual(p['task'],'research')
                value=dict(links=[],findings=[],tables=[])
            return c.encode(dict(value,reason='Existing facts unchanged')),dict(totalTokens=5)
        revised=coordinator.run(self.root,job,simulation=revisit)
        with ledger.db(self.root) as db:
            next_data=ledger.seal(db,revised)
            self.assertEqual(next_data['objects'],self.b['proposal']['objects'])
            self.assertEqual(next_data['disposition'],'no supported change')
        self.assertTrue(ed.lookup(self.root,'active','861')['hits'])
        src['evidence']='new verified transcription'
        self.assertEqual(ledger.status(self.root,self.begin(self.snap))['scope']['changes'][0]['cause'],'changed evidence')
        with self.assertRaises(ValueError):
            ed.lookup(self.root,'active','861')

    def test_restriction_withdrawal_and_rollback(self):
        source=self.snap['objects']['approval']
        source['rights']['index']=False
        self.begin(self.snap)
        with self.assertRaises(ValueError):
            ed.lookup(self.root,'active','861')
        source['withdrawn']=True
        job=self.begin(self.snap)
        self.assertEqual(ledger.status(self.root,job)['scope']['changes'][0]['cause'],'withdrawn')
        with self.assertRaises(ValueError):
            ed.rollback(self.root,self.b['edition'])
        ed.rollback(self.root,self.a['edition'])
        self.assertTrue(ed.lookup(self.root,'active','861',kind='gap')['hits'])
        def stop(p,*args):
            self.assertEqual(p['task'],'discover')
            self.assertNotIn('24.05.2025',c.encode(p))
            return c.encode(dict(requests=[],reason='Withdrawn record')),dict(totalTokens=12)
        rev=coordinator.run(self.root,job,simulation=stop)
        with ledger.db(self.root) as db:
            data=ledger.seal(db,rev)
            self.assertFalse(any(u['sha']==source['sha'] for u in data['units'].values()))
            self.assertFalse(any(x['subject']=='861' and x['kind']=='answer' for x in data['objects'].values()))

    def test_no_damaged_parent_or_missing_review(self):
        with ledger.db(self.root,True) as db:
            db.execute('delete from findings where job=?',(self.a['job'],))
        with self.assertRaisesRegex(ValueError,'review'):
            self.begin(self.snap)
        with self.assertRaises(ValueError):
            ed.lookup(self.root,'active','861')
        with self.assertRaises(ValueError):
            coordinator.run(self.root,self.b['job'])

    def test_cycles_and_broken_dependencies(self):
        graph=deepcopy(self.b['proposal']['objects'])
        key=next(k for k,x in graph.items() if x['kind']=='answer')
        item=graph[key]
        item['claims']={'missing':'old'}
        item['revision']=c.digest({k:v for k,v in item.items() if k!='revision'})
        with self.assertRaisesRegex(ValueError,'Broken'):
            ledger.validate_dependencies(graph)
        graph[key]=dict(item,claims={key:item['revision']})
        with self.assertRaises(ValueError):
            ledger.validate_dependencies(graph)

    def test_date_error_and_wrong_account(self):
        with self.assertRaises(ValueError):
            inv.time_roles(dict(statement='Installed 19.05.2025',dates=[dict(date='21.05.2025',role='report',cite='u')]),
                           ['u'],{'u':dict(original='19.05.2025')},'')
        with self.assertRaises(ValueError):
            inv.time_roles(dict(statement='Installed 19.05.2025, reported 22.05.2025'),[],{},'')
        case=object.__new__(inv.Investigation)
        case.bank={'u':dict(original='816 48'),'v':dict(original='861 31')}
        case.money=[dict(money=dict(row='x',account='816',amount='48000'))]
        case.aliases={'x':'u'}
        case.scope=dict(horizon='2025-06-30')
        case.holds=[]
        row=dict(kind='fact',subject='861',statement='Spent 48000',reason='Wrong row',cites=['u','v'])
        self.assertFalse(case.candidates(dict(findings=[row],links=[]),'research','author'))
        self.assertTrue(case.holds)
        with self.assertRaises(ValueError):
            inv.admissible(dict(kind='connection',cites=['u','v']),
                {'b':dict(kind='distinct',cites=['v','u'])},dict(decision='confirm',corroboration=['b']))

    def test_new_verified_decision_is_a_reference(self):
        self.snap['objects']['registered']=dict(kind='decision',revision='v1',reviewed=True,uses=['delivery'],
            pages=[1],rights=dict(model=True,research=True))
        job=self.begin(self.snap)
        scope=ledger.status(self.root,job)['scope']
        self.assertEqual(scope['decisions'],{'registered':'v1'})
        self.assertEqual(scope['changes'][0]['cause'],'new verified decision')
        def stop(p,*args):
            self.assertEqual(len(p['reviewed_decisions']),1)
            self.assertNotIn('registered',c.encode(p))
            return c.encode(dict(requests=[],reason='No inferred formal decision')),dict(totalTokens=10)
        rev=coordinator.run(self.root,job,simulation=stop)
        with ledger.db(self.root) as db:
            self.assertFalse(any(x['kind']=='decision' for x in ledger.seal(db,rev)['objects'].values()))

    def test_follow_limits_and_coverage(self):
        for i,kind in enumerate(['insufficient coverage','no relevant evidence in inspected scope','resource limit']):
            with self.subTest(kind=kind):
                snap=deepcopy(self.snap)
                if i==1:
                    snap['objects']={'delivery':snap['objects']['delivery']}
                ledger.observe(self.root,snap)
                job=ledger.plan(self.root,'Trace missing evidence '+str(i),investigation=True,limits=dict(searches=1))
                class Lookup(fx.Script):
                    def reply(self,p,images):
                        if p['task']=='discover':
                            if i==1 and not p['previous']:
                                return dict(requests=[fx.req('read',p['inventory'][0]['doc'],[1])])
                            return dict(requests=[] if any(x.get('question') for x in p['previous'])
                                        else [fx.req('follow','Any other notice?')])
                        if p['task']=='pursue':
                            return dict(requests=[fx.req('search','missing printed string')]+
                                        ([fx.req('search','excess')] if i==2 else []))
                        if p['task']=='editorial':
                            return dict(answers=[])
                        return super().reply(p,images)
                coordinator.run(self.root,job,simulation=Lookup(self.images))
                with ledger.db(self.root) as db:
                    entry=db.execute("select detail from history where job=? and stage='follow-up outcome'",(job,)).fetchone()
                    self.assertEqual(json.loads(entry[0])['outcome'],kind)

    def test_interrupted_invalid_and_budget(self):
        for mode in ('ambiguous','invalid','limited'):
            job=ledger.plan(self.root,'Check '+mode,investigation=True,limits={'turns':3} if mode=='limited' else {})
            calls=[]
            def run(*args):
                calls.append(1)
                if mode=='ambiguous':
                    raise OSError('unknown completion')
                return '{}',dict(totalTokens=1)
            if mode=='limited':
                self.assertIsNone(coordinator.run(self.root,job,simulation=run))
                self.assertFalse(calls)
            else:
                with self.assertRaises((ValueError,OSError)):
                    coordinator.run(self.root,job,simulation=run)
                self.assertIsNone(coordinator.run(self.root,job,simulation=run))
                self.assertEqual(len(calls),1)
            self.assertEqual(ledger.status(self.root,job)['state'],
                {'ambiguous':'submission_unknown','invalid':'failed','limited':'partial'}[mode])

    def test_qualification_plan_enrollment(self):
        # Synthetic materials only. No creation of credentials or grant, no model dispatch.
        job=qualification.plan(self.root)
        state=ledger.status(self.root,job)
        self.assertEqual(state['scope']['workflow'],'investigation')
        self.assertEqual(state['turns'],0)
        with self.assertRaises(ValueError):
            with ledger.db(self.root) as db:
                qualification.guard(db,self.root,job,state['scope'],dict(profile={},pair='wrong'))


    def test_paired_inventory_and_historical_arrival(self):
        # Exercise the actual qualification catalogue path with the new synthetic
        # records. The genuine-only permit and grant guard remain closed.
        folder=self.root.parent/'enrolled'
        shutil.copytree(self.path/'seed',folder)
        ledger.initialize(folder)
        def register(snap,previous=None):
            rows=[dict(city=4100,original=True,family=x['sha'],publisher=x['publisher'],
                publisher_date=x['publisher_date'],sha=x['sha'],paid=False) for x in snap['objects'].values()]
            inv=qualification.inventory(folder,rows,snap['horizon'],previous=previous,synthetic=True)
            ledger.observe(folder,inv)
            return inv
        a=register(self.seed)
        first=qualification.plan(folder)
        rev=coordinator.run(folder,first,simulation=fx.Script(self.images))
        self.assertTrue(rev)
        snap=fx.arrive(folder,self.seed,self.extra)
        b=register(snap,a)
        second=qualification.plan(folder,rev)
        x,y=[ledger.status(folder,k)['scope'] for k in (first,second)]
        self.assertEqual(qualification.pair(x,{}),qualification.pair(y,{}))
        self.assertNotEqual(a['catalogue'],b['catalogue'])
        self.assertNotIn(self.extra[0]['sha'],c.encode(a))
        self.assertEqual(y['changes'][0]['cause'],'new historical original')
        updated=coordinator.run(folder,second,simulation=fx.Script(self.images,True))
        with ledger.db(folder) as db:
            self.assertEqual(ledger.validate_revision(db,updated,c.CONTRACT)['parent'],rev)
            self.assertEqual(ledger.seal(db,rev)['disposition'],'change')
            self.assertEqual(ledger.seal(db,rev)['verification'],'verified')
            self.assertFalse(db.execute("select 1 from history where stage='authorized'").fetchone())
            with self.assertRaises(ValueError):
                qualification.guard(db,folder,second,y,dict(profile={},pair=qualification.pair(y,{})))

    def test_rejected_and_confirmed_changes_require_matching_anchors(self):
        row=dict(kind='conflict',cites=['u1','u2'])
        vote=dict(decision='confirm',corroboration=['b'])
        self.assertTrue(inv.admissible(row,{'b':dict(row,cites=['u2','u1'])},vote))
        with self.assertRaises(ValueError):
            inv.admissible(row,{'b':dict(row,kind='connection')},vote)
        item=object.__new__(inv.Investigation)
        item.parent={'revision':'old'}
        item.bank={'u1':dict(id='old1'),'u2':dict(id='old2'),'u3':dict(id='new')}
        item.initial={'g':dict(kind='gap',subject='account',support=['old1','old2'])}
        item.graph=dict(item.initial,later=dict(kind='gap',subject='account',support=['new']))
        self.assertEqual(item.prior_gaps(dict(subject='account',cites=['u1','u2','u3'])),['g'])
        self.assertFalse(item.prior_gaps(dict(subject='account',cites=['u1','u3'])))
        self.assertFalse(item.prior_gaps(dict(subject='other',cites=['u1','u2','u3'])))

class Discovery(unittest.TestCase):
    """Contract checks without a worker, a permit or municipal records."""
    def setUp(self):
        bank=self.bank=object.__new__(evidence.Inventory)
        bank.docs={str(i):{} for i in range(52)}
        bank.listings={}
        bank.text={d:{1:'alpha beta gamma'} for d in bank.docs}
        bank.state={d:dict(total=1,searchable=[1],allowed=[1]) for d in bank.docs}
        app=self.app=object.__new__(inv.Investigation)
        app.inv,app.job,app.limits=bank,'case',dict(c.LIMITS)
        app.searches=app.presented=app.depth=app.seq=app.joins=0
        app.scope=dict(mode='A')
        app.pages,app.graph,app.units,app.cursors={},{},{},{}
        app.receipts,app.groups=[],[]

    def test_interleaved_single_use_cursors_and_limits(self):
        a=self.app
        first=a.search('search','alpha')
        second=a.search('search','beta')
        middle=a.search('more',first['next'])
        last=a.search('more',middle['next'])
        self.assertEqual([x['doc'] for p in (first,middle,last) for x in p['matches']],list(self.bank.docs))
        self.assertNotIn('next',last)
        self.assertEqual(a.search('more',second['next'])['literal'],'beta')
        self.assertEqual(a.searches,5)
        for key in (first['next'],'foreign'):
            with self.assertRaises(ValueError):
                a.search('more',key)
        a.limits['searches']=a.searches
        with self.assertRaises(coordinator.Stop):
            a.search('more',next(iter(a.cursors)))

    def test_full_pages_survive_context_pressure(self):
        a=self.app
        self.bank.listings={d:dict(title='y'*110,label='x'*70) for d in self.bank.docs}
        a.receipts=[dict(reason='z'*22000)]
        a.presented=1
        fresh=[a.search('search',q) for q in ('alpha','beta','gamma')]
        a.receipts.extend(fresh)
        context=a.discovery_context(0)
        self.assertLess(len(c.encode(context)),a.limits['characters']-3000)
        self.assertEqual([r['matches'] for r in context['previous']],[r['matches'] for r in fresh])
        self.assertEqual(set(context['continuations']),{r['next'] for r in fresh})

    def test_listing_only_and_unavailable_dates(self):
        b=self.bank
        b.text['0']={1:''}
        b.listings['0']=dict(title='Engineering annex',dates=[dict(column='Deadline',date='2024-04-20')])
        hit,=b.search('search','annex')['matches']
        self.assertEqual(hit['pages'],[])
        self.assertNotIn('snippet',hit)
        self.assertEqual(b.search('earlier','2025-01-01')['dated_documents'],0)
        self.assertFalse(b.search('later','2020-01-01')['matches'])
        self.assertEqual(b.search('listed_before','2025-01-01')['matches'][0]['doc'],'0')
        self.assertEqual(b.search('listed_after','2024-01-01')['dated_documents'],1)
        b.text['1']={1:'אבג'}
        reverse,=b.search('search','גבא')['matches']
        self.assertTrue(reverse['reversed_match'])
        self.assertEqual(reverse['snippet'],'אבג')

    def test_publisher_link_must_resolve_to_this_original(self):
        from municipal_research.preflight.publisher import Listing
        html=b"""<base href="https://example.invalid/"><title>Index</title><table>
          <tr><th>Record</th><th>Posted</th><th>File</th></tr>
          <tr><td>Annex</td><td>02/03/2025</td><td><a href="a.pdf">Scan</a></td></tr>
          <tr><td>Other</td><td>01/02/2020</td><td><a href="b.pdf">Other file</a></td></tr>
          </table><p>Unrelated narrative</p>"""
        page=Listing(html,'https://example.invalid/archive/')
        target='https://example.invalid/a.pdf'
        (_,row),=page.hints(target,'%d/%m/%Y')
        self.assertEqual(row,dict(title='Index',row_label='Annex',label='Scan',
                                  dates=[dict(column='Posted',date='2025-03-02')]))
        self.assertFalse(list(page.hints(target+'?different', '%d/%m/%Y')))
