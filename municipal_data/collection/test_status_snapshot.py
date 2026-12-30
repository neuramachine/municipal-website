"""Concurrent readers share a calculation without reusing stale controls."""
from concurrent.futures import ThreadPoolExecutor, Future
from threading import Event
from unittest import TestCase
from unittest.mock import patch, MagicMock
import dashboard


class StatusSnapshot(TestCase):
    def test_quick_reader_keeps_funding_keys_and_does_not_cache_controls(self):
        reader=MagicMock()
        reader.submit.return_value.result.side_effect=[
            dict(budgets={32:dict(left=1)},runs=[dict(id=1,status='running')]),
            dict(budgets={32:dict(left=0)},runs=[dict(id=1,status='paused')])]
        first=dashboard.status_snapshot('',0,True,reader=reader)
        self.assertEqual(first['budgets'][32]['left'],1)
        self.assertEqual(dashboard.status_snapshot('',0,True,reader=reader)['runs'][0]['status'],'paused')
        self.assertEqual(reader.submit.call_count,2)
        with patch.object(dashboard,'read_status',return_value=dict(runs=[])) as local:
            reader.submit.side_effect=dashboard.BrokenProcessPool()
            self.assertEqual(dashboard.status_snapshot('',0,True,reader=reader)['runs'],[])
            local.assert_called_once_with('',0,True)
            dashboard.status_snapshot('city',1,False,reader=reader)
            local.assert_called_with('city',1,False)

    def test_overlapping_polls_and_fresh_next_read(self):
        entered, waiting = Event(), Event()

        class Poll(Future):
            def result(self):
                waiting.set()
                return super().result()

        def activity(*args):
            entered.set()
            self.assertTrue(waiting.wait(3))
            return dict(runs=[dict(id=1)])

        with patch.object(dashboard, 'Future', Poll), patch.object(dashboard.L,'connect',return_value=MagicMock()), \
             patch.object(dashboard.runs.run_costs,'opinion_progress',return_value=None), \
             patch.object(dashboard.runs,'activity',side_effect=activity) as read, ThreadPoolExecutor(2) as pool:
            first=pool.submit(dashboard.status_snapshot,'',0)
            self.assertTrue(entered.wait(3))
            second=pool.submit(dashboard.status_snapshot,'',0)
            a,b=first.result(),second.result()
            self.assertEqual(read.call_count,1)
            a['runs'][0]['message']='changed'
            self.assertNotIn('message',b['runs'][0])
            dashboard.status_snapshot('',0)
            self.assertEqual(read.call_count,2)

    def test_failed_poll_can_be_retried(self):
        with patch.object(dashboard.L,'connect',side_effect=ValueError('unavailable')) as connect:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'unavailable'):
                    dashboard.status_snapshot('',0)
            self.assertEqual(connect.call_count,2)
