"""Offline admission and retry contracts. No model, production DB or external traffic."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import time
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

WEB = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WEB), str(WEB/'deployment/macos')]
import accounts
import answer_deadline as deadlines
import gateway
import membership


class AdmissionTests(TestCase):
    def test_fifo_and_backpressure(self):
        slots = deadlines.AnswerQueue(1)
        order = []

        def worker(index):
            with deadlines.budget():
                self.assertTrue(slots.acquire())
                try:
                    order.append(index)
                    return index
                finally:
                    slots.release()

        waiting = Event()
        wait = slots.condition.wait

        def observe_wait(timeout):
            waiting.set()
            return wait(timeout)

        with (ThreadPoolExecutor(max_workers=2) as pool,
              patch.object(slots.condition, 'wait', side_effect=observe_wait)):
            self.assertTrue(slots.acquire())
            futures = []
            try:
                for position in (1, 2):
                    waiting.clear()
                    futures.append(pool.submit(worker, position))
                    self.assertTrue(waiting.wait(2))
                self.assertFalse(slots.acquire())
                self.assertEqual(order, [])
            finally:
                slots.release()
            self.assertEqual([f.result(timeout=2) for f in futures], [1, 2])
        self.assertEqual(order, [1, 2])
        self.assertEqual(slots.active, 0)
        with self.assertRaises(ValueError):
            slots.release()

    def test_timeout_removes_waiter_and_keeps_original_budget(self):
        slots = deadlines.AnswerQueue(1)
        self.assertTrue(slots.acquire())
        with patch.object(deadlines, 'ANSWER_SECONDS', 0.02), deadlines.budget():
            with self.assertRaises(TimeoutError):
                slots.acquire()
            slots.release()
            self.assertFalse(slots.pending)
            # Even an available worker cannot reset an expired caller's deadline.
            with self.assertRaises(TimeoutError):
                slots.acquire()
        self.assertTrue(slots.acquire())
        slots.release()

    def test_configured_capacity(self):
        slots = deadlines.AnswerQueue(2, waiting=0)
        self.assertEqual([slots.acquire() for _ in range(3)], [True, True, False])
        slots.release()
        slots.release()


class ReceiptTests(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.server = self.enterContext(gateway.Gateway(('127.0.0.1', 0), 1,
                                        {'anonymous': True, 'hostname': 'example.test'}, {}, {}))
        self.store = self.server.accounts = accounts.Accounts(directory, email_only=True)
        self.ticket = self.new_guest()
        self.request_id = str(uuid4())

    def new_guest(self):
        with closing(self.store.db()) as db, db:
            return membership.key_for(db, '', False, int(time()))[1]

    def reserve(self, body=b'question', ticket=None, origin='https://example.test'):
        headers = {'X-Reader-Search': self.request_id,
                   'Cookie': 'municipal_sid_meter=' + (ticket or self.ticket)}
        return self.server.reserve_search(headers, origin, body)

    def usage(self):
        with closing(self.store.db()) as db:
            return tuple(db.execute('SELECT count(*),count(pending_until) FROM usage').fetchone())

    def test_lost_response_and_last_credit(self):
        with patch.dict(membership.LIMITS['ai_search'], guest=1):
            reservation = self.reserve()
            self.assertEqual(self.reserve()[0].replay, b'')
            self.assertEqual(self.usage(), (1, 1))
            self.server.settle_search(*reservation, b'answer')
            self.assertEqual(self.reserve()[0].replay, b'answer')
            self.assertEqual(self.reserve(b'another')[0].denial, (401, 'sign_in'))
            self.assertEqual(self.usage(), (1, 0))
            with patch('gateway.monotonic', return_value=float('inf')):
                self.assertEqual(self.reserve()[0].denial, (401, 'sign_in'))

    def test_session_scope_and_revocation(self):
        self.server.settle_search(*self.reserve(), b'answer')
        for options in ({'body': b'different'}, {'ticket': self.new_guest()},
                        {'origin': 'https://other.example.test'}):
            reservation, key = self.reserve(**options)
            self.assertIsNone(reservation.replay)
            self.assertIsNotNone(reservation.row)
            self.server.settle_search(reservation, key)
        self.assertEqual(self.usage(), (1, 0))
        with closing(self.store.db()) as db, db:
            db.execute('DELETE FROM search_keys')
        self.assertEqual(self.reserve()[0].denial, (401, 'sign_in'))

    def test_failed_attempt_leaves_retry_available(self):
        self.server.settle_search(*self.reserve())
        self.assertEqual(self.usage(), (0, 0))
        self.server.settle_search(*self.reserve(), b'answer')
        self.assertEqual(self.usage(), (1, 0))
