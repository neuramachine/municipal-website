"""Offline controls for the acceptance rules. No requests, models or account state."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import Mock,patch
from hashlib import sha256

import catalogue
import pages
import publishers
from summary import judge


class Verification(unittest.TestCase):
    def test_complete_execution_is_not_acceptance(self):
        ids=[('phone','navigation')]
        row=dict(profile='phone',id='navigation',status='PASS')
        self.assertEqual(judge([row],ids)['status'],'PASS')
        for rows in ([],[row,row],[dict(row,status='INCOMPLETE')],[dict(row,status='REVIEW')],
                     [dict(row,profile='desktop')],[dict(row,status='FAIL')]):
            self.assertNotEqual(judge(rows,ids)['status'],'PASS')

    def test_optional_and_required_project(self):
        issues={'one':{'city':'town'},'other':{'city':'elsewhere'}}
        records={'case':{'issue':'one'},'outside':{'issue':'other'}}
        q={'city':'town','issue':None,'records':['case']}
        self.assertFalse(catalogue.issue_errors(q,records,issues))
        self.assertFalse(catalogue.issue_errors(dict(q,records=[]),records,issues))
        self.assertTrue(catalogue.issue_errors(q,records,issues,True))
        self.assertFalse(catalogue.issue_errors(dict(q,issue='one'),records,issues,True))
        for invalid in [dict(q,records=['outside']),dict(q,issue='other'),dict(q,records=['missing'])]:
            self.assertTrue(catalogue.issue_errors(invalid,records,issues))

    def test_every_physical_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            a,b='a'*64,'b'*64
            (root/'input.json').write_text(json.dumps([dict(source=dict(sha=a),pages=[2,3]),
                dict(document_sha256=b,physical_pages=[9,10],primary_page=9)]))
            expected={(a,2),(a,3),(b,9),(b,10)}
            self.assertTrue(expected.issubset(pages.references(root)))

    def test_answer_and_page_changes(self):
        s=dict(doc='copy',page=2,hash='digest')
        a=dict(q='How many?',state='answered',answers=['4'],statements=[{'reference':1}],
               sources=[s,dict(s,page=3)],nav=[['view','/record#p']])
        ref=dict(a,status='answered')
        self.assertTrue(all(catalogue.compare(a,ref).values()))
        for field,value in [('q','Why?'),('answers',['5']),('sources',[s]),('sources',[dict(s,hash='different'),s]),
                            ('statements',[]),('state','insufficient_evidence'),('nav',[['view','/record#other']])]:
            self.assertFalse(all(catalogue.compare(dict(a,**{field:value}),ref).values()))
        negative=dict(a,state='insufficient_evidence',answers=[],sources=[],statements=[],nav=[])
        self.assertTrue(all(catalogue.compare(negative,dict(negative,status=negative['state'])).values()))

    def test_outbound_boundaries(self):
        allowed={'publisher.example'}
        self.assertTrue(publishers.safe('https://publisher.example/report',allowed))
        for url in ('http://publisher.example','https://127.0.0.1/','https://another.example',
                    'https://publisher.example/?token=value','https://publisher.example/admin',
                    'https://user@publisher.example/','https://publisher.example:8000/'):
            self.assertFalse(publishers.safe(url,allowed))

    def test_no_retry_and_no_digest_substitution(self):
        url='https://publisher.example/report'
        raw=b'%PDF-1.5 body'
        pin=dict(sha256=sha256(raw).hexdigest(),mime='application/pdf',redirects=[])
        with patch.object(publishers,'build_opener') as mock:
            r=mock.return_value.open.return_value
            r.headers.get_content_type.return_value=pin['mime']
            r.getcode.return_value=200
            r.read.return_value=raw
            pace=Mock()
            self.assertEqual(publishers.inspect(url,[pin],None,pace)['status'],'PASS')
            pace.assert_called_once()
            r.read.return_value=b'%PDF-1.5 different'
            self.assertNotEqual(publishers.inspect(url,[pin],None,pace)['status'],'PASS')
            r.getcode.return_value=429
            self.assertEqual(publishers.inspect(url,[pin],None,pace)['status'],'BLOCKED')
            self.assertEqual(mock.return_value.open.call_count,3)

    def test_fragments_keep_placements(self):
        with tempfile.TemporaryDirectory() as tmp:
            site=Path(tmp)
            (site/'resident').mkdir()
            (site/'resident/timeline.json').write_text(json.dumps(
                [{'service_link':{'url':'https://publisher.example/form#'+k}} for k in ('a','b')]))
            registry=site/'development/municipal_website/deployment/macos'
            registry.mkdir(parents=True)
            (registry/'action-destinations.json').write_text('{}')
            places,_,_=publishers.inventory(site)
            self.assertEqual(list(places),['https://publisher.example/form'])
            self.assertEqual([x[2] for x in next(iter(places.values()))],['a','b'])


if __name__=='__main__':
    unittest.main()
