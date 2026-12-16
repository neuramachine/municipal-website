"""Offline suite invariants. Never start a server or depend on a municipality."""
import argparse
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import run as regression


class RegressionTests(unittest.TestCase):
    def test_foreign_keys(self):
        graph = dict(nodes=[{'id':'north'},{'id':'south','parent_id':'north'}],
                     scenarios=[{'id':'sc-1','topic_ids':['south']}],
                     assignments=[{'id':'a-1','topic_ids':['north']}])
        self.assertEqual(regression.topic_result(graph)[0], 'pass')
        graph['nodes'][1]['parent_id']='unpublished'
        graph['assignments'][0]['topic_ids']=['missing','another']
        graph['scenarios'][0]['topic_ids']=['other']
        status, result = regression.topic_result(graph)
        self.assertEqual(status, 'fail')
        self.assertEqual({r['missing'] for r in result['missing']},{'unpublished','missing','another','other'})
        self.assertEqual(regression.topic_result({})[0], 'incomplete')

    def test_missing_candidate_never_passes(self):
        with tempfile.TemporaryDirectory() as work, contextlib.redirect_stdout(io.StringIO()):
            root = Path(work)
            args = argparse.Namespace(output=root/'result',candidate=root/'missing',runtime=root/'none',
                                      cases=regression.HERE/'cases.json',development=False,include=[])
            self.assertEqual(regression.run(args), 2)
            data = regression.load(args.output/'results.json')
            self.assertEqual((data['execution'],data['status']), ('incomplete','incomplete'))
            self.assertEqual(len(data['tests']),len(regression.inventory(regression.load(args.cases))))
            self.assertTrue(all(t['attempt']==1 and t['status']=='incomplete' for t in data['tests']))
            with self.assertRaises(FileExistsError):
                regression.run(args)

    def test_missing_controls_or_duplicate_ids_rejected(self):
        for change in ('duplicate','missing'):
            cases = regression.load(regression.HERE/'cases.json')
            if change=='duplicate':
                cases['previews'].append(cases['previews'][0])
            else:
                cases['claims'] = [r for r in cases['claims'] if not r['control']]
            with self.assertRaises(ValueError):
                regression.inventory(cases)


if __name__=='__main__':
    unittest.main()
