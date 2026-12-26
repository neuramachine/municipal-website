"""Original-region matching, including genuine numeric conflicts and ambiguous repetitions."""
import unittest
from copy import deepcopy
import sys
from pathlib import Path
import verify_investigation as demo
# The legacy inputs module prepends another test directory containing test_investigation.py.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from municipal_research import regions,review

def unit(original,english,y=100,cells=None):
    return dict(sha='a'*64,physical=2,image='e'*64,renderer='test',ordinal=1,original=original,
                english=english,reason='test',box=[40,y,910,y+48],cells=cells or [],status='supported')

class Matching(unittest.TestCase):
    def test_bound_preflight(self):
        from municipal_research.preflight import live
        from municipal_research import permit
        live.admit(17,220000,20000,8,5399)
        for bad in [(18,0,1,1,1),(1,239999,2,1,1),(1,0,1,9,1),(1,0,1,1,5400)]:
            with self.assertRaises(ValueError):
                live.admit(*bad)
        with self.assertRaises(ValueError):
            permit.binding(live.ROOT,'wrong',{'synthetic':True})
        run=object.__new__(live.Run)
        run.check=lambda *args:None
        run.stage='research'
        run.job='wrong'
        for root,scope in [(live.BASE,{}),(live.ROOT,{'synthetic':False})]:
            with self.assertRaises(ValueError):
                run.bind(root,'wrong',scope)

    def test_unrelated_coordinates_cannot_reconcile_directly(self):
        x=unit('שדה','Field')
        y=dict(x,box=[22,200,950,300])
        self.assertNotIn('a',review.reconcile({'a':x},{'a':y}))

    def test_missing_unit_reason_is_distinct_from_an_unbound_page(self):
        from municipal_research import contracts
        row=unit('טלפון','Telephone')
        page={k:row.pop(k) for k in ('sha','physical','image','renderer')}
        del row['ordinal']
        row.update(page='h9',reason=' ')
        response=dict(units=[row],reason='All lines read')
        with self.assertRaisesRegex(ValueError,'Unknown translation page'):
            review.canonical(response,'translate',{}, {},{})
        direct=review.canonical(response,'translate',{'h9':('d1',2)},{('d1',2):page},{})
        self.assertFalse(next(iter(direct.values()))['reason'].strip())
        row.update(status='unresolved')
        with self.assertRaisesRegex(ValueError,'Missing uncertainty explanation on h9'):
            review.canonical(response,'translate',{'h9':('d1',2)},{('d1',2):page},{})
        self.assertTrue(contracts.READ['properties']['reason']['description'])
        self.assertEqual(row['reason'],' ')

    def test_table_continuation_keeps_empty_cells_and_exact_fragments(self):
        parts={'a':unit('021 | עץ |','021 | tree |',100,['021','עץ','']),
               'b':unit('| ותיק | 41',' | old | 41',150,['','ותיק','41'])}
        whole=unit('021 | עץ ותיק | 41','021 | old tree | 41',115,['021','עץ ותיק','41'])
        left,right=regions.align(parts,{'x':whole})
        self.assertEqual(left.keys(),right.keys())
        self.assertEqual(next(iter(left.values()))['fragments'][1]['original'],parts['b']['original'])
        wrong=dict(whole,original='021 | עץ | ותיק 41')
        self.assertNotEqual(regions.words(wrong),regions.words(whole))
        parts['b']['physical']+=1
        a,b=regions.align(parts,{'x':whole})
        self.assertFalse(a.keys() & b.keys())

    def test_visible_lines(self):
        a,b=[regions.lines((demo.FOLDER/f'statement-{n}.png').read_bytes()) for n in (16,17)]
        self.assertTrue(a and b and b[-3][3]<b[-2][1])

    def test_order_position_and_equivalence_are_separate(self):
        x=unit('לא נפתח','Has not opened')
        y=unit('נפתח','Opened',170)
        p,q=regions.align({'a':x,'b':y},{'x':dict(y,ordinal=1),'y':dict(x,ordinal=2,box=[48,94,920,152],
                                                       english='Not yet open')})
        self.assertEqual(set(p),set(q))
        self.assertEqual(review.objective(p['a']),review.objective(q['a']))
        # Equivalence still requires a third judgment, never automatic acceptance of a translation.
        self.assertNotEqual(regions.comparable(p['a']),regions.comparable(q['a']))

    def test_split_passage_in_either_direction(self):
        one={'a':dict(unit('שירות חדש בכפוף לאישור','New service subject to approval'),box=[12,85,911,210])}
        split={'b':unit('בכפוף לאישור','subject to approval',150),'c':unit('שירות חדש','New service',99)}
        for x,y in [(one,split),(split,one)]:
            p,q=regions.align(x,y)
            self.assertEqual(p.keys(),q.keys())
            self.assertEqual(len(p),1)
            self.assertEqual(regions.words(next(iter(p.values()))),regions.words(next(iter(q.values()))))

    def test_wrapped_headers_and_continuation(self):
        header=unit('סכום מאושר | סכום ששולם','Approved | Paid',cells=['סכום מאושר','סכום ששולם'])
        split={'b':unit('סכום | סכום','Amount | Amount',98,['סכום','סכום']),
               'c':unit('מאושר | ששולם','Approved | Paid',152,['מאושר','ששולם'])}
        first,blind=regions.align({'a':header},split)
        self.assertEqual(first.keys(),blind.keys())
        self.assertEqual(first['a']['cells'],blind['a']['cells'])
        wrong=deepcopy(split)
        wrong['c'].update(cells=['ששולם','מאושר'],original='ששולם | מאושר')
        self.assertNotIn('a',regions.align({'a':header},wrong)[1])
        part=unit('012 | 32 | 31','012 | 32 | 31',cells=['012','32','31'])
        again=dict(part,box=[38,101,903,158])
        self.assertIn('a',regions.align({'a':part},{'z':again})[1])
        for change in [dict(physical=3),dict(sha='f'*64),dict(cells=['012','31','32']),
                       dict(original='013 | 32 | 31'),dict(image='c'*64)]:
            self.assertNotIn('a',regions.align({'a':part},{'z':dict(again,**change)})[1])

    def test_nearby_rows_never_match_by_position(self):
        x=unit('בקשה 002 מיום 1.2.2025','Request 002 dated 1.2.2025')
        for y in [dict(x,original=x['original'].replace('002','003')),dict(x,original=x['original'].replace('2025','2024')),
                  dict(x,box=[40,160,910,198]),dict(x,original=x['original'].replace('בקשה','החלטה'))]:
            self.assertNotIn('a',regions.align({'a':x},{'b':y})[1])
        self.assertNotIn('a',regions.align({'a':x},{'b':x,'c':dict(x,box=[20,109,880,166])})[1])
        self.assertNotEqual(review.objective(x),review.objective(dict(x,english='Request 002 dated 1.2.2024')))

