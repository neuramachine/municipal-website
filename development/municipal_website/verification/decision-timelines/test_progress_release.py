import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from development.municipal_intelligence_refresh.katzrin_narratives import prepare
from development.municipal_intelligence_refresh.progress_expansion import preview, release_check


WEBSITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(WEBSITE.parent))
sys.path.insert(0, str(WEBSITE))

SHARED_STORY = 'progress:school'
SHARED_RECORDS = ['classrooms', 'bank-account']
OTHER_STORY = 'progress:housing'


class ProgressReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'candidate.sqlite3'
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE issues (id, city, title, gap, why);
            CREATE TABLE questions (id, issue, city, title);
            CREATE TABLE milestones (id, record);
            CREATE TABLE records (id, issue, milestone, is_decision, original_live);
            CREATE TABLE published_preview_stories (issue, lead_question, summary);
            CREATE TABLE published_preview_histories (issue, stages_json);
            CREATE TABLE research_results (name, sha256);

            INSERT INTO issues VALUES
                ('school','city','School','Gap','Why'),
                ('capacity','city','Capacity','Gap','Why'),
                ('housing','city','Housing','Gap','Why'),
                ('other','other-city','Other','Gap','Why');
            INSERT INTO questions VALUES
                ('school-lead','school','city','School question'),
                ('housing-lead','housing','city','Housing question');
            INSERT INTO milestones VALUES
                ('school:account','bank-account'), ('capacity:classrooms','classrooms'),
                ('housing:vote','housing-vote'), ('other:vote','foreign-vote');
            INSERT INTO records VALUES
                ('bank-account','school','school:account',1,1),
                ('classrooms','capacity','capacity:classrooms',1,1),
                ('housing-vote','housing','housing:vote',1,1),
                ('foreign-vote','other','other:vote',1,1);
            INSERT INTO published_preview_stories VALUES
                ('school','school-lead','School summary'), ('housing','housing-lead','Housing summary');
            INSERT INTO published_preview_histories VALUES
                ('school','["capacity:classrooms","school:account"]'), ('housing','["housing:vote"]');
        """)
        self.episodes = {
            record: dict(id=record, municipality_id='other-city' if record == 'foreign-vote' else 'city',
                         date='2026-01-01', date_role='meeting', claim_ids=[], evidence_ids=[], summary=record)
            for record in (*SHARED_RECORDS, 'housing-vote', 'foreign-vote')
        }

    def render(self):
        payload = {
            'episodes': list(self.episodes.values()),
            'topic_graph': {'assignments': [], 'scenarios': []},
            'hebrew_presentation': {'stories': {}},
            'context_research': {'cases': {}, 'case_routes': {}},
            'item_source_passages': {'views': {
                f'record:{record}': {'text_he': record, 'passages': []} for record in self.episodes
            }},
        }
        preview.add_published_stories(self.db, payload, self.episodes)
        return payload

    def test_same_city_decision_can_appear_in_another_topics_story(self):
        expected = release_check.expected_local_stories(self.path)
        self.assertEqual(expected, {SHARED_STORY: SHARED_RECORDS, OTHER_STORY: ['housing-vote']})
        release_check.check_presentation(expected, self.render())

    def test_unresolved_story_is_blocked_before_release_but_does_not_break_the_collection(self):
        for bad_stage in ('missing:stage', 'other:vote'):
            with self.subTest(stage=bad_stage):
                with self.db:
                    self.db.execute("UPDATE published_preview_histories SET stages_json=? WHERE issue='school'",
                                    (json.dumps(['school:account', bad_stage]),))
                with self.assertRaisesRegex(ValueError, bad_stage):
                    release_check.expected_local_stories(self.path)
                with self.assertLogs(preview.__name__, 'WARNING') as log:
                    payload = self.render()
                self.assertIn(bad_stage, log.output[0])
                self.assertNotIn(SHARED_STORY, payload['context_research']['cases'])
                release_check.check_presentation({OTHER_STORY: ['housing-vote']}, payload)

    def test_response_check_detects_a_missing_story_and_reordered_decisions(self):
        expected = release_check.expected_local_stories(self.path)
        payload = self.render()
        stories = payload['topic_graph']['scenarios']
        school = next(story for story in stories if story['research_case_id'] == SHARED_STORY)
        school['events'].reverse()
        with self.assertRaisesRegex(ValueError, 'different decision list'):
            release_check.check_presentation(expected, payload)
        stories.remove(school)
        with self.assertRaisesRegex(ValueError, 'Missing:.*progress:school'):
            release_check.check_presentation(expected, payload)

    def test_invalid_candidate_leaves_the_previous_database_attached(self):
        spec = importlib.util.spec_from_file_location('attach_local_data', WEBSITE.parents[1] / 'attach-local-data.py')
        attach = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(attach)
        target = self.path.with_name('pilot.sqlite3')
        previous = target.parent / '.local' / 'previous.sqlite3'
        previous.parent.mkdir()
        previous.touch()
        target.symlink_to(previous)
        with self.db:
            self.db.execute("DELETE FROM published_preview_histories WHERE issue='school'")
        with patch.object(prepare, 'prepare', side_effect=shutil.copyfile):
            with self.assertRaisesRegex(ValueError, 'Story school is missing'):
                attach.attach_progress(self.path, target)
        self.assertEqual(target.resolve(), previous.resolve())
