"""A published service address is neither an entrance nor a physical project site."""
from copy import deepcopy
from unittest import TestCase

from .map_stories import fingerprint
from . import test_map_stories as fixtures


class AddressStories(TestCase):
    def setUp(self):
        self.case = fixtures.Stories()
        self.case.setUp()
        document = fingerprint('first')
        self.case.answer['parts'][0]['sources'] = [dict(sha=document, title='Directory')]
        site = dict(id='address-1', address='Example 2', name='Service', x=250000, y=735000,
                    source=fingerprint('address'), document=document)
        self.review = dict(result='confirmed', independent=True, addresses=[site],
                           revision=fingerprint([self.case.answer, [site]]))

    def story(self, review):
        key = self.case.key
        return self.case.index().compose([], {key: review})[key]

    def test_review_applies_to_this_answer_and_this_point_only(self):
        story = self.story(self.review)
        self.assertEqual(story['mode'], 'orientation')
        self.assertEqual(story['places'], [['', 'address-1']])
        self.assertEqual(story['address_sites']['address-1']['geometry']['wkts'], ['POINT(250000 735000)'])
        self.assertEqual([s['sha'] for s in story['sources']], [fingerprint('first')])
        self.assertEqual(self.story({**self.review, 'independent': False}), {'mode': 'needs_review'})
        altered = deepcopy(self.review)
        altered['addresses'][0]['x'] += 1
        self.assertEqual(self.story(altered), {'mode': 'needs_review'})
        self.case.answer['answer'] += ' updated'
        self.assertEqual(self.story(self.review), {'mode': 'needs_review'})

    def test_missing_or_unrelated_copy_withholds_all_markers(self):
        for key, value in [('document', fingerprint('second')), ('source', ''), ('address', '')]:
            broken = deepcopy(self.review)
            broken['addresses'].append({**broken['addresses'][0], 'id': 'address-2', key: value})
            broken['revision'] = fingerprint([self.case.answer, broken['addresses']])
            self.assertEqual(self.story(broken), {'mode': 'needs_review'})
        del self.case.timeline['source_copies'][fingerprint('first')]
        self.assertEqual(self.story(self.review), {'mode': 'needs_review'})
