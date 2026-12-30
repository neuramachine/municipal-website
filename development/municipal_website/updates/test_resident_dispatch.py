"""Scripted signed-worker contract tests. Never signs or contacts a provider."""
from copy import deepcopy
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from inputs import CODE,encode,digest
from municipal_research import contracts
from municipal_research.stories import continuing,runtime,series,sources
import resident_dispatch as dispatch
from test_story_preview import example


def proposed():
    return dict(project='new',topic='תחבורה',target='new',question='האם פורסמה זכייה?',
                answer='המפרט אינו מודיע על זכייה.',limit='אין כאן מידע על זוכה.',
                action='בדקו אם פורסמה החלטה.',when='במפרט, ללא תאריך',change='פורסם מפרט',
                reason='המפרט עוסק בתנאים בלבד',notice='baseline',views=['story','fact_check'],
                places=[],interests=[],aliases=['מכרז'],support=['E1'],role='',event_date='',
                deadline='',claim='הוכרזה זכייה',effect='אין כאן אישור על זכייה')


class Fixture:
    def __init__(self,root):
        _,_,_,snap,h=example(root)
        self.root=root
        self.h=h
        self.handle='d'+h[:7]
        self.active=set()
        grant=dict(city=CODE,uses=dict(inspect=True,research=True,model=True,publication=False))
        sources.save(root/'permissions.json',{h:grant})
        item=dict(snap['objects'][h],grant=digest(grant),rights=grant['uses'])
        self.inv=SimpleNamespace(handles={h:'file'},docs={'file':item},state={'file':dict(
            total=1,allowed=[1],searchable=[1])},text={'file':{1:'No award.'}},listings={})
        self.brief=dict(case=digest('case'),code=CODE,as_of='01.01.2026',questions={},
            projects={'T1':dict(id='s',name='מועצה')},interests={},places={},
            changes={h:dict(kind='first_seen',required=[],related=[])},reuse={})
        self.desk=dict(deliveries=[[h]],documents={h:{}},references=[],knowledge=1,parent='p',
                       resident_updates=self.brief,subjects=self.brief['projects'])
        self.limits=series.capacity(self.desk,dict(runtime.LIMITS,images=16))
        self.job='test'
        self.scope=dict(desk=digest(self.desk),edition='p',deliveries=[[h]],reviewer=series.reviewer_version(),
                        evidence_view='lossless')
        self.history={}
        self.tokens=self.seq=0
        self.turns=[]
        self.bad=False
        self.unchanged=False

    def keep(self,k,v):
        self.history[k]=deepcopy(v)
        return digest(v)

    def ask(self,role,prompt,body,schema,images=None):
        self.seq+=1
        self.turns.append((role,deepcopy(body),list(images or {})))
        if role=='choose original pages':
            response=dict(open=[dict(doc=self.handle,pages=[1])],searches=[],reason='one')
            if 'history' in schema['properties']:
                response['history']=getattr(self,'history_requested',[])
        elif role=='original':
            response=dict(passages=[dict(pages=['I1'],english='No award.',original='No award.',
                              limits='Example')],unresolved=[],reason='source')
        elif role in ('compose resident changes','independent resident investigation'):
            row=proposed()
            row['project']=getattr(self,'placement',row['project'])
            if role.startswith('independent'):
                row['reason']='אין הכרזה'
            response=dict(items=[] if self.unchanged else [row],documents=[dict(doc=self.handle,
                status='unchanged' if self.unchanged else 'update',reason='specification',support=['E1'])],
                reason='read')
        elif role=='resolve resident disagreements':
            verdict=dict(compared=['Ai1','Bi1'],take='Bi1',reason='evidence',
                         pages=[] if self.bad else ['P1'])
            if hasattr(self,'revised'):
                del verdict['take']
                verdict['revised']=dict(items=self.revised,documents=[])
            response=dict(judgments=[verdict],reason='checked')
        elif role=='independent final copy check':
            response=dict(reason='checked',checks=[dict(key=key,result='supported',reason='source checked',pages=['P1'])
                                  for key in body['proposed']])
            if hasattr(self,'proof'):
                response['checks']=self.proof
        else:
            raise AssertionError(role)
        return contracts.parse(encode(response),schema,legacy=False)

    def run(self):
        self.scope['desk']=digest(self.desk)
        sources.save(self.root/'desk.json',self.desk)
        return series.execute(self)


class ResidentResearch(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.fixture=Fixture(Path(tmp.name).resolve())

    def test_discovery_separate_review_and_checked_citations(self):
        f=self.fixture
        receipt=f.run()
        self.assertEqual(receipt['authored'],1)
        self.assertFalse(receipt['unassigned'])
        self.assertEqual(receipt['assignments'],7)
        self.assertEqual(f.turns[3][1],f.turns[4][1])
        self.assertNotIn('alternatives',f.turns[4][1])
        self.assertNotIn('המפרט אינו מודיע',str(f.turns[4]))
        self.assertEqual(f.turns[3][2],[])
        self.assertEqual(f.turns[4][2],['P1'])
        self.assertNotIn('original',f.turns[3][1]['passages']['E1'])
        item=receipt['deliveries'][0]['topics'][0]
        self.assertEqual(item['result'],'corrected')
        self.assertEqual(next(iter(item['evidence'].values()))['pages'][0]['sha'],f.h)
        self.assertFalse(receipt['publication'] or receipt['decision_admission'])

    def test_editor_can_synthesize_new_copy_but_never_approve_it(self):
        f=self.fixture
        draft=dict(proposed(),answer='במפרט הזה אין הכרזה על זוכה.')
        f.revised=[draft]
        result=f.run()
        item,=result['deliveries'][0]['topics']
        self.assertEqual(item['row'],draft)
        self.assertEqual(item['proof']['copy'],digest(draft))
        self.assertEqual(item['proof']['receipt'],digest(f.history['delivery1.proof']))
        self.assertEqual(item['result'],'corrected')
        self.assertIn('revision',item['judgment'])
        role,check,pages=f.turns[-1]
        self.assertEqual(role,'independent final copy check')
        self.assertEqual(check['proposed'],{'C1':draft})
        self.assertEqual(pages,['P1'])
        self.assertFalse({'alternatives','judgments','settled'} & set(check))
        self.assertNotIn('המפרט אינו מודיע על זכייה',str(check))

    def test_unsupported_rewrite_isolated_from_sibling(self):
        f=self.fixture
        f.revised=[dict(proposed(),answer='הצעה אושרה'),proposed()]
        f.proof=[dict(key='C1',result='unsupported',reason='unsupported outcome',pages=['P1']),
                 dict(key='C2',result='supported',reason='no award',pages=['P1'])]
        delivery=f.run()['deliveries'][0]
        item,=delivery['topics']
        self.assertNotIn('הצעה אושרה',str(item))
        self.assertEqual(delivery['holds'][0]['reason'],'unsupported outcome')

    def test_missing_duplicate_unchecked_or_uncertain_proof_never_counts(self):
        check=dict(key='C1',result='supported',reason='clear',pages=['P1'])
        for results in ([],[check,check],[dict(check,pages=[])],[dict(check,result='unable_to_judge')]):
            with self.subTest(proof=results),TemporaryDirectory() as name:
                f=Fixture(Path(name).resolve())
                f.proof=results
                result=f.run()
                self.assertEqual(result['authored'],0)
                self.assertEqual(result['unassigned'],[f.h])

    def test_single_document_can_reach_all_reviews_without_changing_general_limits(self):
        f=self.fixture
        self.assertGreaterEqual(f.limits['turns'],9)
        self.assertEqual(f.limits['image_views'],96)
        other=dict(f.desk)
        del other['resident_updates']
        default=series.capacity(other,dict(runtime.LIMITS,images=16))
        self.assertEqual((default['image_views'],default['turns'],default['tokens']),(80,7,159000))

    def test_abstention_with_source_review(self):
        self.fixture.unchanged=True
        result=self.fixture.run()
        self.assertEqual(result['assignments'],5)
        self.assertFalse(result['unassigned'])
        self.assertFalse(result['authored'])

    def test_investigator_requests_prior_context_and_review_checks_the_actual_placement(self):
        f=self.fixture
        site=dict(issues=[dict(id='old',title='Service'),dict(id='second',title='Extension')],
            events=dict(a=dict(issue='old',heading='An invitation',body='Do not transmit',
                               source_title='Initial notice',display_date='2021',date_role='Posting'),
                        b=dict(issue='second',heading='Award recorded',source_title='Minutes')))
        report=dict(case=f.brief['case'],selected=[f.h],documents={f.h:dict(
            required=[],leads=[],kind='first_seen')})
        fields=dispatch.assignment(report,dict(projects=[],interests=[]),site,{},'today')
        self.assertNotIn('Do not transmit',str(fields))
        f.brief.update(fields)
        f.desk['subjects']=fields['projects']
        f.history_requested=['T1']
        f.placement='T2'
        receipt=f.run()
        self.assertEqual(receipt['assignments'],7)
        authors=[body for role,body,_ in f.turns if role in (
            'compose resident changes','independent resident investigation')]
        self.assertEqual(len(authors),2)
        self.assertEqual(authors[0],authors[1])
        self.assertEqual(authors[0]['reader_history']['T1']['entries'],
                         ['2021 · Posting · An invitation · Initial notice'])
        self.assertNotIn('Award recorded',str(authors))
        self.assertNotIn('An invitation',str(authors[0]['passages']))
        self.assertEqual(f.turns[-2][1]['reader_history']['T2']['entries'],['Award recorded · Minutes'])
        self.assertEqual(f.turns[-1][1]['reader_history']['T2']['entries'],['Award recorded · Minutes'])
        self.assertEqual(len(receipt['deliveries'][0]['topics'][0]['evidence']),1)

    def test_adjudication_missing_page_cannot_support_update(self):
        f=self.fixture
        f.bad=True
        receipt=f.run()
        self.assertEqual(receipt['authored'],0)
        self.assertEqual(receipt['unassigned'],[f.h])

    def test_no_context_overflow_or_substitution_for_the_primary_source(self):
        brief=dict(projects={'T1':dict(history=['Older report']*800)})
        body=dict(passages={'E1':dict(english='Original wording',limits='undated')})
        source=deepcopy(body)
        continuing.include_history(body,brief,['T1','T1'],2100)
        offered=body['reader_history']['T1']
        self.assertEqual(offered['total'],800)
        self.assertTrue(0<len(offered['entries'])<800)
        self.assertLess(len(encode(body)),2100)
        continuing.include_history(body,brief,['T1'],100)
        self.assertEqual(body,source)

    def test_no_reuse_after_grant_change(self):
        f=self.fixture
        f.brief['reuse']={'saved':dict(english='wrong',pages=[
            dict(sha=f.h,physical=1,image='new',grant='other')])}
        receipt=f.run()
        self.assertEqual(receipt['deliveries'][0]['reused'],0)
        self.assertNotIn('wrong',str(f.turns))

    def test_reclassified_unchanged_source_reuses_checked_passage_only(self):
        f=self.fixture
        f.unchanged=True
        receipt=f.run()
        case=digest('earlier')
        root=dispatch.folder(f.root,case)/'case'
        root.mkdir(parents=True,mode=0o700)
        key='delivery1.passages'
        saved=f.history[key]
        receipt['fields']={key:digest(saved)}
        base=dict(research=[dict(case=case,documents=[f.h],review=digest(receipt))])
        path=root/'research.sqlite3'
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('create table findings(job,field,revision,data)')
            db.execute('insert into findings values(?,?,?,?)',(f.job,key,digest(saved),encode(saved)))
        path.chmod(0o600)
        with patch.object(dispatch,'reviewed',return_value=(f.desk,receipt)):
            self.assertEqual(dispatch.reusable(f.root,base,set()),{})
            cache=dispatch.reusable(f.root,base,{f.h})
            self.assertEqual(cache,saved['checked'])
            with closing(sqlite3.connect(path)) as db,db:
                forged=dict(saved,checked={})
                db.execute('update findings set revision=?,data=?',(digest(forged),encode(forged)))
            self.assertEqual(dispatch.reusable(f.root,base,{f.h}),{})
        f.brief['reuse']=cache
        f.brief['changes'][f.h]['kind']='reclassified'
        f.turns=[]
        f.seq=0
        second=continuing.execute(f,f.desk)
        self.assertEqual(second['deliveries'][0]['reused'],1)
        self.assertEqual([x[0]for x in f.turns],['choose original pages','compose resident changes',
                                               'independent resident investigation'])

    def test_duplicate_dispute_is_local_and_unresolved(self):
        decision=dict(compared=['A'],take='A',reason='old',pages=['P1'])
        picked,remainder=continuing.decide(dict(judgments=[decision,decision,
            dict(decision,compared=['B'],take='B')]),dict(A=proposed(),B=proposed(),C=proposed()),
            {'E1':dict(pages=['P1'])})
        self.assertEqual(len(picked),1)
        self.assertEqual(remainder[-1]['missing'],['C'])

    def test_research_input_excludes_followers_and_stale_navigation(self):
        report=dict(case='key',selected=['h'],documents={'h':dict(
            required=['withdrawn'],leads=['removed'],kind='reclassified')})
        data=dict(projects=[],interests=[],subscribers=['sensitive'])
        brief=dispatch.assignment(report,data,dict(issues=[dict(id='t',title='name')]),{},'today')
        self.assertNotIn('sensitive',str(brief))
        self.assertFalse(brief['changes']['h']['required'])
        self.assertNotIn('removed',str(brief))

    def test_compare_across_files_only_after_each_reading_is_bound(self):
        from municipal_research.stories import reading
        refs={k:dict(sha=digest(k),physical=1) for k in ('I1','I2')}
        pair={r+key:dict(pages=[key]) for key in refs for r in ('A','B')}
        def entry(*ids):
            return dict(pages=list(ids),compared=[r+k for k in ids for r in ('A','B')],
                        english='Heading',original='כותרת',basis='Visible',limits='')
        checked,gaps=reading.accepted(dict(passages=[entry('I1','I2'),entry('I1'),entry('I2')]),
                                       pair,refs,None,'review')
        self.assertEqual(len(gaps),1)
        self.assertEqual(len(checked),2)
        answer=dict(proposed(),views=['connection'],support=list(checked))
        group={refs['I1']['sha']}
        self.assertFalse(continuing.problem(answer,group,self.fixture.brief,checked))
        answer['support'].pop()
        self.assertTrue(continuing.problem(answer,group,self.fixture.brief,checked))

    def test_invalid_announcement_and_unsupported_connection_are_held(self):
        f=self.fixture
        for values in (dict(notice='inform'),dict(views=['connection']),dict(support=[]),dict(places=['p'])):
            self.assertTrue(continuing.problem(dict(proposed(),**values),{f.h},f.brief,
                {'E1':dict(pages=[dict(sha=f.h)])}))

    def test_prior_incident_cannot_be_resubmitted(self):
        root=self.fixture.root
        case=digest('existing')
        path=dispatch.folder(root,case)
        path.mkdir(parents=True)
        with patch.object(dispatch.jobs,'progress',return_value={'state':'submission_unknown'}), \
             patch.object(dispatch.jobs,'worker') as invoke:
            with self.assertRaisesRegex(ValueError,'automatic resubmission'):
                dispatch.process(root,case)
            invoke.assert_not_called()
