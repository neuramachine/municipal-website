"""Offline tests for the extraction process boundary."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import ledger as L
import process
import pymupdf


class ExtractionWorker(unittest.TestCase):
    def test_library_output_never_enters_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'original.pdf'
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((40,40),'Municipal minutes')
                pdf.new_page()
                pdf.save(path)
            command = [sys.executable, '-B', '-c', """
import os, runpy, sys, process, document_investigation
original = document_investigation.pdf_text
def noisy(*args):
    print('Python diagnostic',flush=True)
    os.write(1,b'{"unexpected":"native diagnostic"}\\n')
    return original(*args)
document_investigation.pdf_text = noisy
sys.argv[0]=process.__file__
runpy.run_path(process.__file__,run_name='__main__')
""", str(path), 'application/pdf', '[]']
            child = subprocess.run(command, cwd=L.HERE, capture_output=True, check=True)
            self.assertIn(b'Python diagnostic',child.stderr)
            self.assertIn(b'native diagnostic',child.stderr)
            packet = process.extraction_result(child.stdout,L.digest(path),[])
            self.assertEqual(packet['empty'],[2])
            self.assertIn('Municipal minutes',packet['sections']['1'])
            self.assertEqual(child.stdout,L.encode(packet).encode())

    def test_invalid_output_never_saved(self):
        doc = dict(sha256='abc',media='application/pdf',extension='.pdf',
                   sections={'1':'text'},empty=[],ocr=[],locators={})
        invalid = [b'', b'warning\n{}', b'{"partial":', b'{"value":}', b'{\xff}', b'[]', b'{}{}']
        invalid.extend(L.encode(dict(doc,**changes)).encode() for changes in [
            dict(sha256='changed'), dict(sections={}), dict(sections={'2':'text'}),
            dict(sections={'1':1}), dict(empty=[1]), dict(ocr=[1]), dict(locators=None)])
        with patch.object(process.subprocess,'Popen') as spawn, patch.object(L,'save_bytes') as save:
            child = spawn.return_value.__enter__.return_value
            child.returncode=0
            for data in invalid:
                child.communicate.return_value=(data,b'')
                with self.subTest(data=data), self.assertRaises(ValueError):
                    process.extract_candidate(dict(sha='abc',media='application/pdf'),Path('unused'),[])
            save.assert_not_called()

    def test_non_pdf_unicode_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(L,'STATE',Path(tmp)):
            path=Path(tmp)/'source.txt'
            path.write_text('פרוטוקול\n{"text":"embedded JSON"}')
            item=dict(media='text/plain',sha=L.digest(path))
            saved,doc=process.extract_candidate(item,path,[])
            self.assertEqual(doc['sections'],{'1':path.read_text()})
            self.assertEqual(process.candidate(dict(item,extraction=str(saved))),doc)
