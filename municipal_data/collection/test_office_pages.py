"""Exercise Office page delivery with a disposable print and simulated inspection requests."""
import base64
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

import ledger as L
import pymupdf
import office_pages as office
import review_source
from batch_candidate import agent, agent_source, evidence, worker_result
from batch_candidate.test_agent import submit, packet


class OfficePages(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        self.path=root/'sample.docx'
        self.path.write_bytes(b'fixture')
        self.item=dict(sha=L.digest(self.path),path=str(self.path))
        self.enterContext(patch.object(L,'DATA',root))
        self.enterContext(office.session())
        self.convert=self.enterContext(patch.object(office.subprocess,'run',side_effect=self.convert_print))
        self.pages=27

    def convert_print(self,command,**kwargs):
        folder=Path(command[-1])
        pdf=folder/'source.pdf'
        with pymupdf.open() as doc:
            for n in range(self.pages):
                doc.new_page(width=160,height=120).insert_text((20,25),f'Page {n+1}')
            doc.save(pdf)
        with patch.object(review_source,'printable',return_value=pdf):
            manifest=office.print_original(self.path,'.docx',self.item['sha'],folder)
        return office.subprocess.CompletedProcess(command,0,stdout=L.encode(manifest).encode())

    def packet(self):
        p=packet('Example publisher')
        p.update(workspace_version=agent_source.WORKSPACE_VERSION,information_dates=6,
                 review_format=2,date_review=2,scope_years=[2024],require_year=True,meeting_index=[])
        p.update(format='.docx',focused_review=1,unit_delivery=1,images=office.prepare(self.item,'.docx'))
        p['coverage']['pages']=self.pages
        return p

    def test_readers_cover_every_printed_page_even_with_a_single_text_unit(self):
        p=self.packet()
        with patch.object(evidence,'_render_source',return_value=self.item),office.session():
            for role in agent.C.READS:
                s=agent_source.Source(p,role=role)
                groups={}
                seen=[]
                while len(seen)<self.pages:
                    step,_=agent.read_role(s,role,None,groups,[],False)
                    request=step[2]
                    body=worker_result.rendered(p,request)
                    parts=body['input'][-1]['content']
                    start=len(seen)
                    for j,part in enumerate(parts):
                        if part['type']=='input_image':
                            key=parts[j-1]['text']
                            seen.append(key)
                            raw=base64.b64decode(part['image_url'].split(',')[1],validate=True)
                            self.assertEqual(L.sha(raw),p['images'][key]['office_sha256'])
                    self.assertTrue(0<len(seen)-start<=agent_source.MAX_VIEWS)
                    self.assertEqual(len(s.missing(seen)),self.pages-len(seen))
                    groups[step[0]]={role:submit(inspect=['coverage.next'])}
                self.assertEqual(seen,[f'p{n}.image' for n in range(1,self.pages+1)])
                self.assertFalse(json.loads(request['input'][0]['content'][0]['text'])['missing_coverage'])
            count,image=office.preview(self.item,'.docx',25)
            self.assertEqual(count,self.pages)
            self.assertEqual(L.sha(base64.b64decode(image)),p['images']['p25.image']['office_sha256'])
            self.assertEqual(self.convert.call_count,1)

    def test_fail_closed_on_changed_receipts_pages_or_original(self):
        p=self.packet()
        images=p['images']
        view={'p25.image':images['p25.image']}
        with self.assertRaisesRegex(ValueError,'group'):
            office.materialize(self.item,p,images)
        with self.assertRaisesRegex(ValueError,'rendering changed'):
            office.materialize(self.item,p,{'p25.image':images['p1.image']})
        with self.assertRaisesRegex(ValueError,'Invalid page'):
            office.preview(self.item,'.docx',self.pages+1)
        images['p26.image']['page']=25
        with self.assertRaisesRegex(ValueError,'pagination'):
            office.materialize(self.item,p,view)
        images['p26.image']['page']=26
        with office.printed(self.item,'.docx') as (folder,_):
            (folder/'25.jpg').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'changed during inspection'):
            office.materialize(self.item,p,view)
        self.path.write_bytes(b'changed source')
        with self.assertRaisesRegex(ValueError,'Original missing or changed'):
            office.prepare(self.item,'.docx')

    def test_short_print_preserves_prior_inline_receipts(self):
        self.pages=2
        images=self.packet()['images']
        self.assertEqual(office.preview(self.item,'.docx',2),(2,images['p2.image']))
        self.assertTrue(all(isinstance(v,str) for v in images.values()))
