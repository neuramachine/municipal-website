"""Ordered credentials for API-first, synchronous Collection Desk reviews."""
import base64
import getpass
import hashlib
import os
from pathlib import Path
import re
import threading

import api_plan
import mac_key
import ledger

ORDER = Path(__file__).with_name('classification_keys.txt')
_lock = threading.Lock()
_saved = {}


def names():
    slots = [line.strip() for line in ORDER.read_text().splitlines()
             if line.strip() and not line.lstrip().startswith('#')]
    if not slots or not all(re.fullmatch(r'OPENAI_API_KEY[0-9]*', s) for s in slots):
        raise ValueError('Use only OPENAI_API_KEY names in classification_keys.txt')
    return slots


def ref(slot):
    digest = hashlib.sha256(('Collection Desk classification ' + slot).encode()).digest()
    return 'mac-' + base64.urlsafe_b64encode(digest).decode().rstrip('=')


def keys(connected):
    result = []
    with _lock:
        for slot in names():
            key = os.getenv(slot)
            if not key:
                if slot == 'OPENAI_API_KEY':
                    key = connected
                else:
                    stamp = ORDER.stat().st_mtime_ns
                    if _saved.get(slot, (None,))[0] != stamp:
                        _saved[slot] = (stamp, mac_key.lookup(ref(slot)))
                    key = _saved[slot][1]
            if key and key not in result:
                api_plan.check_key(key)
                result.append(key)
    return result


def _refusal(key):
    # Store only a fingerprint. Replacing the credential creates a fresh identity.
    return ledger.STATE / 'refused-classification-keys' / hashlib.sha256(key.encode()).hexdigest()


def available(sequence):
    with _lock:
        return next((key for key in sequence if not _refusal(key).exists()), None)


def exhausted(key):
    with _lock:
        marker = _refusal(key)
        marker.parent.mkdir(mode=0o700, exist_ok=True)
        marker.touch(mode=0o600)


if __name__ == '__main__':
    import sys
    slot = sys.argv[1] if len(sys.argv)>1 else 'OPENAI_API_KEY2'
    if slot not in names() or slot == 'OPENAI_API_KEY':
        raise SystemExit('Choose a numbered slot from classification_keys.txt. Manage the base key in Funding.')
    key = os.getenv(slot)
    if not key:
        if not sys.stdin.isatty():
            raise SystemExit('Run in a terminal or supply the named environment variable.')
        key = getpass.getpass('Paste ' + slot + ' for Mac Keychain (hidden): ')
    api_plan.check_key(key)
    if not mac_key.lookup(ref(slot), replacement=key):
        mac_key.save(ref(slot), key)
    ORDER.touch()
    print('Saved', slot, 'in Mac Keychain. New API-first reviews will read it automatically.')
