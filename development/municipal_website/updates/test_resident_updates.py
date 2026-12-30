"""Mechanical tests only. No original documents, models or resident accounts."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zoneinfo import ZoneInfo

from inputs import digest
from test_resident_preview import question
import resident_followup as follow
import resident_lenses as views
import resident_questions as questions
import resident_state as state
import resident_updates as updates
from story_inbox import observation


def sample():
    left=question('left',[('baseline','one')])
    right=question('right',[('baseline','two')])
    for key,q in enumerate([left,right]):
        q.update(teaser='detail',title=q['id']+' item')
        q['versions'][0]['proof'][0]['sha']=str(key)
    topic=dict(id='p',label='topic',questions=[left,right],matches=[])
    return dict(projects=[topic],interests=[dict(id='i',picks=[dict(question='left')])],notices=[])


def record(g,code=123):
    return g,dict(code=code,data=digest(g),phase='local',inputs={})


def item(title,body,topic):
    return dict(title=title,text=body,metadata=dict(action='read',references=[],project=topic))


class Continuity(TestCase):
    def test_old_date_same_file_and_permission_changes(self):
        data=sample()
        source=lambda stamp:dict(owner=stamp,file=[stamp])
        before=observation('p',{'0':source(1),'1':source(2)},['0','1'],{})
        self.assertIsNone(follow.assignment(data,before,before))
        extra=observation('p',{'0':source(1),'1':source(2),'2':source(0)},['0','2'],{'0':{'type':'new'}})
        task=follow.assignment(data,before,extra,{'1':'secret','2':'detail'})
        self.assertEqual(sorted(task['affected']),['left','right'])
        self.assertEqual([v['kind'] for v in task['documents'].values()],
                         ['reclassified','reader_withdrawn','first_seen'])
        self.assertEqual(task['documents']['1']['leads'],[])
        self.assertNotIn('secret',str(task))
        self.assertEqual(task,follow.assignment(data,before,extra,{'2':'detail'}))
        self.assertEqual(updates.with_metadata(extra,{}),extra)

    def test_mixed_municipalities_and_mixed_snapshots(self):
        with self.assertRaises(ValueError):
            follow.observe(17,{'0':dict(code=27,sha='0')})
        one=observation('a',{},[],{})
        two=observation('b',{},[],{})
        with self.assertRaises(ValueError):
            follow.assignment(sample(),one,two)
        with self.assertRaises(ValueError):
            follow.assignment(sample(),one,dict(one,version='altered'))

    def test_arrival_then_reclassification_without_replacing_prior_snapshot(self):
        start=observation('a',{},[],{})
        v=dict(reader=True,owner='approved',file=['archived'],classification={})
        added=updates.extend(start,{'first':v})
        tagged=updates.with_metadata(added,{'first':{'tag':'new'}})
        again=updates.extend(tagged,{'second':v})
        self.assertEqual(follow.assignment(sample(),start,added)['documents']['first']['kind'],'first_seen')
        self.assertEqual(follow.assignment(sample(),added,tagged)['documents']['first']['kind'],'reclassified')
        self.assertEqual(set(follow.assignment(sample(),tagged,again)['documents']),{'second'})
        self.assertIsNone(follow.assignment(sample(),again,updates.with_metadata(again,{})))
        self.assertEqual(start['rows'],{})
        self.assertFalse(added['rows']['first']['classification'])
        with self.assertRaises(ValueError):
            updates.extend(added,{'first':v})

    def test_withdrawal_removes_dependent_history_and_recommendations(self):
        g=sample()
        g['continuing']=dict(collections=[{'id':'money'}])
        kept=follow.without(g,{'0'})
        self.assertEqual(list(follow.all_questions(kept)),['right'])
        self.assertEqual(kept['interests'],[])
        self.assertNotIn('continuing',kept)
        self.assertEqual(len(follow.all_questions(g)),2)
        self.assertIs(g,follow.without(g,{'other'}))

    def test_change_only_one_sibling(self):
        g=sample()
        q=follow.all_questions(g)['left']
        v=q['versions'][0]
        profile=dict(id='p',label='topic',questions=[dict(key='L',id='left',title=q['title'])],
                     when='reviewed again',message='limited',coverage='partial')
        copy=dict.fromkeys(['answer','missing','why','action','effect','lead','inquiry','heading','delta'],'text')
        copy.update(notice='inform',result='confirmed',references={'n':'source'})
        stage=dict(phase='s',files={'s-packet':'checked'},projects=[profile],answers={'L':copy})
        ruling=dict(label='partial',reason='why',notice='inform',evidence=['n'])
        anchor=dict(sha='latest',page=1,doc='file')
        checks=({'L':ruling},{'L':deepcopy(ruling)}, {},{'n':anchor},{'latest':'page'})
        new=follow.append(g,stage,checks,expected={'left':v['revision']})
        self.assertEqual(follow.all_questions(new)['right'],follow.all_questions(g)['right'])
        self.assertEqual(new['notices'][0]['questions'],['left'])
        self.assertEqual(len(follow.all_questions(new)['left']['versions']),2)
        with self.assertRaises(ValueError):
            follow.append(new,stage,checks,expected={'left':v['revision']})
        checks[1]['L']['notice']='hold'
        with self.assertRaises(ValueError):
            follow.append(g,stage,checks,expected={'left':v['revision']})

    def test_joint_notification_after_different_private_histories(self):
        initial=('baseline','first')
        addition=('inform','change')
        sibling=question('sibling',[initial,addition])
        other=question('other',[initial,('silent','unrelated'),addition])
        result=questions.announcements([dict(id='project',label='topic',questions=[sibling,other])])
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['step'],2)
        self.assertEqual(result[0]['steps'],{'other':3})

    def test_new_question_under_existing_project_keeps_siblings(self):
        g=sample()
        before=deepcopy(g)
        spec=dict(id='p',label='topic',questions=[dict(key='F',id='follow',title='new',teaser='new')],
                  when='as of',message='first',coverage='one page')
        answer=dict.fromkeys(['answer','missing','why','action','effect','lead','inquiry','heading'],'limited')
        answer.update(notice='baseline',result='confirmed',references={'n':'source'})
        stage=dict(phase='s',files={'s-packet':'checked'},projects=[spec],answers={'F':answer})
        assessment=dict(label='partial',reason='why',notice='baseline',evidence=['n'])
        review=({'F':assessment},{'F':deepcopy(assessment)}, {},
                {'n':dict(sha='latest',page=1,doc='file')},{'latest':'page'})
        new=follow.append(g,stage,review,expected={'follow':None})
        self.assertEqual(g,before)
        self.assertEqual(new['projects'][0]['questions'][:-1],g['projects'][0]['questions'])
        self.assertEqual(new['notices'],[])
        self.assertEqual(len(follow.all_questions(new)),3)


class PrivateEditions(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.first=sample()
        self.other=follow.without(self.first,{'0'})
        self.store,self.history=state.activate(self.root,123,[record(self.first)],lambda:None)
        self.head=self.store.name

    def test_refusal_during_final_validation_does_not_change_pointer(self):
        def stop():
            raise ValueError('withdrawal')
        with self.assertRaisesRegex(ValueError,'withdrawal'):
            state.activate(self.root,123,[record(self.first),record(self.other)],stop,expected=self.head)
        self.assertEqual(state.pointer(self.store.parent),self.head)
        with self.assertRaisesRegex(ValueError,'withdrawal'):
            state.lookup(self.store,123,'left',guard=stop)

    def test_old_index_rejected_and_new_edition_reused(self):
        seq=list(map(record,(self.first,self.other)))
        current,ids=state.activate(self.root,123,seq,lambda:None,expected=self.head)
        self.assertEqual(len(ids),2)
        self.assertEqual(state.activate(self.root,123,seq,lambda:None,expected=ids[-1]),(current,ids))
        with self.assertRaises(ValueError):
            state.lookup(self.store,123,'left',guard=lambda:None)
        self.assertEqual(state.lookup(current,123,'left',guard=lambda:None)['results'],[])
        self.assertEqual(state.lookup(current,123,'right',guard=lambda:None)['results'][0]['id'],'right')
        with self.assertRaises(ValueError):
            state.activate(self.root,123,seq,lambda:None,expected=self.head)
        with self.assertRaises(ValueError):
            state.activate(self.root,123,seq[:1],lambda:None,expected=ids[-1])

    def test_refuse_wrong_authority_and_tampered_index(self):
        with self.assertRaises(ValueError):
            state.lookup(self.store,124,'left',guard=lambda:None)
        with self.assertRaises(ValueError):
            state.activate(self.root,444,[record(self.first)],lambda:None)
        with (self.store/state.export.DB).open('ab') as f:
            f.write(b'x')
        with self.assertRaises(ValueError):
            state.lookup(self.store,123,'left',guard=lambda:None)

    def test_number_alone_does_not_match_an_unrelated_subject(self):
        pool={'q':item('Swimming pool','closed 2032','a'),
              's':item('תקציב','11/2032','b')}
        self.assertEqual(state.search(pool,'bicycle lanes 2032'),[])
        self.assertEqual(state.search(pool,'בריאות 2032'),[])
        self.assertEqual(state.search(pool,'swimming 2032'),['q'])
        self.assertEqual(state.search(pool,'מכרז 11/2032'),['s'])
        self.assertEqual(set(state.search(pool,'2032')),set(pool))

    def test_single_shared_word_is_not_a_multiword_match(self):
        pool={'q':item('מועדון בריכה','2032 פתוח','a'),
              's':item('cycle routes','parks','b')}
        self.assertEqual(state.search(pool,'בריכת גנים'),[])
        self.assertEqual(state.search(pool,'מועדון נוער'),[])
        self.assertEqual(state.search(pool,'school cycle timetable'),[])
        self.assertEqual(state.search(pool,'מועדון נוער 2032'),[])
        self.assertEqual(state.search(pool,'בריכה'),['q'])
        self.assertEqual(state.search(pool,'למועדון בריכה חדש'),['q'])
        self.assertEqual(state.search(pool,'where are cycle routes'),['s'])

    def test_query_and_authority_filters(self):
        pool={'q':item('notice','84/2031','a'),'s':item('notice','89/2031','b'),
              'd':item('local community','יום','c')}
        self.assertEqual(state.search(pool,'notice 89/2031'),['s'])
        self.assertEqual(state.search(pool,'notice 91/2031'),[])
        self.assertEqual(state.search(pool,'מעון יום',{'a':'מעון יום חדש'}),['q'])
        self.assertEqual(state.search(pool,'2,900,000'),[])
        self.assertEqual(state.search(pool,' '),[])
        with self.assertRaises(ValueError):
            state.lookup(self.store,123,'x'*201,guard=lambda:None)


class Views(TestCase):
    def test_dates_do_not_grant_eligibility(self):
        day='02.04.2025'
        midnight={'date':'2025-04-02','hour':'24:00'}
        self.assertEqual(views.window(midnight,day)['status'],'unconfirmed')
        next_day=datetime(2025,4,3,0,1,tzinfo=ZoneInfo('Asia/Jerusalem'))
        self.assertEqual(views.window(midnight,day,now=next_day)['status'],'ended')
        self.assertEqual(views.window({'conflict':True},day)['status'],'disputed')
        for invalid in [dict(midnight,conflict=True),dict(midnight,hour='24:01')]:
            with self.assertRaises(ValueError):
                views.window(invalid,day)

    def test_arithmetic_and_evidence(self):
        label={'field':'answer','label':'Funding'}
        group=dict(steps=[label],id='comparison',title='Comparison',
                   numbers=[dict(step=1,amount=60),dict(step=1,amount=80)],
                   calculations=[dict(left=0,right=1,result=-20)])
        self.assertEqual(group,views.collection(group,lambda s:dict(answer='...')))
        with self.assertRaises(ValueError):
            views.collection(group,lambda s:dict(answer=''))
        group['calculations'][0]['result']=20
        with self.assertRaises(ValueError):
            views.collection(group,lambda s:dict(answer='...'))

    def test_missing_shape_disputed_location_and_point_on_boundary(self):
        source={'title':'Map'}
        def feature(kind,wkt):
            return dict(source='s',kind=kind,name_he='place',geometry=dict(crs=2039,wkts=[wkt]))
        features={'p':feature('point','POINT(1 1)'),
                  'b':feature('area','POLYGON((0 0,1 0,1 1,0 1,0 0))')}
        bank=dict(geometry_crs=2039,sources={'s':source},features=features)
        plan=dict(crs=2039,inputs=features,layers={'s':source},boundaries=['b'],points=['p'],focus=[])
        answer=dict(label='supported',reason='geometry',evidence=['s'],zones=['b'])
        first=dict(human=False,method='first',answers={'p':answer})
        blind=deepcopy(dict(first,method='independent'))
        places=views.locate(bank,plan,first,blind,[])
        self.assertEqual(places[0]['points'][0]['id'],'p')
        self.assertFalse(places[0]['projects'])
        blind['answers']['p']['zones']=[]
        with self.assertRaises(ValueError):
            views.locate(bank,plan,first,blind,[])
        features['p']['geometry']['wkts']=[]
        with self.assertRaises(ValueError):
            views.locate(bank,plan,first,first|{'method':'other'},[])
