"""Mechanical invariants for the offline index. No inference or Reader calls."""
from collections import defaultdict
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import search as s


class Contracts(unittest.TestCase):
    def test_scope_never_widens(self):
        q = dict(municipality=s.CITY,query="?",scope="context")
        for c in ({},dict(doc='x',page=True),dict(doc='x',page=0),dict(links=[]),
                  dict(pages=[['x',1]],doc='y'),dict(records=['r'],doc='x',page=1),
                  dict(map_panel='about'),dict(doc='x',page=1,links=[['x',1]])):
            with self.assertRaises(ValueError):
                s.scope(dict(q,context=c))
        self.assertEqual(s.scope(dict(q,context=dict(pages=[['z',2],['a',3]]))),{('z',2),('a',3)})
        with self.assertRaises(ValueError):
            s.scope(dict(q,scope='city',context=dict(links=[['z',2]])))

    def test_changed_source(self):
        state=dict(links={'a':dict(sources=[dict(sha='h',pages=[1])],revision='old')},
                   superseded=[],model_access={'h':'grant'})
        item=dict(sha='h',physical=1,access='grant',anchors=s.anchors(state,'h',1))
        self.assertTrue(s.current_source(state,item))
        for change in (dict(model_access={}),dict(model_access={'h':'new'}),dict(superseded=['a']),dict(links={})):
            self.assertFalse(s.current_source(dict(state,**change),item))
        state['links']['a']['revision']='new'
        self.assertFalse(s.current_source(state,item))

    def test_review_required(self):
        src=dict(passages=['x'])
        positive=dict(label='supported',reason='page')
        negative=dict(label='unsupported',reason='missing')
        record=dict(initial=positive,independent=negative,adjudication=None,final='supported',source=src)
        with self.assertRaises(ValueError):
            list(s.approved({s.digest(src):record}))
        record.update(adjudication=negative,final='unsupported')
        self.assertFalse(list(s.approved({s.digest(src):record})))
        with self.assertRaises(ValueError):
            list(s.approved({'old':record}))

    def test_incremental(self):
        sent=[]
        def embed(text):
            sent.extend(text)
            return [np.full(1024,1/32,dtype=np.float32) for _ in text]
        with tempfile.TemporaryDirectory()as folder:
            db=Path(folder)/'vectors.db'
            def write(rows,encoder='a'):
                return s.incremental(db,rows,{},encoder,embed,lambda:None)[1]
            rows={'a':('alpha',['x'],'r1'),'b':('beta',['y'],'r1')}
            self.assertEqual(write(rows)['embedded'],2)
            self.assertEqual(write(rows)['reused'],2)
            rows['a']=('alpha',['x'],'r2')
            self.assertEqual(write(rows)['embedded'],1)
            rows.pop('b')
            self.assertEqual(write(rows)['retired'],1)
            self.assertEqual(write(rows,'b')['embedded'],1)
            self.assertEqual(sent,['alpha','beta','alpha','alpha'])

    def test_linked_evidence(self):
        blocks={k:s.Block(k,subject,'title',((k,1),),text,'','v') for k,subject,text in
                [('a','topic','headline\nA'),('b','other','X'),('c','topic','D')]}
        rows=s.packets(blocks,dict(a=1,b=.9,c=.7),{})
        self.assertEqual([row[0].key for row in rows],['a','c','b'])
        self.assertEqual(s.packets(blocks,dict(a=1),{},budget=10),[])

    def test_measures(self):
        self.assertFalse(s.supported_literals('16','160'))
        self.assertFalse(s.supported_literals('z@abc.co.il','ab@abc.co.il'))
        self.assertTrue(s.supported_literals('1,200','1200'))

    def test_citation_and_verification(self):
        rows=[[s.Block('a','t','name',(('a'*64,2),),'טקסט 9','','v')]]
        raw={'statements':[dict(refs=[1],text='9'),dict(refs=[2],text='9'),dict(refs=[1],text='10')]}
        for keep,expected in [([],0),([True],0),([1],1)]:
            with patch.object(s.llm,'chat',side_effect=[raw,dict(keep=keep)]):
                answer=s.compose('?',{},rows,lambda:None,{})
                self.assertEqual(len(answer['results']),expected)
                if expected:
                    self.assertEqual(answer['results'][0]['page'],2)
                    self.assertEqual(answer['statements'][0]['text'],'9')


if __name__=='__main__':
    unittest.main()
