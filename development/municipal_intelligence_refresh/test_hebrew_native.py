"""The signed private story path and the original source review boundary."""
import unittest
from unittest.mock import patch
import pymupdf

from test_story_continuity import Study,selection
from municipal_research import contracts as c
from municipal_research.stories import discovery,hebrew,packet,study

A='daaa1112'
B='ddef4567'
PAGE=dict(doc=A,physical=51,sha='aaa111234')
INCOMING=dict(doc=B,physical=1,sha='def456789')
CARD=dict(kind='milestone',heading='תיקון',body='החוזה תוקן',date='2022',role='שינוי',
          opening='P1',support=[dict(page='P1',quote='החוזה תוקן')])

def draft(*cards,**extra):
    return dict(cards=list(cards),title='תיקון החוזה',aliases=[],reason='אין מידע על הביצוע',**extra)

def resolve(*rows):
    return draft(*[dict(**r,compared=['A1','B1'],basis='מקור') for r in rows])

def image(root,doc,n,*args):
    return b'pixels'+str(n).encode(),dict(sha=doc['sha'],image='hash',physical=n)

def frame(*marks):
    pix=pymupdf.Pixmap(pymupdf.csRGB,(0,0,110,90),False)
    pix.clear_with(255)
    for x,y in marks:
        pix.set_pixel(x,y,(255,254,255))
    return pix.tobytes('png')

class PagePacketTest(unittest.TestCase):
    def test_blank_or_ink_on_all_edges(self):
        for raw in (frame(),frame((0,0),(109,89))):
            self.assertEqual(packet.margins(raw),(raw,None))

    def test_faint_and_marginal_marks_survive(self):
        small,region=packet.margins(frame((0,21),(65,72)))
        self.assertEqual(region,[110,90,0,13])
        cropped=pymupdf.Pixmap(small)
        self.assertEqual((cropped.width,cropped.height),(74,68))
        for x,y in ((0,8),(65,59)):
            self.assertEqual(cropped.pixel(x,y),(255,254,255))

    def test_proposal_keeps_repeated_and_same_text_different_pages(self):
        card=dict(CARD,date='',role='',opening='',
                  support=CARD['support']*2+[dict(CARD['support'][0],page='P2')])
        display=packet.proposals({'A1':card})['A1']
        self.assertEqual(display['support'],[['P1','החוזה תוקן']]*2+[['P2','החוזה תוקן']])
        self.assertNotIn('role',display)
        self.assertEqual(card['role'],'')

class CheckedCase(Study):
    def __init__(self):
        super().__init__()
        self.active=set()
        self.root=None
        self.scope=dict(language='he')
        self.inputs=[]
        for k,v in self.inv.docs.items():
            v['grant']='grant'+k

    def ask(self,role,rules,packet,shape,images=None):
        self.inputs.append((rules,images))
        response=super().ask(role,rules,packet,shape,images)
        return c.parse(c.encode(response),shape,legacy=False)

@patch.object(hebrew.evidence,'render',side_effect=image)
class NativeTest(unittest.TestCase):
    def setUp(self):
        self.case=CheckedCase()
        self.browser=discovery.Browser(self.case.inv)

    def trial(self,*replies):
        self.case.replies=list(replies)
        return hebrew.investigate(self.case,'חוזה',[PAGE],'test')

    def test_equal_drafts_blind(self,render):
        a=draft(CARD)
        checked,item,holds=self.trial(a,a)
        self.assertEqual(len(self.case.seen),2)
        self.assertEqual(*self.case.seen)
        self.assertEqual(set(self.case.seen[0][1]),{'subject','pages'})
        self.assertEqual(render.call_count,1)
        self.assertFalse(holds)
        self.assertEqual(set(checked),set(item['cards'][0]['support']))
        x,=checked.values()
        self.assertEqual((x['language'],x['original']),('he','החוזה תוקן'))
        self.assertNotIn('english',x)
        self.assertEqual(x['pages'][0]['grant'],'granta')

    def test_dispute_review_with_original(self,render):
        other=dict(CARD,heading='מועד השינוי')
        for row in [dict(take='A1'),dict(revised=CARD)]:
            checked,item,issues=self.trial(draft(CARD),draft(other),resolve(row))
            self.assertEqual(self.case.inputs[-1][1],{'P1':b'pixels51'})
            self.assertEqual(len(checked),1)
            self.assertEqual(item['cards'][0]['heading'],CARD['heading'])
            self.assertFalse(issues)

    def test_same_lossless_view_for_both_readers_and_arbiter(self,render):
        raw=frame((28,26),(60,50))
        render.side_effect=None
        render.return_value=raw,dict(sha=PAGE['sha'],image='full',physical=51)
        self.case.scope['evidence_view']='lossless'
        checked,content,issues=self.trial(draft(CARD),draft(dict(CARD,heading='מועד')),
                                           resolve(dict(take='A1')))
        self.assertFalse(issues)
        self.assertEqual(len(self.case.inputs),3)
        view,offset=packet.margins(raw)
        self.assertNotEqual(raw,view)
        for _,images in self.case.inputs:
            self.assertEqual(images,{'P1':view})
        for _,body in self.case.seen:
            self.assertEqual(body['pages']['P1']['frame'],offset)
        row=self.case.seen[-1][1]['proposals']['A1']
        self.assertEqual(row['support'],[['P1','החוזה תוקן']])
        self.assertEqual(next(iter(checked.values()))['pages'][0]['image'],'full')
        self.assertEqual(content['cards'][0]['body'],CARD['body'])

    def test_quarantine_only_the_broken_claim(self,render):
        bad=dict(CARD,opening='')
        verdict=resolve(dict(take='A1'),dict(revised=bad))
        checked,item,issues=self.trial(draft(CARD),draft(bad),verdict)
        self.assertEqual([len(x)for x in [checked,item['cards'],issues]],[1,1,1])
        self.assertIn('B1',self.case.seen[2][1]['corrections'])

    def test_no_fake_support(self,render):
        with self.assertRaises(ValueError):
            self.trial(draft(dict(CARD,support=[dict(page='P9',quote='מזויף')])))
        for bad in [dict(CARD,kind='connection'),dict(CARD,support=[dict(page='P1',quote='')])]:
            checked,item,issues=self.trial(draft(bad),draft(bad),resolve(dict(take='B1')))
            self.assertFalse(checked or item)
            self.assertTrue(issues)
        with self.assertRaises(ValueError):
            hebrew.investigate(self.case,'חוזה',[dict(PAGE,physical=99)],'bad')

    def test_signed_matched_pages_are_not_a_search(self,render):
        rows=selection(A,[51])['open']
        self.case.scope['matched_pages']={'t':rows}
        self.case.replies=[draft(CARD)]*2
        result=study.story(self.case,self.browser,'t','s1')
        self.assertEqual(result['selection']['pages'],[PAGE])
        self.assertEqual(result['state'],'requires_source_review')
        self.assertEqual(len(self.case.seen),2)
        self.assertIn('s1.hebrew',self.case.history)
        rows.append(dict(doc=A,pages=[51]))
        with self.assertRaises(ValueError):
            hebrew.select(self.case,self.browser,'t',[])

    def test_reuse_original_only_and_recheck_grants(self,render):
        prior,_,_=self.trial(draft(CARD),draft(CARD))
        old=dict(CARD,opening='Q1',support=[dict(page='Q1',quote='')])
        both=draft(old,CARD,change='new evidence')
        self.case.replies=[both,both]
        checked,item,issues=hebrew.investigate(self.case,'חוזה',[INCOMING],'update',prior)
        self.assertEqual(set(self.case.inputs[-1][1]),{'P1'})
        self.assertEqual(len(checked),2)
        self.assertFalse(issues)
        self.assertTrue(checked.keys()>=prior.keys())
        self.case.inv.docs['a']['grant']='expired'
        with self.assertRaises(ValueError):
            hebrew.investigate(self.case,'חוזה',[INCOMING],'bad',prior)

    def test_updates_cannot_replace_prior_quotes_or_invent_changes(self,render):
        prior,_,_=self.trial(draft(CARD),draft(CARD))
        fake=dict(CARD,opening='Q1',support=[dict(page='Q1',quote='מזויף')])
        for a in (draft(fake,change='new evidence'),draft(CARD,change='no material change'),
                  draft(change='uncertain')):
            self.case.replies=[a,a]
            checked,item,issues=hebrew.investigate(self.case,'חוזה',[INCOMING],'update',prior)
            self.assertFalse(checked or item)
            self.assertTrue(issues)

    def test_navigation_text_is_never_an_accepted_quote(self,render):
        self.case.replies=[dict(searches=[dict(terms=['alpha'],offset=0)],reason='search'),
                           dict(selection(A,[51,2]),read_first=1),
                           dict(open=[dict(doc=A,pages=[35])],drop=[dict(doc=A,pages=[2])],reason='new')]
        result=hebrew.select(self.case,self.browser,'חוזה',[])
        self.assertEqual([p['physical']for p in result['pages']],[51,35])
        self.assertEqual(self.case.seen[-1][1]['previews'][0]['text'],'alpha')
        self.assertFalse(render.called or self.case.history)

    def test_invalid_reselection_does_not_discard_choices(self,render):
        self.case.replies=[dict(searches=[dict(terms=['alpha'],offset=0)],reason='search'),
                           dict(selection(A,[51,2]),read_first=1),
                           dict(open=[dict(doc=A,pages=[98])],drop=[dict(doc=A,pages=[51])],reason='new')]
        result=hebrew.select(self.case,self.browser,'חוזה',[])
        self.assertEqual([p['physical']for p in result['pages']],[51,2])
        self.assertTrue(result['gaps'])

    def test_no_change_keeps_every_provisional_page(self,render):
        self.case.replies=[dict(searches=[dict(terms=['alpha'],offset=0)],reason='search'),
                           dict(selection(A,[51,2]),read_first=1),
                           dict(open=[],drop=[],reason='keep both')]
        result=hebrew.select(self.case,self.browser,'חוזה',[])
        self.assertEqual([p['physical']for p in result['pages']],[51,2])
        self.assertFalse(result['gaps'])

    def test_same_budget_can_replace_preview_before_sending_images(self,render):
        self.case.limits['pages']=2
        self.case.inv.text['a'][51]='alpha'+'x'*3000+'סיום'
        self.case.replies=[dict(searches=[dict(terms=['alpha'],offset=0)],reason='search'),
                           dict(selection(A,[51,2]),read_first=2),
                           dict(open=[dict(doc=A,pages=[35])],drop=[dict(doc=A,pages=[51])],
                                reason='First preview belongs to a different subject'),
                           draft(CARD),draft(CARD)]
        result=hebrew.story(self.case,self.browser,'חוזה','s1')
        self.assertEqual([r.args[2]for r in render.call_args_list],[2,35])
        self.assertEqual([p['physical']for p in result['selection']['pages']],[2,35])
        preview=self.case.seen[2][1]['previews'][0]['text']
        self.assertTrue(preview.startswith('alpha') and preview.endswith('סיום'))
        self.assertLessEqual(len(preview),1600)
        self.assertEqual([k for k,_ in self.case.seen].count('Hebrew investigator'),2)
        self.assertNotIn('alpha',c.encode(result['checked']))

    def test_contradictory_preview_change_keeps_originals(self,render):
        self.case.replies=[dict(searches=[dict(terms=['alpha'],offset=0)],reason='search'),
                           dict(selection(A,[51,2]),read_first=1),
                           dict(open=[dict(doc=A,pages=[51])],drop=[dict(doc=A,pages=[51,2])],reason='new')]
        result=hebrew.select(self.case,self.browser,'חוזה',[])
        self.assertEqual([p['physical']for p in result['pages']],[51,2])
        self.assertTrue(result['gaps'])

    def test_omitting_unrelated_preview_avoids_both_image_readings(self,render):
        self.case.replies=[dict(searches=[dict(terms=['alpha'],offset=0)],reason='search'),
                           dict(selection(A,[51]),read_first=1),
                           dict(open=[],drop=[dict(doc=A,pages=[51])],reason='Different contract')]
        result=hebrew.story(self.case,self.browser,'חוזה','s1')
        self.assertFalse(render.called or result['checked'] or result['content'])
        self.assertEqual(result['state'],'incomplete')

    def test_incoming_search_isolated_and_can_stop_at_navigation(self,render):
        self.case.replies=[dict(searches=[dict(terms=['alpha'],offset=0)],reason='search'),
                           dict(selection(B,[1]),read_first=1),
                           dict(open=[],drop=[dict(doc=B,pages=[1])],reason='Different procurement')]
        prior=dict(language='he',topic='חוזה',checked={})
        self.assertIs(study.change(self.case,prior,['def456789'],'later'),prior)
        self.assertNotIn(A,c.encode(self.case.seen))
        self.assertFalse(render.called or self.case.replies)
        self.assertIn('later.retained',self.case.history)

if __name__=='__main__':
    unittest.main()
