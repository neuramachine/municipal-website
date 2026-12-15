"""Compare a Mac resident candidate with the reviewed local website before it can serve traffic."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import packing_parity
import readiness


def load(path):
    return json.loads(path.read_bytes())


def check_source_bindings(reference, resident, citations, versions, presentation):
    required = {versions.get(old, {}).get('sha256', old) for old in reference['required_source_sha256']}
    missing = required - set(citations.values())
    if missing:
        raise RuntimeError(f'Reviewed sources missing from the candidate: {sorted(missing)}')
    aliases = load(resident / 'evidence-aliases.json')
    evidence = {row['id']: row['document_sha256'] for row in presentation['evidence']}
    if aliases.keys() != evidence.keys() or any(citations.get(aliases[key]) != digest
                                                for key, digest in evidence.items()):
        raise RuntimeError('Decision source aliases differ from the reviewed evidence')


def compare_package(site, origin):
    origin = packing_parity.reviewed_origin(origin)
    resident = site / 'resident'
    reference = load(resident / packing_parity.REFERENCE_FILE)
    timeline = packing_parity.lookup(packing_parity.TIMELINE, origin)
    live = packing_parity.served_content(origin, timeline)
    changes = packing_parity.content_differences(reference['content'], live)
    if changes:
        raise RuntimeError('The candidate review snapshot differs from the running development site:\n'
                           + packing_parity.summarize(changes))

    catalogue = packing_parity.catalogue_ids(origin)
    expected_ids = set(reference['catalog_ids'])
    if catalogue != expected_ids:
        raise RuntimeError('The candidate review snapshot has a different source catalogue:\n' +
                           packing_parity.summarize({'catalogue': {'missing': sorted(catalogue - expected_ids),
                                                                  'extra': sorted(expected_ids - catalogue)}}))
    questions = readiness.question_coverage(timeline)
    if questions != load(resident / 'question-coverage.json'):
        raise RuntimeError('The candidate question reference differs from the reviewed local site')

    from macos.manage import web_sources
    manifest = load(site.parent / 'release.json')
    web_sources(site, manifest)
    citations = manifest['citations']
    packing_parity.catalogue_check(expected_ids, citations,
                                  approved_additions=reference['approved_additional_catalog_ids'])
    publishers = load(resident / 'publishers.json')
    if {ident: row['sha256'] for ident, row in publishers.items()} != citations:
        raise RuntimeError('The staged source register differs from the release manifest')

    packed_timeline = load(resident / 'timeline.json')
    versions = packing_parity.approved_versions(reference, resident, citations)
    presentation = load(resident / 'presentation.json')
    if 'required_source_sha256' in reference:
        check_source_bindings(reference, resident, citations, versions, presentation)
    packed = packing_parity.snapshot(packed_timeline, presentation,
                                    load(resident / 'geography.json'), source_versions=versions)
    packing_parity.content_check(reference['content'], packed)
    # Check the record IDs even if the only difference is a filtered entry
    # that has no saved answer text or source of its own.
    actual = readiness.question_coverage(packed_timeline)
    changes = readiness.coverage_differences(questions, actual, packed['timeline_records'])
    if changes['decisions'] or any(any(delta.values()) for delta in changes['menus'].values()):
        raise RuntimeError('Candidate question coverage differs from the reviewed local site')
    return {'catalogue_documents': len(catalogue),
            'decisions': len(packed['decisions']),
            'timeline_events': len(packed['timeline_events']),
            'menu_entries': len(packed['question_menu_entries'])}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('--reviewed-origin', default='http://127.0.0.1:8769')
    args = parser.parse_args()
    try:
        print(json.dumps(compare_package(args.package / 'site', args.reviewed_origin), indent=2))
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
