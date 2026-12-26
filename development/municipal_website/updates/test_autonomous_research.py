"""Scripted, synthetic control-flow checks. Never dispatch an external request."""
import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import verify_agent_research as web
from municipal_research import contracts as c, coordinator, evidence, ledger, worker, lead, investigation
from test_passage_isolation import archived
from municipal_research.fixtures import progressive as fx

PRIVATE='PRIVATE_NOTE'
def seed(root,match):
    # A cover, dependent note, status marking, conditions and a continued table.
    root.mkdir(mode=0o700)
    pages={**fx.ARCHIVE,2:[('ההפעלה מותנית','Operation depends on')],
           3:[('בתנאי ההסכם','the terms of the agreement')],
           4:[('עותק לעיון','Copy for review')]}
    notice=fx.DELIVERY if match else [('עבודות גינון','Gardening')]
    docs,rights,readings={},{},{}
    for key,rows,scan in [('bundle',[pages.get(n,[('נספח','Appendix')]) for n in range(1,18)],True),
                          ('notice',[notice],False)]:
        raw=fx.original(rows,scan)
        sha=sha256(raw).hexdigest()
        (root/(sha+'.pdf')).write_bytes(raw)
        uses=dict(inspect=True,model=True,research=True,display=True,saved=True,index=True,include=True,generate=False)
        rights[sha]=dict(city=4100,uses=uses,revision=1)
        docs[key]=dict(sha=sha,kind='source',publisher='4100',rights=uses,grant=c.digest(rights[sha]),
                       metadata=dict(secret='FORBIDDEN_OLD_ANSWER'))
        for n,lines in enumerate(rows,1):
            readings[sha256(evidence.page(raw,n)[1]).hexdigest()]=lines
    (root/'permissions.json').write_text(c.encode(rights))
    ledger.initialize(root)
    ledger.observe(root,dict(city=4100,synthetic=True,horizon='2025-06-30',objects=docs))
    job=ledger.plan(root,fx.OBJECTIVE,investigation=True)
    return job,readings


class Researcher(fx.Script):
    """A deterministic stand-in. Only this fixture knows the fictional content."""
    def __init__(self,root,job,readings,pause=False,block=False):
        super().__init__(readings)
        self.root,self.job,self.pause,self.block=root,job,pause,block
        self.turns=[]
        self.actions=[]

    def __call__(self,p,images,*args):
        assert p['assignment'] not in self.turns
        self.turns.append(p['assignment'])
        if p['role']!='author' or p['task'] in ('reading','editorial'):
            assert PRIVATE not in c.encode(p) and 'notebook' not in p
            assert 'unverified' not in p and 'diagnostics' not in p
        raw,usage=super().__call__(p,images,*args)
        if self.pause and p['task']=='discover' and self.steps==3:
            self.pause=False
            ledger.control(self.root,self.job,'pause')
        return raw,usage

    def reply(self,p,images):
        task=p['task']
        if task=='discover':
            self.steps+=1
            scan=next(x['doc'] for x in p['inventory'] if x['physical']==17)
            def pages(*nums):
                return ' '.join(f'{scan}:{n}' for n in nums)
            def ask(kind,text,reason,nums=None):
                return dict(kind=kind,source_or_query=text,reason=reason,pages=nums or [])
            def plan(note,*requests):
                self.actions.append(dict(note=note,requests=list(requests)))
                return dict(reason=PRIVATE+' '+note,requests=list(requests))
            if self.steps==1:
                return plan('Start with the unindexed file. Do not assume what it covers.',
                    ask('metadata',scan,'Check what the catalogue actually establishes'),
                    ask('view',pages(1),'Inspect cover for a reference'),
                    ask('zoom',pages(1)+' 700 200 100 800','Inspect hard to read reference'))
            assert PRIVATE in c.encode(p['notebook'])
            if self.steps==2:
                assert 'Use document:page' in c.encode(p['previous'])
                assert len(images)==1
                image=next(iter(images.values()))
                ref=self.readings[sha256(image).hexdigest()][0][1].split()[1]
                return plan('The cover suggests '+ref+'. Check the file, then look for another record.',
                    ask('zoom',pages(1)+' 20 100 720 460','Correct the box and revisit the reference'),
                    ask('open',scan,'Verify the project, conditions and status',[1,2,3,4,6,7,8]),
                    ask('search',ref,'Follow the observed identifier in other records'))
            if self.steps==3:
                assert len(images)==1 and 'status' in c.encode(p['unverified'])
                handle,binding=next(iter(p['requested_views'].items()))
                assert sha256(images[handle]).hexdigest()==binding['view']!=binding['image']
                assert 'Operation depends on' not in c.encode(p['checked'])
                hits=[x for r in p['previous'] for x in r.get('matches',[])]
                self.notice=hits[0]['doc'] if hits else None
                requests=[ask('study',pages(6,7,8),'Distinguish installation and permission to use'),
                          ask('open',scan,'Check the reporting period, column headers and continued accounts',[16,17])]
                if hits:
                    requests.append(ask('read',self.notice,'Test whether the hit establishes delivery',[1]))
                return plan('Document status remains uncertain. Check the safety condition. '+
                            ('Investigate the possible delivery.' if hits else 'No matching notice surfaced. Delivery remains open.'),*requests)
            if self.steps==4:
                assert 'Document status' in c.encode(p['notebook'])
                return plan('Check the second account against the project. A similar name alone is insufficient.',
                    ask('join',pages(1,16,17)+(' '+self.notice+':1' if self.notice else ''),
                        'Compare the accounts and check the actual expenditure column'),
                    ask('recall',scan,'Revisit the exact safety condition',[6,7,8]),
                    ask('limitations',scan,'Check the qualification before drawing conclusions'))
            assert 'Class use requires' in c.encode(p['previous']) and 'status' in c.encode(p['previous'])
            return plan('Reject the similar repair as a different account. Written approval remains open. '
                        'The source marking does not establish finality. No further supported step.')
        if task=='reading':
            out=super().reply(p,images)
            out.update(context=[],limitations=[])
            loc={v['physical']:k for k,v in p['pages'].items()}
            if 4 in loc:
                out['units'][2]['status']='uncertain: the agreement terms are missing'
                out['context']=[dict(units=[2],requires=[3])]
                if p['role']=='blind':
                    out['limitations']=[dict(page=loc[4],lines=[1],scope='document',aspect='status',
                        reason='A review copy does not establish whether this was issued as final.')]
                else:
                    del out['units'][3]  # The other reading omitted this marking.
            if 17 in loc:
                out['context']=[dict(units=[4,5],requires=[1,2,3])]
            return out
        if task=='research':
            assert 'Operation depends on' not in c.encode(p)
            assert 'Copy for review' not in c.encode(p) and 'עותק לעיון' not in c.encode(p)
            if p['role']=='author':
                assert PRIVATE in c.encode(p['notebook'])
            if p['joint_review']:
                # The continued table and the two distinct projects are compared
                # using the same neutral English, with or without a delivery notice.
                units=p['passages']
                def line(n,k=0):
                    return [h for h,x in units.items() if x['physical']==n][k]
                amount=super().study(dict(p,joint_review=False),p['role']=='blind')
                if any('delivered' in x['english'] for x in units.values()):
                    amount['links']=super().study(p,p['role']=='blind')['links']
                else:
                    amount['links']=[dict(kind='distinct',subject='861',target='816',
                        statement='The repair concerns the other centre.',dates=[],
                        cites=[line(16,2),line(17),line(17,1)],reason='Distinct printed accounts and sites')]
                out=amount
            else:
                out=super().reply(p,images)
        else:
            out=super().reply(p,images)
        if task in ('research','editorial') and p.get('restrictions'):
            assert all('status' in x for x in p['restrictions'].values())
            out['unaffected']=[k for k in p['restrictions'] if not
                               (self.block and p['role']=='blind' and k.endswith(':17'))]
            out['reason']='Only the reported observations and open question are used. No assertion of finality.'
        return out


def exercise(root,match=True,pause=False,block=False):
    job,readings=seed(root,match)
    script=Researcher(root,job,readings,pause,block)
    with patch.object(worker,'signed_in',side_effect=AssertionError):
        rev=coordinator.run(root,job,simulation=script)
        if pause:
            assert not rev and ledger.status(root,job)['state']=='paused'
            saved=len(script.turns)
            ledger.control(root,job,'resume')
            rev=coordinator.run(root,job,simulation=script)
            assert saved<len(script.turns)
        assert rev,ledger.status(root,job)['reason']
        assert rev==coordinator.run(root,job,simulation=lambda *a: (_ for _ in ()).throw(AssertionError('redispatch')))
    with ledger.db(root) as db:
        layer=ledger.validate_revision(db,rev,c.CONTRACT)
        assert len(script.turns)==db.execute('select count(*) from turns').fetchone()[0]
        turns=[dict(seq=seq,task=json.loads(packet)['packet']['task'],role=json.loads(packet)['packet']['role'])
               for seq,packet in db.execute('select seq,packet from turns order by seq')]
    assert not layer['publication_eligible'] and layer['verification']=='partial'
    assert not any(x['physical'] in (2,3) for x in layer['units'].values())
    assert PRIVATE not in c.encode(layer['objects'])
    built=web.build(root,rev)
    assert PRIVATE not in c.encode(built)
    assert all(PRIVATE not in p.read_text() for p in (root/built['edition']).glob('*.json'))
    assert PRIVATE.encode() not in Path(built['knowledge']).read_bytes()
    return dict(job=job,revision=rev,scripted=True,requests=script.actions,turns=turns,
                paused_after=saved if pause else None,redispatched=0,website=built['questions'],
                retrieval=built['packets'],encoder_inputs=built['encoder_inputs'],edges=built['edges'],
                edition=built['edition'],knowledge=built['knowledge'],ledger=str(root/'research.sqlite3'),
                publication_eligible=False,holds=layer['holds'],coverage=layer['coverage'])


def historical():
    """Capture just the next proposed inputs. No dispatch after the sixth saved return."""
    audit={}
    ask=investigation.Investigation.ask
    def capture(app,task,role,context,images=None):
        if task=='research':
            # Only after the last original response, exercise the new read-only
            # planning tools. No old decision is applied to these new packets.
            book=lead.Notebook()
            current=book.context(app)
            doc=next(d for d,n in app.read_order if n==19)
            report={}
            book.request(app,'limitations',doc,report)
            audit.update(unverified=current['unverified'],lookup=report,
                         restrictions=context['restrictions'],doc=doc)
        return ask(app,task,role,context,images)
    with patch.object(investigation.Investigation,'ask',capture):
        original=archived()
    audit.update(historical_returns=original['recorded_turns'],reused_unchanged_disputes=original['reused_verdicts'],
                 pending=original['no_saved_verdict'],pages=original['pages'],
                 legacy_english=original['eligible_english'],new_judgments=0,semantic_dispatches=0)
    return audit


class Autonomous(unittest.TestCase):
    def test_historical_qualification(self):
        x=historical()
        self.assertIn('טיוטה',x['lookup']['unverified'])
        self.assertIn(x['doc']+':19',x['restrictions'])
        self.assertNotIn('Draft',c.encode(x['legacy_english']))
        self.assertNotIn('טיוטה',c.encode(x['restrictions']))
        self.assertEqual(x['reused_unchanged_disputes'],45)

    def test_changed_note_cannot_resume(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/'tamper'
            job,readings=seed(root,True)
            script=Researcher(root,job,readings,pause=True)
            self.assertIsNone(coordinator.run(root,job,simulation=script))
            with ledger.db(root,True) as db:
                db.execute("update turns set result='{}' where seq=1")
            ledger.control(root,job,'resume')
            with self.assertRaisesRegex(ValueError,'Changed worker response'):
                coordinator.run(root,job,simulation=lambda *a:self.fail('Repeat after alteration'))

    def test_research_paths(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            a=exercise(root/'with',pause=True)
            b=exercise(root/'without',False)
            self.assertTrue(a['website'] and a['encoder_inputs'] and b['website'])
            self.assertEqual(len(a['website']),2)
            repair,=[x for x in a['retrieval']['816']['hits'] if x['item']['kind']=='fact']
            self.assertEqual({v['physical'] for v in repair['originals']},{16,17})
            self.assertTrue(any('48,000' in v['answer'] for v in a['website'].values()))
            self.assertEqual({e['relation'] for e in a['edges']},{'connection','distinct'})
            self.assertEqual({e['relation'] for e in b['edges']},{'distinct'})
            gap,=[x['item'] for x in a['retrieval']['861']['hits'] if x['item']['kind']=='gap']
            self.assertEqual(gap['coverage_through'],'2025-06-30')
            self.assertIn('written approval',gap['value'])
            self.assertIn('31000',c.encode(a['retrieval']))
            self.assertNotIn('delivered',c.encode(b['retrieval']))
            self.assertTrue(web.rollback_checks(root/'with',dict(a,packets=a['retrieval']))['revoked_rollback_denied'])
            with ledger.db(root/'with') as db:
                changed=deepcopy(ledger.seal(db,a['revision']))
            cover=next(s for s in changed['coverage'].values() if s['total']==17)
            cover['passages']['4']['limitations'][0]['reason']='Changed qualification'
            with self.assertRaisesRegex(ValueError,'Unreviewed source qualification'):
                ledger.validate_evidence(changed)

    def test_missing_independent_clearance(self):
        with TemporaryDirectory() as tmp:
            a=exercise(Path(tmp).resolve()/'limited',block=True)
            self.assertFalse(a['edges'])
            self.assertNotIn('31000',c.encode(a['retrieval']))
            self.assertIn('Unresolved source qualification',c.encode(a['holds']))
            self.assertTrue(a['website'])
