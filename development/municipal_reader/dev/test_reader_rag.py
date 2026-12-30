"""Offline development checks for context admission, isolation and delivery."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch
from time import monotonic

import reader_rag as rag


class ReaderChecks(unittest.TestCase):
    def setUp(self):
        city = rag.gateway.CITY
        self.city = city
        self.server = NS(records={'one','two'}, citations={'doc-a':'a'*64},
                         resources={'/progress-timeline/reviewed.json': json.dumps(dict(
                             issues=[dict(id='alpha',city=city,title='A'),dict(id='beta',city=city,title='B')],
                             events={'a':dict(id='a',record='one',heading='First',issue='alpha'),
                                     'b':dict(id='b',record='two',heading='Second',issue='beta')},
                             menu_questions=[],questions=[],links=[dict(src='a',dst='b',reason='linked')]))})
        geo = dict(city=city, decision_places=dict(records={
            'one':[dict(site_id='site')], 'two':[dict(site_id='site',orientation_only=True)]}))
        self.reader = rag.Reader(Path('.'),self.server,NS(catalog=Mock(),collection={},geography=geo),'s')
        self.directory = self.reader.directory
        self.city_request = dict(query='מה קרה?',municipality=city,scope='city',rag='context')
        self.proxy = NS(approved_results=lambda value,path:value)

    def test_preference_is_one_request_only(self):
        focus = self.directory.resolve(dict(self.city_request,prefer='place:site'))['navigation']
        self.assertEqual(focus['direct'],['decision:one','event:a'])
        self.assertNotIn('decision:two',focus['direct'])
        self.assertFalse(focus['only'])
        self.assertNotIn('navigation',self.directory.resolve(self.city_request))
        self.assertNotIn('navigation',self.directory.resolve(dict(self.city_request,rag='selector')))

    def test_hard_boundary(self):
        frame = self.directory.resolve(dict(self.city_request,scope='decision',record='one'))
        self.assertTrue(frame['navigation']['only'])
        self.assertEqual(frame['navigation']['related'],[])
        self.assertNotIn('event:b',frame['navigation']['direct'])
        pages = [['doc-a',1],['doc-a',3]]
        frame = self.directory.resolve(dict(self.city_request,scope='context',context=dict(records=[],pages=pages)))
        self.assertEqual(frame['resident']['context'],dict(links=pages))
        self.assertNotIn('navigation',frame)

    def test_reject_forged_and_mixed_context(self):
        for delta in (dict(prefer='place:unknown'),dict(municipality='other'),
                      dict(prefer=dict(records=['one'],url='https://example.org')),
                      dict(prefer=dict(records=['one'],coordinates=[30,30])),
                      dict(prefer='decision:one',rag='selector'),
                      dict(prefer='decision:one',scope='decision',record='two'),
                      dict(prefer={'records':[],'doc':'doc-a','page':True})):
            with self.subTest(delta=delta),self.assertRaises(ValueError):
                self.directory.resolve(dict(self.city_request,**delta))

    def test_expired_queue_never_dispatches(self):
        with patch.object(rag,'exchange') as send:
            value=self.reader.answer(self.proxy,self.city_request,monotonic()-15,{})
            self.assertEqual(value,rag.empty('timed_out'))
            send.assert_not_called()

    def test_wrong_model_or_excess_calls(self):
        pin=dict(ready=True,private=True,city=self.city,snapshot='s',base=rag.BASE,adapter=rag.ADAPTER,
                 code=rag.WORKER,index=rag.INDEX,budget_s=14)
        for delta in (dict(base='wrong'),dict(adapter='wrong'),dict(index='other'),dict(code='stale'),
                      dict(snapshot='retired'),dict(city='other'),dict(budget_s=15),dict()):
            packet=dict(identity=dict(pin,**delta),result=dict(ok=True,usage=[{},{}],diagnostics=dict(would_call=True)))
            with patch.object(rag,'exchange',return_value=packet) as send, patch.object(rag,'approved') as approve:
                value=self.reader.answer(self.proxy,self.city_request,monotonic(),{})
                self.assertEqual(value,rag.empty('unavailable'))
                send.assert_called_once()
                approve.assert_not_called()

    def test_historical_grant_does_not_authorize_a_link_or_another_scope(self):
        row=dict(kind='website',title='First',ident='event:a',origin='historical_unlinked',
                 passage='a'*64,revision='a'*64,snapshot='s')
        result=dict(issued=dict(status='answered',results=[row],statements=[dict(reference=1,text='one')]),
                    reading=dict(display=['one'],warnings=[],partial=False),retrieval=dict(relation=[]))
        def show(frame):
            return rag.approved(self.proxy,self.directory,dict(snapshot='s'),frame,result)
        value=show(self.directory.resolve(self.city_request))
        self.assertFalse(value['catalog'][0]['links'])
        self.assertNotIn('key',value['catalog'][0])
        self.assertNotIn('revision',json.dumps(value))
        with self.assertRaises(ValueError):
            show(dict(resident=dict(context=dict(doc='doc-a',page=1))))
        result['retrieval']['relation']=['selected']
        with self.assertRaises(ValueError):
            show(self.directory.resolve(dict(self.city_request,scope='decision',record='two')))

    def test_page_and_grant_checks_precede_delivery(self):
        ref=dict(ident='doc-a',page=2,sha='a'*64,role='reviewed_quote',grant='g',image='i',text_digest='b'*64,review='r')
        row=dict(kind='document',title='First',ident='doc-a',basis='reviewed',revision='a'*64,
                 sha='a'*64,sources=[ref],review='r')
        data=dict(issued=dict(status='answered',results=[row],statements=[dict(reference=1,text='one',quote='one')]),
                  reading=dict(display=['one'],warnings=[],partial=False),retrieval=dict(relation=[]))
        frame=dict(resident=dict(context=dict(doc='doc-a',page=1)))
        for delta in ({},dict(page=1,grant=None),dict(page=1,grant='g',sha='b'*64)):
            ref.update(delta)
            with self.assertRaises(ValueError):
                rag.approved(self.proxy,self.directory,{},frame,data)

    def test_cancelled_request_releases_its_slot_before_inference(self):
        peer, caller = rag.socket.socketpair()
        caller.close()
        with peer:
            self.proxy.connection = peer
            with patch.object(rag,'exchange') as send:
                value=self.reader.answer(self.proxy,self.city_request,monotonic(),{})
                self.assertEqual(value,rag.empty('unavailable'))
                send.assert_not_called()
                self.assertEqual(rag.local_answers._slot.active,0)

    def test_unavailable_source_cannot_be_sent_to_the_selector(self):
        request=dict(self.city_request,scope='context',context=dict(doc='doc-a',page=1,records=[]))
        self.directory.catalog.source.side_effect=KeyError('withdrawn')
        with patch.object(rag,'exchange') as send:
            value=self.reader.answer(self.proxy,request,monotonic(),{})
            self.assertEqual(value,rag.empty('unavailable'))
            send.assert_not_called()
