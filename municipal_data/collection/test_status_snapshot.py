"""Concurrent readers share a calculation without reusing stale controls."""
from concurrent.futures import ThreadPoolExecutor, Future
from threading import Event
from unittest import TestCase
from unittest.mock import patch, MagicMock
import dashboard


class StatusSnapshot(TestCase):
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
