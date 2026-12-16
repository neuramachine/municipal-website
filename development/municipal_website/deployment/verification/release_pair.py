"""Verify the existing automated handoff privately. Only an enrolled inspector can provision it."""
import argparse
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import g1
from g1 import digest, load, read, require


def records(directory):
    """Return the exact six bytestrings checked, never a source path to copy later."""
    entries = {p.name: read(p) for p in directory.iterdir()}
    require(len(entries) == 6, 'Expected only the two complete QA records')
    pin = next(iter(entries)).split('.')[0]
    g1.check_pair(pin, entries.__getitem__)
    pair, proof = g1.qa_record(pin, entries.__getitem__)
    return entries, pair, proof


def fingerprint(entries):
    return digest(g1.canonical({k: digest(v) for k, v in entries.items()}))


def verify(out, folders, expected):
    raw = read(out/'qualification.json')
    entries, pair, proof = records(out/'handoff')
    require(digest(raw) == proof == expected, 'Different qualification report')
    report = load(raw)
    require(report['policy'] == g1.QA_POLICY and report['decision'] == 'GO'
            and report['errors'] == [] and report['production_authorized'] is False
            and report['models'] == g1.MODELS and report['packages'].keys() == pair.keys()
            and report['status'] == dict.fromkeys(g1.REQUIRED_QA, 'PASS'),
            'Incomplete qualification or wrong models')
    files = g1.inventory(out)
    del files['qualification.json']
    for name, content in entries.items():
        require(files.pop('handoff/'+name) == digest(content), 'Handoff changed')
    require(files and files == report['files'], 'Changed qualification evidence')
    for role, pin in pair.items():
        folder = folders[role]
        pending = read(folder/'release.json')
        require(pending == entries[pin+'.pending.json'], 'Pending manifest mismatch')
        projected, data, inventory = g1.check_package(folder, proposal=True)
        require(data['google_accounts'] is True and data['email_accounts'] is True
                and digest(projected) == pin and report['packages'][role] == dict(
                    projected=pin, pin=digest(pending), commit=data['commit'],
                    snapshot=data['snapshot'], inventory=inventory), 'Wrong package or role')
    return fingerprint(entries)


def publish(entries, expected):
    """Run only after independent review. No overwrite, even on an interrupted retry."""
    require(fingerprint(entries) == expected, 'Unreviewed handoff')
    pair, _ = g1.qa_record(next(iter(entries)).split('.')[0], entries.__getitem__)
    partner = pair['rollback']
    if os.path.lexists(g1.TRUST/(partner+'.checks.json')) and g1.mandatory_qa(partner) != pair:
        require(read(g1.trusted(partner+'.pending.json')) == entries[partner+'.pending.json'],
                'Changed rollback manifest')
        entries = {(pair['candidate']+'-'+k if k.startswith(partner+'.') else k):v
                   for k,v in entries.items()}
    for name, raw in entries.items():
        if os.path.lexists(g1.TRUST/name):
            require(read(g1.trusted(name)) == raw, 'Existing QA pairing differs')
    # Do not publish a complete pair until every input is verified and durable.
    with tempfile.TemporaryDirectory(dir=g1.TRUST) as tmp:
        stage = Path(tmp)
        for name, raw in entries.items():
            with (stage/name).open('xb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            (stage/name).chmod(0o644)
        for name in sorted(entries, key=lambda n: n.endswith('.checks.json')):
            if not os.path.lexists(g1.TRUST/name):
                os.link(stage/name, g1.TRUST/name)
                (stage/name).unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    check = commands.add_parser('verify')
    for name in ('qualification','candidate','rollback'):
        check.add_argument(name, type=Path)
    check.add_argument('report_sha256')
    provision = commands.add_parser('provision')
    provision.add_argument('handoff', type=Path)
    provision.add_argument('reviewed_fingerprint')
    args = parser.parse_args()
    if args.action == 'verify':
        require(os.geteuid() != 0, 'Check packages without privileges')
        print(verify(args.qualification, dict(candidate=args.candidate, rollback=args.rollback),
                     args.report_sha256))
    else:
        require(os.geteuid() == 0 and HERE == g1.TRUST, 'Use the enrolled administrator tool')
        g1.trusted('release_pair.py')
        g1.trusted('g1.py')
        entries, pair, _ = records(args.handoff)
        publish(entries, args.reviewed_fingerprint)
        for pin in pair.values():
            g1.mandatory_qa(pin)


if __name__ == '__main__':
    os.umask(0o077)
    main()
