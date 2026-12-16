import base64
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from identity import verify_attestation
from run_p0 import IDS, verdict, main
from types import SimpleNamespace
import contextlib
import io


class Integrity(unittest.TestCase):
    def test_every_requirement_mandatory(self):
        rows=[dict(id=k,status='PASS') for k in IDS]
        self.assertEqual(set(verdict(rows).values()),{'PASS'})
        for row in rows:
            for status in ('FAIL','BLOCKED','INCOMPLETE','unexpected'):
                row['status']=status
                self.assertNotEqual(verdict(rows)[row['id'].split('.')[0]],'PASS')
            row['status']='PASS'
        for broken in (rows[1:],rows+rows[:1]):
            with self.assertRaises(ValueError):
                verdict(broken)

    def test_candidate_drift_stops_before_service(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder/'release.json').write_text('{}')
        args=SimpleNamespace(output=folder/'results',candidate=folder,sha256='0'*64)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertNotEqual(main(args),0)
        result=json.loads((args.output/'results.json').read_text())
        self.assertEqual(result['tests']['G1.bytes'],'FAIL')
        self.assertEqual(result['tests']['G1.service'],'INCOMPLETE')
        self.assertEqual(result['decision'],'NO-GO')
        self.assertTrue(all(result['cleanup'].values()))

    def test_signed_installation(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        key=Path(tmp)/'signer'
        pub=Path(tmp)/'trusted'
        subprocess.run(['openssl','genrsa','-out',str(key),'2048'],capture_output=True,check=True)
        subprocess.run(['openssl','rsa','-in',str(key),'-pubout','-out',str(pub)],capture_output=True,check=True)
        receipt=dict(commit='c',snapshot='s',models={'x':'abc'},manifest_sha256='manifest')
        inventory=dict(**receipt,inventory_sha256='hash',hosts={'qa.test':'s','app.qa.test':'s'})
        def sign(**change):
            fields=dict(**inventory,receipt=receipt,issued=5000,receipt_time=4990,
                        scope_approved=True,ready=True,preview_only=False)
            fields.update(change)
            raw=json.dumps(fields).encode()
            sig=subprocess.check_output(['openssl','dgst','-sha256','-sign',str(key)],input=raw)
            return dict(payload=base64.b64encode(raw),signature=base64.b64encode(sig))
        self.assertTrue(verify_attestation(sign(),pub,inventory,5010))
        for delta in (dict(scope_approved=False),dict(ready=False),dict(preview_only=True),
                      dict(receipt_time=3000),dict(issued=5200),dict(issued=1),dict(hosts={}),
                      dict(models={}),dict(snapshot='old'),dict(receipt=dict(receipt,commit='old')),
                      dict(inventory_sha256='other'),dict(manifest_sha256='old')):
            with self.subTest(delta=delta),self.assertRaises(ValueError):
                verify_attestation(sign(**delta),pub,inventory,5010)
        with self.assertRaises(ValueError):
            verify_attestation(dict(sign(),signature=b'AAAA'),pub,inventory,5010)


if __name__=='__main__':
    unittest.main()
