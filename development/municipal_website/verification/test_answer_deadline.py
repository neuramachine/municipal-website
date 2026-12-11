from threading import Lock
import unittest
from unittest.mock import patch

import answer_deadline
import local_answers


class AnswerDeadlineTests(unittest.TestCase):
    def test_model_and_retrieval_share_one_budget(self):
        with patch.object(answer_deadline, 'monotonic', side_effect=[10, 15, 20, 24]):
            with answer_deadline.budget():
                self.assertEqual(answer_deadline.remaining(25), 9)
                self.assertEqual(answer_deadline.remaining(120), 4)
                with self.assertRaises(TimeoutError):
                    answer_deadline.remaining(25)
        self.assertEqual(answer_deadline.remaining(120), 120)

    def test_waiting_for_a_retrieval_lock_does_not_hang(self):
        lock = Lock()
        with lock, patch.object(answer_deadline, 'ANSWER_SECONDS', 0.01), answer_deadline.budget():
            with self.assertRaises(TimeoutError), answer_deadline.locked(lock):
                self.fail('The deadline must prevent acquiring the held lock')

    def test_generation_timeout_retains_retrieved_sources_and_releases_slot(self):
        hits = [{'title': 'Reviewed source', 'body': 'Source text'}]
        snapshot = (None, {'city': 'City'}, None, {})
        with (patch.object(local_answers.search_index, 'snapshot', return_value=snapshot),
              patch.object(local_answers.search_index, 'retrieve', return_value=(hits, [])),
              patch.object(local_answers, 'passage_evidence', return_value=[]),
              patch.object(local_answers, 'lease', return_value=30),
              patch.object(local_answers.answer_prompt, 'answer', side_effect=TimeoutError)):
            for _ in range(2):
                result = local_answers.ask('כמה תושבים?', 'city', '')
                self.assertEqual(result['status'], 'timed_out')
                self.assertEqual(result['results'], hits)
                self.assertEqual(result['statements'], [])

    def test_retrieval_timeout_returns_retryable_status(self):
        with patch.object(local_answers.search_index, 'snapshot', side_effect=TimeoutError):
            result = local_answers.ask('Population?', 'city', '')
        self.assertEqual(result['status'], 'timed_out')
        self.assertEqual(result['results'], [])
