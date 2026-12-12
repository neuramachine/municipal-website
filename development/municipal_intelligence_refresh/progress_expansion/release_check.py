"""Check saved local story histories and compare them with the served collection."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from urllib.request import Request, urlopen


DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / 'progress_pilot/pilot.sqlite3'


def expected_local_stories(database):
    """Read the exact ordered decision lists from a candidate database."""
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='published_preview_stories'"
        ).fetchone():
            return {}
        # Milestone IDs are stable even when another topic owns a shared decision.
        decisions = {
            stage: (record, city)
            for stage, record, city in db.execute("""
                SELECT m.id, r.id, i.city FROM milestones m
                JOIN records r ON r.id=m.record AND r.milestone=m.id
                JOIN issues i ON i.id=r.issue
                WHERE r.is_decision=1 AND r.original_live=1
            """)
        }
        stories = {}
        for issue, city, history, lead in db.execute("""
            SELECT s.issue, i.city, h.stages_json, q.id
            FROM published_preview_stories s
            LEFT JOIN issues i ON i.id=s.issue
            LEFT JOIN published_preview_histories h ON h.issue=s.issue
            LEFT JOIN questions q ON q.id=s.lead_question AND q.issue=s.issue AND q.city=i.city
            ORDER BY s.issue
        """):
            if city is None or history is None or lead is None:
                raise ValueError(f'Story {issue} is missing its issue, history, or lead question')
            try:
                stages = json.loads(history)
            except json.JSONDecodeError as exc:
                raise ValueError(f'Story {issue} has invalid history JSON') from exc
            if (not isinstance(stages, list) or not stages
                or any(not isinstance(stage, str) or not stage for stage in stages)
                or len(set(stages)) != len(stages)):
                raise ValueError(f'Story {issue} needs a nonempty list of distinct milestone IDs')
            records = []
            for stage in stages:
                decision = decisions.get(stage)
                if decision is None or decision[1] != city:
                    raise ValueError(f'Story {issue} milestone {stage} has no live decision in {city}')
                records.append(decision[0])
            stories[f'progress:{issue}'] = records
    return stories


def check_presentation(expected, payload):
    rendered = {}
    episode_ids = {record['id'] for record in payload['episodes']}
    cases = payload['context_research']['cases']
    for story in payload['topic_graph']['scenarios']:
        key = story.get('research_case_id') or ''
        if not key.startswith('progress:'):
            continue
        if key in rendered:
            raise ValueError(f'Story {key} appeared twice in the served collection')
        rendered[key] = [event['episode_id'] for event in story['events']]
    if rendered.keys() != expected.keys():
        missing = sorted(expected.keys() - rendered.keys())
        unexpected = sorted(rendered.keys() - expected.keys())
        raise ValueError(f'Served story membership differs. Missing: {missing}. Unexpected: {unexpected}')
    for key, records in expected.items():
        if rendered[key] != records or cases.get(key, {}).get('member_ids') != records:
            raise ValueError(f'Story {key} has a different decision list in the served collection')
        if any(record not in episode_ids for record in records):
            raise ValueError(f'Story {key} points to a decision missing from the served collection')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=DEFAULT_DATABASE, help='Candidate progress SQLite file')
    parser.add_argument('--origin', help='Also compare the website running at this origin with the candidate')
    args = parser.parse_args()
    expected = expected_local_stories(args.database)
    print(f'Checked {len(expected)} saved local stories and {sum(map(len, expected.values()))} decision references')
    if args.origin:
        origin = args.origin.rstrip('/')
        query = '?research=1&progress_preview=1'
        request = Request(origin + '/api/presentation' + query,
                          headers={'Referer': origin + '/municipalities/ask' + query})
        with urlopen(request, timeout=30) as response:
            check_presentation(expected, json.load(response))
        print(f'All checked stories and decisions rendered at {origin}')


if __name__ == '__main__':
    main()
