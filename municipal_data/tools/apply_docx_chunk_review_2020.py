"""Admit reviewed internal DOCX HTML text into an existing empty section.

This deliberately does not change the default DOCX reader or fetch resources.
The original file, empty-section snapshot and separate source reviews remain
available. A document section is not a rendered Word page.
"""
import collections
import json
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from bs4 import BeautifulSoup

import collect_2020 as k
from apply_page_recovery_2020 import snapshot
from corpus import search_text

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
SCOPE = ('Original internal HTML body as raw retrieval context. Limited visual '
         'coverage review does not validate every character, clipped body lines, '
         'table relationships, dates, authorship or semantics. No OCR or human ground truth.')


def bound_candidate(source):
    """Check the literal internal relationship without resolving remote targets."""
    for kind in ('source', 'html', 'candidate_text'):
        assert k.digest(source[kind + '_path']) == source[kind + '_sha256']
    for page in source['rendered_pages']:
        assert k.digest(page['path']) == page['sha256']
    with zipfile.ZipFile(source['source_path']) as archive:
        entries = archive.infolist()
        assert len(entries) < 10000 and sum(i.file_size for i in entries) < 1_000_000_000
        assert len({i.filename for i in entries}) == len(entries)
        assert all(not i.flag_bits & 1 and '\\' not in i.filename for i in entries)
        for name in archive.namelist():
            if name.endswith('.rels'):
                assert not any(r.get('TargetMode') == 'External' for r in ET.fromstring(archive.read(name)))
        body = ET.fromstring(archive.read('word/document.xml'))
        chunks = body.findall('.//{' + W + '}altChunk')
        assert len(chunks) == 1
        rels = {r.attrib['Id']: r.attrib for r in ET.fromstring(archive.read('word/_rels/document.xml.rels'))}
        relation = rels[chunks[0].attrib['{' + R + '}id']]
        assert relation == source['relationship'] and relation['Type'] == R + '/aFChunk'
        target = relation['Target']
        part = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join('word', target))
        assert part.startswith('word/') and '..' not in Path(part).parts
        assert part == source['original_html_part']
        assert archive.getinfo(part).file_size < 50_000_000
        raw = archive.read(part)
        assert raw == Path(source['html_path']).read_bytes()
    soup = BeautifulSoup(raw.decode('utf-8', errors='strict'), 'html.parser')
    assert not soup.find_all(['script', 'img', 'iframe', 'link', 'object'])
    assert not re.search(r'url\s*\(|@import', ''.join(t.get_text() for t in soup.find_all('style')), re.I)
    for tag in soup(['style', 'script', 'noscript']):
        tag.decompose()
    candidate = Path(source['candidate_text_path']).read_bytes().decode('utf-8')
    assert (soup.body or soup).get_text('\n', strip=True) == candidate
    return candidate


def apply(folder):
    assert folder.parent == k.OUT and folder.name.startswith('docx_chunk_review_')
    assert not (folder / 'final.json').exists() and not (folder / 'application.json').exists()
    sources = json.loads((folder / 'items.json').read_text())['items']
    initial_record = json.loads((folder / 'initial.json').read_text())
    assert initial_record['rules_sha256'] == k.digest(folder / 'rules.json')
    initial = {r['item_id']: r for r in initial_record['items']}
    independent_record = json.loads((folder / 'independent.json').read_text())
    for name in ('items.json', 'rules.json'):
        assert independent_record['input_fingerprints'][name]['sha256'] == k.digest(folder / name)
    independent = {r['item_id']: r for r in independent_record['items']}
    assert set(initial) == set(independent) == {s['item_id'] for s in sources}
    records, candidates = [], {}
    for source in sources:
        ident = source['item_id']
        assert initial[ident]['source_evidence'] == source
        review = independent[ident]
        label = review['independent_validation_label']
        assert label == initial[ident]['initial_label'], 'Disagreement requires adjudication: ' + ident
        assert label in {'complete_text', 'partial_text', 'missing_visible_text', 'unable_to_judge'}
        candidates[ident] = bound_candidate(source)
        records.append({'item_id': ident, 'source': source, 'initial_label': initial[ident]['initial_label'],
            'independent_validation_label': label, 'final_label': label,
            'result': 'unable_to_judge' if label == 'unable_to_judge' else 'confirmed',
            'reason': review['reason'], 'uncertainty': review['uncertainty'], 'independent_evidence': review,
            'initial_record': str(folder / 'initial.json'), 'independent_record': str(folder / 'independent.json'),
            'adjudication': None})
    with k.task_lock():
        db = k.connect()
        try:
            before = {s['document_id']: snapshot(db, s['document_id']) for s in sources}
            for source in sources:
                old = before[source['document_id']]
                assert old['document'] == json.loads((folder / (source['item_id'] + '-before.json')).read_text())
                assert old['document']['retrieval_status'] == 'image_only_needs_text'
                assert len(old['pages']) == 1 and old['pages'][0]['page'] == 1
                assert not old['pages'][0]['raw_text'].strip() and not old['search_rows']
            k.dump(folder / 'sections-before.json', {'at': k.now(), 'documents': before})
            review_path = folder / 'final.json'
            k.dump(review_path, {'at': k.now(), 'items': records, 'scope': SCOPE,
                'rules_sha256': k.digest(folder / 'rules.json'),
                'initial_sha256': k.digest(folder / 'initial.json'),
                'independent_sha256': k.digest(folder / 'independent.json'),
                'validation': 'Separate initial and blind independent original-source review; Codex judgments.'})
            review_sha = k.digest(review_path)
            results = []
            with db:
                for record in records:
                    source = record['source']
                    ident, did = source['item_id'], source['document_id']
                    old = before[did]
                    assert snapshot(db, did) == old
                    doc = old['document']
                    metadata = json.loads(doc['metadata_json'])
                    accepted = record['final_label'] in {'partial_text', 'complete_text'}
                    candidate = candidates[ident]
                    if accepted:
                        assert candidate.strip()
                        db.execute('UPDATE pages SET raw_text=? WHERE document_id=? AND page=1', (candidate, did))
                        db.execute('INSERT INTO page_search VALUES(?,?,?)', (did, 1, search_text(candidate)))
                    metadata['reviewed_docx_internal_html'] = {
                        'review_path': str(review_path), 'review_sha256': review_sha, 'item_id': ident,
                        'candidate_applied': accepted, 'candidate_sha256': source['candidate_text_sha256'],
                        'original_html_part': source['original_html_part'], 'html_sha256': source['html_sha256'],
                        'scope': SCOPE, 'final_label': record['final_label'],
                        'rendered_page_count': len(source['rendered_pages']),
                        'section_locator_warning': 'Section 1 is the complete embedded HTML body, not rendered page 1.'}
                    # Leave prior extraction diagnostics and text/semantic review fields intact.
                    status = 'partial_native_text' if accepted else doc['retrieval_status']
                    text = candidate if accepted else old['pages'][0]['raw_text']
                    db.execute('UPDATE documents SET text_pages=?,characters=?,retrieval_status=?,metadata_json=? WHERE id=?',
                        (int(bool(text.strip())), len(text), status, json.dumps(metadata, ensure_ascii=False), did))
                    db.execute('INSERT INTO corpus_source_reviews VALUES(?,?,?,?)',
                        ('docx_chunk_2020:' + folder.name + ':' + ident, did, 1,
                         json.dumps({'scope': SCOPE, 'review': record, 'review_path': str(review_path), 'review_sha256': review_sha}, ensure_ascii=False)))
                    after = snapshot(db, did)
                    for key, value in doc.items():
                        if key not in {'text_pages', 'characters', 'retrieval_status', 'metadata_json'}:
                            assert after['document'][key] == value
                    for key, value in json.loads(doc['metadata_json']).items():
                        assert metadata[key] == value
                    assert len(after['pages']) == 1 and after['pages'][0]['raw_text'] == text
                    if accepted:
                        assert len(after['search_rows']) == 1 and after['search_rows'][0]['text'] == search_text(text)
                    assert k.digest(doc['source_path']) == doc['sha256']
                    results.append({'item_id': ident, 'document_id': did, 'candidate_applied': accepted,
                        'characters': len(text), 'retrieval_status': status, 'original_unchanged': True,
                        'raw_text_and_search_checked': True, 'document_sections': 1})
        finally:
            db.close()
        k.dump(folder / 'application.json', {'at': k.now(), 'items': results, 'scope': SCOPE, 'transaction': 'All reviewed documents committed together.'})
    print(json.dumps({'reviewed': len(results), 'applied': sum(r['candidate_applied'] for r in results),
                      'labels': collections.Counter(r['final_label'] for r in records)}))


if __name__ == '__main__':
    apply(Path(sys.argv[1]).resolve())
