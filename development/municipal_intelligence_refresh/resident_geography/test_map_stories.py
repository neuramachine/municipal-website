"""Edition-level map composition, including cases where no site is defensible."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from .map_stories import StoryIndex, compose, fingerprint
from .story_review import propose, reconcile


def shape(n):
    return dict(type='polygon', crs=2039, bounds=[n, n, n+1, n+1],
                wkts=[f'POLYGON(({n} {n},{n+1} {n},{n+1} {n+1},{n} {n+1},{n} {n}))'])


def site(name, *, orientation=False):
    return dict(site_id=name, object=name, name=name, sha=fingerprint(name),
                kind='plan', orientation_only=orientation)


class Stories(unittest.TestCase):
    def setUp(self):
        self.city = 'municipality-example'
        self.events = {e: dict(id=e, issue='work', record=r, heading=e, body='text', pages=[2],
                               source={'sha': fingerprint(e)}, display_date='2026')
                       for e, r in [('first', 'a'), ('second', 'b'), ('notice', None)]}
        self.answer = dict(city=self.city, id='where', issue='work', title='Where?', answer='Answer',
                           records=['a', 'b'], parts=[dict(refs=['first'])])
        records = [dict(id=e['record'], milestone=e['id'], issue='work', original_live=True, is_decision=True)
                   for e in self.events.values() if e['record']]
        self.timeline = dict(questions=[self.answer], events=self.events, records=records, menu_questions=[],
                             source_copies={fingerprint(e): 'copy-' + e for e in self.events},
                             issues=[dict(id='work', city=self.city, latest='notice', history_stages=['first', 'second'])])
        self.sites = {'a': [site('lot'), site('plan')], 'b': [site('lot')]}
        info = {r['id']: dict(source=dict(stage=r['milestone'], sha=fingerprint(r['milestone']), pages=[2]))
                for r in records}
        objects = {name: dict(geometry=shape(i)) for i, name in enumerate(['lot', 'plan', 'other'])}
        local = dict(near={'lot': {'plans': ['plan']}}, objects={'plan': dict(layer='plans', geometry=shape(1))},
                     labels={'plans': 'P'}, decisions={'a': dict(layers=['plans', 'unknown'])})
        self.geo = dict(city=self.city, local_map=local, features={}, questions=[], renters=[], sources={},
                        decision_places=dict(records=self.sites, objects=objects, record_info=info))
        self.scenario = dict(municipality_id=self.city, id='history', events=[dict(episode_id='a')],
                             reviewed_question_id='where')
        self.key = 'question:where'

    def index(self, versions=None):
        return StoryIndex(self.geo, self.timeline, versions)

    def stories(self):
        return self.index().compose([self.scenario], {})

    def review(self, *, agree=True, rule=False):
        index = self.index()
        packet = index.packet(self.key)
        initial = dict(key=self.key, city=self.city, revision=packet['revision'],
                       initial=dict(focus=['lot' if agree else 'plan'], context='plan' if agree else None, basis='reason'))
        judgment = dict(id=self.key, focus=['lot'], context='plan', reason='evidence', unable_to_judge=False,
                        sources=[dict(sha256=fingerprint(k)) for k in ('first', 'lot', 'plan')])
        return index, [initial], dict(items=[judgment]), dict(items=[judgment] if rule else [])

    def test_cited_membership_and_stages(self):
        # A menu relation to B cannot resolve two places in A.
        stories = self.stories()
        self.assertEqual(stories[self.key]['mode'], 'needs_review')
        self.assertEqual(stories['record:a']['places'], [['a', 'lot'], ['a', 'plan']])
        self.assertEqual(stories['record:a']['layers'], ['plans'])
        self.assertEqual(stories['stage:first']['places'], stories['record:a']['places'])
        self.assertEqual(stories['stage:notice']['mode'], 'overview')
        self.assertEqual(stories['project:work']['places'], [['a', 'lot'], ['b', 'lot']])
        self.answer['parts'].append(dict(kind='record_request', refs=['second']))
        self.assertEqual(self.stories()[self.key]['mode'], 'needs_review')
        self.answer['parts'].append(dict(refs=['second']))
        stories = self.stories()
        self.assertEqual(stories[self.key]['coverage'], [2, 2])
        self.assertEqual(stories['scenario:history']['mode'], 'needs_review')
        self.scenario['events'].append(dict(episode_id='b'))
        self.assertEqual(self.stories()['scenario:history'], stories[self.key])
        del self.scenario['reviewed_question_id']
        self.assertEqual(self.stories()['scenario:history'], dict(stories[self.key], members=['a', 'b']))

    def test_comparison_partial_and_overview(self):
        self.answer['parts'][0]['refs'].append('second')
        self.sites['a'] = [site('other')]
        self.assertEqual(self.stories()[self.key]['mode'], 'comparison')
        self.sites['a'] = [dict(site('other'), fallback=True), dict(site('plan'), object=None)]
        story = self.stories()[self.key]
        self.assertEqual((story['places'], story['coverage']), ([['b', 'lot']], [1, 2]))
        self.sites['b'] = []
        self.assertEqual(self.stories()[self.key], {'mode': 'overview'})

    def test_role_belongs_to_the_mention(self):
        self.sites['a'] = [site('other', orientation=True), site('lot'), dict(site('plan'), context_for='lot')]
        self.assertEqual(self.stories()[self.key]['places'], [['a', 'lot']])
        self.assertEqual(list(self.index().packet(self.key)['candidates']), ['lot'])
        self.sites['a'] = [site('lot', orientation=True)]
        self.assertEqual(self.stories()[self.key]['mode'], 'orientation')
        self.assertEqual(self.stories()[self.key]['layers'], [])
        self.assertEqual(self.stories()['record:b']['mode'], 'decision')

    def test_reviewed_scope_beats_an_incidental_budget_place(self):
        self.sites['a'] = [site('other')]
        self.answer['parts'][0]['refs'].append('second')
        info = self.geo['decision_places']['record_info']['a']
        info['finding'] = 'no_specific_site'
        self.assertEqual(self.stories()['record:a']['mode'], 'overview')
        self.assertEqual(self.stories()[self.key]['places'], [['b', 'lot']])
        self.assertEqual(self.stories()[self.key]['coverage'], [1, 2])
        info['finding'] = 'named_site_context'
        self.assertEqual(self.stories()['record:a']['mode'], 'orientation')
        self.assertEqual(self.stories()['record:a']['layers'], [])
        info['finding'] = 'evidence_gap'
        self.assertEqual(self.stories()['record:a']['mode'], 'needs_review')
        self.assertEqual(self.stories()[self.key]['coverage'], [1, 2])
        self.answer['parts'][0]['refs'].remove('second')
        self.assertEqual(self.stories()[self.key]['mode'], 'needs_review')
        self.assertEqual(self.sites['a'], [site('other')])

    def test_edition_boundary(self):
        self.scenario['municipality_id'] = self.answer['city'] = 'municipality-other'
        self.timeline['records'][0]['original_live'] = False
        stories = self.stories()
        for key in ('record:a', 'scenario:history', self.key):
            self.assertNotIn(key, stories)
        self.assertEqual(stories['stage:first']['mode'], 'needs_review')
        self.assertEqual(compose({}, {}, {}), {})
        with TemporaryDirectory() as td:
            target = Path(td) / 'example'
            target.mkdir()
            (target / 'map-stories.json').write_text(json.dumps(dict(city='elsewhere', reviews={})))
            with self.assertRaises(ValueError):
                compose(self.geo, self.timeline, {'topic_graph': {'scenarios': []}}, directory=Path(td))

    def test_source_pages_and_publisher_replacements(self):
        self.events['first']['source']['sha'] = 'replacement'
        self.assertEqual(self.stories()['record:a']['mode'], 'needs_review')
        versions = {fingerprint('first'): {'sha256': 'replacement'}}
        self.assertIn('a', self.index(versions).places)
        self.events['first']['pages'] = [3]
        self.assertNotIn('a', self.index(versions).places)

    def test_invalid_member_does_not_create_false_unique_site(self):
        geom = self.geo['decision_places']['objects']['plan']['geometry']
        for invalid in (dict(crs=4326), dict(wkts=[]), dict(bounds=[0, 0, float('nan'), 1])):
            geom.clear()
            geom.update(shape(1), **invalid)
            self.assertEqual(self.stories()['record:a']['mode'], 'needs_review')
            self.assertEqual(self.stories()[self.key]['mode'], 'needs_review')

    def test_reciprocal_maps_and_single_document_only(self):
        self.geo['features']['f'] = dict(id='f', kind='plan', geometry=shape(4))
        self.geo['questions'].append(dict(id='m', title='Where?', features=['f'], story_question='where'))
        self.assertEqual(self.stories()[self.key]['mode'], 'needs_review')
        self.geo['questions'][0]['title'] = 'Meeting point only'
        part = dict(refs=['notice'], map_question=dict(id='m'), sources=[dict(sha=fingerprint('notice'))])
        self.answer['parts'].append(part)
        story = self.stories()[self.key]
        self.assertEqual(story, dict(mode='map', id='m', background_title='Meeting point only'))
        self.assertEqual(self.stories()['stage:notice']['id'], 'm')
        part['sources'][0]['sha'] = 'another'
        self.assertEqual(self.stories()['stage:notice']['mode'], 'overview')
        self.geo['questions'][0]['features'].append('unknown')
        self.assertEqual(self.stories()[self.key]['mode'], 'needs_review')

    def test_multiple_published_maps_cannot_be_used_as_one_authoritative_map(self):
        self.answer['parts'] = []
        for n, name in enumerate(('north', 'south')):
            self.geo['features'][name] = dict(id=name, kind='plan', geometry=shape(n))
            self.geo['questions'].append(dict(id=name, title=name, features=[name], story_question='where'))
            self.answer['parts'].append(dict(refs=['notice'], map_question=dict(id=name),
                                             sources=[dict(sha=fingerprint('notice'))]))
        stories = self.stories()
        self.assertEqual(stories[self.key]['mode'], 'needs_review')
        self.assertEqual(stories['stage:notice']['mode'], 'needs_review')

    def test_only_unique_registered_gis_export_locates_a_supporting_document(self):
        event = self.events['notice']
        event['source_title'] = 'Survey'
        self.timeline['source_copies'] = {fingerprint('notice'): 'copy'}
        def receipt(site_id):
            return dict(sha256=fingerprint('notice'), document_id='copy', provenance={
                'kind': 'publisher_structured_data', 'replaces_sha256': fingerprint(site_id)})
        versions = {fingerprint('plan'): receipt('plan')}
        def stage():
            return self.index(versions).compose([], {})['stage:notice']
        self.assertEqual(stage()['places'], [['a', 'plan']])
        self.assertEqual(stage()['source_stage'], 'notice')
        self.assertTrue(stage()['orientation'])
        self.assertEqual(stage()['sources'][0]['sha'], event['source']['sha'])
        versions[fingerprint('plan')]['provenance']['kind'] = 'publisher_text_excerpt'
        self.assertEqual(stage()['mode'], 'overview')
        versions[fingerprint('plan')] = receipt('plan')
        versions[fingerprint('lot')] = receipt('lot')
        self.assertEqual(stage()['mode'], 'overview')
        self.timeline['source_copies'].clear()
        self.assertEqual(stage()['mode'], 'overview')

    def test_menu_and_renter_background(self):
        self.geo['features']['f'] = dict(id='f', kind='plan', geometry=shape(4))
        self.geo['questions'].append(dict(id='m', title='Transport', features=['f']))
        self.geo['renters'].append(dict(id='rent', related=[]))
        self.timeline['menu_questions'] = [dict(city=self.city, id='rent', kind='renter-question'),
            dict(city=self.city, id='where', kind='question', detail={'awaiting_source_review': True})]
        self.assertEqual(self.stories()['renter-question:rent']['mode'], 'overview')
        self.geo['renters'][0]['related'].append('m')
        self.assertEqual(self.stories()['renter-question:rent']['id'], 'm')
        self.sites['a'] = [site('lot')]
        self.assertEqual(self.stories()[self.key]['mode'], 'needs_review')
        self.assertEqual(self.stories()['scenario:history']['mode'], 'needs_review')

    def test_withdrawn_source_blocks_a_previously_reviewed_map(self):
        _, accepted = reconcile(*self.review())
        review = accepted['reviews'][self.key]
        self.assertEqual(self.index().reviewed(self.key, review)['mode'], 'reviewed')
        del self.timeline['source_copies'][fingerprint('first')]
        self.assertEqual(self.index().reviewed(self.key, review)['mode'], 'needs_review')

    def test_revision_geometry_background_and_choice_must_match(self):
        args = self.review()
        index = args[0]
        _, accepted = reconcile(*args)
        review = accepted['reviews'][self.key]
        def mode(value):
            return index.reviewed(self.key, value)['mode']
        self.assertEqual(mode(review), 'reviewed')
        self.assertEqual(mode(dict(review, focus=['plan'], context=None)), 'needs_review')
        self.assertEqual(mode(dict(review, independent=None)), 'needs_review')
        self.geo['local_map']['objects']['plan']['geometry'] = shape(7)
        self.assertEqual(mode(review), 'needs_review')
        self.geo['local_map']['objects']['plan']['geometry'] = shape(1)
        self.geo['local_map']['near']['lot'] = {}
        self.assertEqual(mode(review), 'needs_review')
        self.geo['local_map']['near']['lot'] = {'plans': ['plan']}
        self.answer['answer'] += ' updated'
        self.assertEqual(mode(review), 'needs_review')
        self.answer['answer'] = 'Answer'
        self.geo['decision_places']['objects']['lot']['geometry'] = shape(8)
        self.assertEqual(mode(review), 'needs_review')

    def test_disagreement_and_missing_evidence(self):
        result, accepted = reconcile(*self.review(agree=False))
        self.assertEqual(result[self.key]['result'], 'validation_incomplete')
        self.assertEqual(accepted['reviews'], {})
        args = self.review(agree=False, rule=True)
        result, accepted = reconcile(*args)
        self.assertEqual(result[self.key]['result'], 'corrected')
        self.assertIn('adjudication', accepted['reviews'][self.key])
        args[2]['items'][0]['sources'].pop()
        self.assertEqual(reconcile(*args)[1]['reviews'], {})
        with self.assertRaises(ValueError):
            reconcile(*self.review(rule=True))
        args = self.review(agree=False, rule=True)
        args[3]['items'][0]['unable_to_judge'] = True
        self.assertEqual(reconcile(*args)[0][self.key]['result'], 'unable_to_judge')

    def test_proposals_are_only_candidate_indices(self):
        packet = self.index().packet(self.key)
        for selection in ([0], [3], [1, 1], [True]):
            response = dict(done=True, done_reason='stop', message={'content': json.dumps(
                dict(focus=selection, context=0, basis='example'))})
            with patch(__package__ + '.story_review.local', return_value=response), self.assertRaises(ValueError):
                propose(packet, 1)
