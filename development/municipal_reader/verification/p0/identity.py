"""Require an independent deployment receipt for the installed-byte assertion."""
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time


def require(condition,message):
    if not condition:
        raise ValueError(message)


def verify_attestation(envelope, key, expected, now=None):
    # The verification key comes from the QA operator, never from the receipt.
    payload=base64.b64decode(envelope['payload'],validate=True)
    with tempfile.TemporaryDirectory() as folder:
        sig=Path(folder)/'signature'
        sig.write_bytes(base64.b64decode(envelope['signature'],validate=True))
        valid=subprocess.run(['openssl','dgst','-sha256','-verify',str(key),'-signature',str(sig)],
                             input=payload,capture_output=True,timeout=10)
        require(valid.returncode==0,'Untrusted attestation signature')
    data=json.loads(payload)
    now=now if now is not None else time.time()
    require(0<=now-data['issued']<=900,'Expired or future attestation')
    require(data['scope_approved'] is True and data['ready'] is True and
            data['preview_only'] is False,'Unapproved or unready installation')
    require(data['receipt_time']>=now-900 and data['receipt_time']<=data['issued'],'Stale service receipt')
    for k,value in expected.items():
        require(data[k]==value,'Installation mismatch: '+k)
    # Source must independently read the installed inventory and serving receipt.
    require(data['receipt']=={k:expected[k] for k in ('commit','snapshot','models','manifest_sha256')},
            'Serving receipt does not match installed files')
    return hashlib.sha256(payload).hexdigest()


def inventory_hash(files):
    return hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest()
