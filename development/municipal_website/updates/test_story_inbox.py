"""Private, synthetic tests for new and existing Reader subjects. No model or network."""
from copy import deepcopy
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from inputs import CITY,digest,encode
import story_preview as preview
import story_inbox as inbox
from test_story_preview import example,item

class InboxTests(unittest.TestCase):
    def fixture(self,path):
        base,story,manifest,snapshot,h=example(path)
        topic='katzrin/existing'
        issue=dict(id=topic,city=CITY,title='Existing',latest='old',seed='enrolled',history_stages=['old'],
                   council_questions=[],gap='keep this',status='retain',why='keep')
        base['issues']=[issue]
        base['events']['old']=dict(id='old',issue=topic,seq=7,record='enrolled',heading='Old',
            body='Keep this record',observed='2026',pages=[8],source=dict(sha='prior'))
        story['change']=dict(action='extend',target=topic,anchors=['old'],revision='approved')
        story['cards'][0].update(date='2021',role='תאריך המסמך')
        for k,x in enumerate(story['cards']):
            x['heading']='Reviewed heading '+str(k)
        _,bank=preview.enroll([story],base,manifest,snapshot,'reader','signed')
        return base,story,bank,h

    def test_observed_once(self):
        inventory={'old':dict(owner='a',file=[1,2,3]),'lost':dict(owner='b',file=[1,2,3])}
        a=inbox.observation('a',inventory,{'old'},{})
        b=inbox.observation('b',dict(old=inventory['old'],new=inventory['lost']),{'old'},
                            dict(old=dict(date='2017-03-01',role='meeting')))
        delta=inbox.changes(a,b)
        self.assertEqual({h:v['kind']for h,v in delta.items()},
                         {'old':'reclassified','lost':'withdrawn','new':'first_seen'})
        self.assertEqual(inbox.changes(b,b),{})
        b['rows']['new']['owner']='bad'
        with self.assertRaises(ValueError):inbox.changes(a,b)

    def test_ledger_change_and_withdrawal_on_same_bytes(self):
        for fields,group,expected in [({},set(),'reader_withdrawn'),({'owner':'c'},{'h'},'record_changed'),
                         ({'file':[9]},{'h'},'binding_changed')]:
            a={'h':dict(owner='a',file=[1])}
            b={'h':dict(a['h'],**fields)}
            change=inbox.changes(inbox.observation('p',a,{'h'},{}),inbox.observation('p',b,group,{}))
            self.assertEqual(change['h']['kind'],expected)

    def test_earlier_addition_preserves_history_and_register(self):
        with TemporaryDirectory() as tmp:
            base,story,bank,h=self.fixture(Path(tmp))
            original=deepcopy(base)
            t,g,p,d=preview.projection(base,[story],bank)
            self.assertEqual(base,original)
            self.assertEqual(len(t['issues']),1)
            self.assertEqual(t['events']['old'],original['events']['old'])
            self.assertEqual(t['issues'][0]['latest'],'old')
            self.assertEqual(t['issues'][0]['status'],'retain')
            self.assertEqual(t['issues'][0]['gap'],'keep this')
            self.assertEqual(t['events']['research-sample0']['seq'],8)
            self.assertEqual(t['events']['research-sample0']['observed'],'2021')
            self.assertEqual(t['records'],original['records'])
            self.assertEqual({x['subject'] for x in g.values()},{'katzrin/existing'})
            self.assertEqual(d['changes'][story['id']]['before']['old'],digest(original['events']['old']))
            self.assertEqual(len(preview.heading_routes(d)),4)
            self.assertEqual(len(d['holds']),1)
            web,_,held=preview.knowledge.website(t,g,p,bank)
            self.assertEqual(web['questions'][0]['issue'],'katzrin/existing')
            self.assertFalse(held)

    def test_new_and_existing_answer_only(self):
        with TemporaryDirectory() as tmp:
            base,v,b,_=self.fixture(Path(tmp))
            v['cards']=[v['cards'][2]]
            _,graph,p,_=preview.projection(base,[v],b)
            self.assertTrue(p and graph)
            v['change'].update(action='new',target='',anchors=[])
            t,g,p,d=preview.projection(base,[v],b)
            self.assertFalse(g or p)
            self.assertEqual(t,base)
            self.assertTrue(d['holds'])

    def test_correct_preserves_material_for_review_without_overwriting(self):
        with TemporaryDirectory() as tmp:
            base,v,b,_=self.fixture(Path(tmp))
            v['change']['action']='correct'
            t,g,p,d=preview.projection(base,[v],b)
            self.assertEqual(t,base)
            self.assertFalse(g or p)
            self.assertTrue(d['holds'][0]['cards'])
            for anchors in ([],['foreign']):
                with self.assertRaises(ValueError):
                    preview.projection(base,[dict(v,change=dict(v['change'],anchors=anchors))],b)

    def test_partial_quote_and_duplicate_title_do_not_leak_into_index(self):
        with TemporaryDirectory() as tmp:
            base,v,b,_=self.fixture(Path(tmp))
            v['checked']['q']=deepcopy(v['checked']['p'])
            v['checked']['q']['pages'][0]['sha']='absent'
            v['checked']['unused']=dict(v['checked']['p'],original='withheld')
            v['cards'].append(item('more','answer',['q','unused']))
            base['questions']=[dict(issue='katzrin/existing',id='retained',title=v['cards'][2]['heading'])]
            t,g,p,d=preview.projection(base,[v],b)
            self.assertFalse(any(x['kind']=='answer' or x['value']=='withheld' for x in g.values()))
            self.assertEqual(len(d['holds']),3)

    def test_routes_require_current_evidence_and_reject_ambiguity(self):
        k=preview.knowledge
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(k.SQL)
            db.execute('insert into knowledge_objects values(?,?,?,?,?,?)',('key','rev','fact','project','','{}'))
            route=dict(route_only=True,claims={'key':'rev'})
            def replace(routes):
                db.execute('delete from settings')
                db.execute('insert into settings values(?)',(encode(dict(headings={k.title_key('milestone'):routes})),))
            replace([route])
            self.assertEqual(k.question_route(db,' milestone '),({'project'},{'key'}))
            replace([route,route])
            self.assertEqual(k.question_route(db,'milestone'),(set(),set()))
            replace([dict(route,claims={'key':'old'})])
            with self.assertRaises(ValueError):k.question_route(db,'milestone')
