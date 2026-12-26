from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from story_changes import CITY, describe, plan, restricted_copy, shared_pages


class Changes(unittest.TestCase):
    def test_evidence_overlap_is_not_a_target_or_a_title_match(self):
        def event(i, h, n):
            return dict(id=i,issue=i,source=dict(sha=h),pages=[n],heading='Same title')
        old=dict(issues=[dict(id=x,title='Same title',city=CITY) for x in 'abcd'],
                 events={x:event(x,h,n) for x,h,n in [('a','x',2),('b','x',3),('c','y',2),('d','x',2)]},
                 questions=[dict(id='q',title='Which year?',issue='b',city=CITY,
                                 parts=[dict(sources=[dict(sha256='x',pages=[2])])])])
        old['questions'].append(dict(old['questions'][0],id='foreign',city='outside'))
        origin=deepcopy(old)
        link=dict(subject='new',review='reviewed',kind='answer',sources=[dict(sha='x',pages=[2])])
        links={'one':link,'two':dict(link,sources=[dict(sha='x',pages=[7])])}
        row=shared_pages(old,links)['new']
        self.assertEqual(row['cards']['one']['pages'],[dict(sha='x',page=2,previous=['event/a','event/d','question/q'])])
        self.assertEqual(row['cards']['two']['pages'],[])
        self.assertEqual(set(row['prior']),{'event/a','event/d','question/q'})
        self.assertEqual(origin,old)
        self.assertNotIn('target',row)

    def setUp(self):
        self.old = {h:dict(owner=h, file=[1, i, 200, 300]) for i,h in enumerate(('a','b'))}
        self.live = {h:dict(row, bytes=h) for h,row in self.old.items()}
        self.objects = dict(first=dict(sources={'a'}), second=dict(sources={'b'}),
                            title=dict(sources={'a','b'}))
        self.links = {k:dict(kind='answer', subject='subject', reader='q'+k,
                      sources=[dict(sha=h) for h in sorted(self.objects[k]['sources'])], claims={k:'review'})
                      for k in ('first','second')}
        self.initial = self.run_scan()

    def run_scan(self, prior=None):
        return plan('local', self.old, self.links, self.objects, self.live, prior)

    def test_old_original_discovered_and_not_readmitted(self):
        self.live['prior'] = dict(owner='earlier', file=[1,3,200,1])
        found = self.run_scan(self.initial)
        self.assertEqual(found['newly_available'], ['prior'])
        self.assertFalse(found['content'] or found['knowledge'] or found['publication'])
        second = self.run_scan(found)
        self.assertEqual(found['observation'], second['observation'])
        self.assertFalse(second['changed'] or second['newly_available'] or second['unavailable'])

    def test_one_reclassification(self):
        self.live['a']['owner'] = 'changed'
        found = self.run_scan(self.initial)
        self.assertEqual(found['changed'], ['a'])
        self.assertEqual(set(found['knowledge']), {'first','title'})
        self.assertEqual(found['question_routes'], ['qfirst'])
        self.assertEqual(found['unaffected_cards'], 1)
        same = self.run_scan(found)
        self.assertEqual(same['content'], found['content'])
        self.assertFalse(same['changed'])

    def test_read_only_summary_traces_only_affected_items(self):
        self.live['a']['owner'] = 'updated'
        text = describe(self.run_scan(self.initial))
        self.assertIn('1 changed', text)
        self.assertIn('qfirst', text)
        self.assertIn('doc-a', text)
        self.assertNotIn('qsecond', text)
        self.assertNotIn('doc-b', text)
        self.assertIn('nothing was published', text)

    def test_new_document_cannot_create_or_activate_a_copy(self):
        self.live['older'] = dict(owner='old',file=[3,15,72,83])
        current = self.run_scan(self.initial)
        with TemporaryDirectory() as folder, patch('story_changes.scan', return_value=current):
            target = Path(folder)/'unused'
            self.assertIsNone(restricted_copy(None,'local',None,target))
            self.assertFalse(target.exists())

    def test_missing_binding_and_wrong_bytes(self):
        del self.live['b']
        self.live['a']['bytes'] = 'replacement'
        found = self.run_scan(self.initial)
        self.assertEqual(found['unavailable'], ['b'])
        self.assertEqual(found['question_routes'], ['qfirst','qsecond'])
        self.assertEqual(found['knowledge']['title'], ['a','b'])
        self.assertEqual(found['holds']['a'], 'original bytes changed')

    def test_external_record_is_not_new_to_this_reference(self):
        self.live['outside'] = dict(owner='exists', file=[1,4,100,100])
        initial = self.run_scan()
        self.assertFalse(initial['newly_available'])
        self.live['outside']['owner'] = 'reclassified'
        report = self.run_scan(initial)
        self.assertEqual(report['changed'], ['outside'])
        self.assertEqual(report['unaffected_cards'], 2)

    def test_cross_edition_immutable_prior_and_inconsistent_evidence(self):
        forged = deepcopy(self.initial)
        forged['inventory'].pop('a')
        for variant in (forged, dict(self.initial, edition='other')):
            with self.assertRaisesRegex(ValueError, 'earlier observation'):
                self.run_scan(variant)
        self.live['a']['file'] = [2,1,3,4]
        self.objects['first']['sources'] = {'b'}
        with self.assertRaisesRegex(ValueError, 'dependencies disagree'):
            self.run_scan(self.initial)
