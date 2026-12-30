from unittest import TestCase
from . import evaluation as E


class Evaluation(TestCase):
    def test_correct_id_does_not_establish_support(self):
        r=E.topics(['a','b','c'],['a','b','d'],withheld=['c'],citations={
            'a':dict(exact=False,sufficient=True),'b':dict(exact=True,sufficient=False)})
        self.assertEqual(r['precision'],2/3)
        self.assertEqual(r['recall'],2/3)
        self.assertEqual(r['missed'],['c'])
        self.assertEqual(r['false_positives'],['d'])
        self.assertEqual(r['unsupported'],['a','b','d'])
        self.assertEqual(r['exact_citation']['unassessed'],1)
        self.assertEqual(r['citation_sufficiency']['accuracy'],.5)

    def test_empty_and_failed_records_are_visible(self):
        hold=dict(id=1,reference=['a'],withheld=['a'],verified=[],candidates=[],approved=False,
                  eligible=False,stored=False,passage_checks=[],technical_hold=True)
        r=E.records([hold])
        self.assertIsNone(r['accepted_claims']['precision'])
        self.assertIsNone(r['metadata']['accuracy'])
        self.assertEqual(r['completion'],0)
        self.assertIsNone(r['actual_usd']['total'])
        bad=dict(hold,id=2,approved=True,approved_topics=['x'],eligible=True,stored=True,
                 metadata_correct=False,date_correct=False,passage_checks=[False])
        r=E.records([hold,bad])
        self.assertEqual(r['technical_holds'],[1])
        self.assertEqual(r['completion'],.5)
        self.assertEqual(r['accepted_claims']['unsupported'],[(2,'x')])
        self.assertEqual(r['searchable_fidelity']['accuracy'],0)
        self.assertEqual(r['governing_date']['accuracy'],0)

    def test_catalogue_fields_keep_missing_values_and_eligible_holds(self):
        def row(i,title='Report',date='reporting:2024',issuer=None,stored=True):
            pairs={'title':(['Report','Annual report'],title),'issuer':([],issuer),
                   'role':(['statistics'],'statistics'),'date':(['reporting:2024'],date)}
            return dict(id=i,stored=stored,eligible=True,fields={
                k:dict(reference=ref,returned=value if stored else None) for k,(ref,value) in pairs.items()})

        group=[row(1,'Annual report'),row(2,date=None),row(3,date='issued:2024-01-01',issuer='Host'),
               row(4,stored=False),dict(id=5,eligible=False,stored=False)]
        result=E.catalogue_fields(group)
        self.assertEqual(result['pooled'],dict(supported=12,submitted=9,correct=7,precision=7/9,recovery=7/12))
        self.assertEqual(result['without_incorrect_fields'],2)
        self.assertEqual(result['complete_and_correct'],1)
        self.assertEqual(result['fields']['date']['precision'],1/2)
        self.assertEqual(result['fields']['date']['recovery'],1/4)
        self.assertIsNone(result['fields']['issuer']['recovery'])
        self.assertEqual(result['fields']['issuer']['precision'],0)
        self.assertIsNone(E.catalogue_fields([])['pooled']['precision'])
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            E.catalogue_fields([row(1),row(1)])
        pending=row(6)
        pending['fields']['issuer']['reference']=None
        with self.assertRaisesRegex(ValueError,'reviewed'):
            E.catalogue_fields([pending])
        with self.assertRaisesRegex(ValueError,'eligibility'):
            E.catalogue_fields([dict(row(7),eligible=None)])
        with self.assertRaisesRegex(ValueError,'stored'):
            E.catalogue_fields([dict(row(8),stored=False)])
        pending=row(9)
        pending['fields']['issuer']['status']='unable_to_judge'
        with self.assertRaisesRegex(ValueError,'Unresolved'):
            E.catalogue_fields([pending])
        empty=row(10)
        for field in empty['fields'].values():
            field.update(reference=[],returned=None)
        blank=E.catalogue_fields([empty])
        self.assertEqual(blank['without_incorrect_fields'],0)
        self.assertEqual(blank['complete_and_correct'],0)
        unexpected=E.catalogue_fields([dict(row(11),eligible=False)])
        self.assertEqual(unexpected['pooled']['correct'],0)
        self.assertEqual(unexpected['without_incorrect_fields'],0)
