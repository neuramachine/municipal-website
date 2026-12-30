"""Register original ZIP member bytes while preserving their parent provenance."""
import argparse
import hashlib
import json
import re
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

import collect_2020 as k
from corpus import connect, index_document, store_file
from acquire import detect_format
from formats_2020 import identify_extra


def passive_svg_format(path):
    """Admit a bounded passive vector subset; text presence still needs review.

    Outlined lettering has no native text. Keep the exact SVG as an image
    original, never treat its XML/path coordinates as recovered prose.
    Unsupported SVG features remain in the archive without being rendered.
    """
    if path.stat().st_size > 5_000_000:
        raise ValueError('SVG exceeds 5 MB passive-vector guard')
    source = path.read_bytes().decode('utf-8', errors='strict')
    if '<!DOCTYPE' in source.upper() or '<!ENTITY' in source.upper():
        raise ValueError('SVG declarations are outside passive-vector support')
    try:
        root = ET.fromstring(source)
    except ET.ParseError as exc:
        raise ValueError('Invalid SVG XML') from exc
    namespace = '{http://www.w3.org/2000/svg}'
    allowed = {'svg', 'g', 'defs', 'clipPath', 'path', 'rect', 'circle',
               'ellipse', 'line', 'polyline', 'polygon', 'text', 'tspan',
               'title', 'desc', 'linearGradient', 'radialGradient', 'stop'}
    if root.tag != namespace + 'svg':
        raise ValueError('Not an SVG root')
    elements = list(root.iter())
    if len(elements) > 10000:
        raise ValueError('SVG exceeds element-count guard')
    for element in elements:
        if element.tag not in {namespace + tag for tag in allowed}:
            raise ValueError('SVG element is outside passive-vector support')
        for key, value in element.attrib.items():
            if '{' in key or key.lower().startswith('on') or key.lower() in {'href', 'src', 'style', 'base'}:
                raise ValueError('SVG active, linked or styled attribute is unsupported')
            if 'url(' in value.lower() and not re.fullmatch(r'url\(#[A-Za-z0-9_-]+\)', value):
                raise ValueError('SVG reference must name a local fragment only')
    return 'image/svg+xml', '.svg'


def member_format(path):
    """Keep text source files as data; never execute archive scripts or forms."""
    try:
        return detect_format(path)
    except ValueError:
        try:
            return identify_extra(path)
        except ValueError:
            # System file inspects the original bytes independently of suffixes.
            # Strict UTF-8 prevents silently guessing an older text encoding.
            mime = subprocess.check_output(
                ['/usr/bin/file', '--mime-type', '--brief', str(path)],
                text=True, timeout=10).strip()
            if mime == 'image/svg+xml':
                return passive_svg_format(path)
            if mime not in {'text/plain', 'text/html', 'text/xml', 'application/xml'}:
                raise ValueError('Unsupported archive member format: ' + mime)
            if path.stat().st_size > 50_000_000:
                raise ValueError('Text member exceeds 50 MB read guard')
            text = path.read_bytes().decode('utf-8', errors='strict')
            if '\x00' in text:
                raise ValueError('NUL bytes in candidate text member')
            # Markdown may contain HTML examples and be reported as text/html.
            # Only an actual HTML document prefix uses visible-text extraction.
            if mime == 'text/html' and re.match(r'\ufeff?\s*(?:<!doctype\s+html\b|<html\b)', text, re.I):
                return 'text/html', '.html'
            return 'text/plain', '.txt'


def ingest(folder):
    members = json.loads((folder / 'members.json').read_text())
    image_review = json.loads((folder / 'image-final.json').read_text()) if (folder / 'image-final.json').exists() else {'items': []}
    images = {r['source_sha256']: r for r in image_review['items']}
    result = []
    with k.task_lock():
        state = k.state_db()
        db = connect()
        for item in members:
            parents = state.execute('SELECT * FROM frontier WHERE url=? AND sha256=?',
                (k.canonical(item['parent_archive_url']), item['parent_archive_sha256'])).fetchall()
            if len(parents) != 1:
                raise ValueError('Parent publication context missing or ambiguous')
            parent = parents[0]
            if k.digest(Path(parent['path'])) != item['parent_archive_sha256']:
                raise ValueError('Missing or changed original parent archive')
            path = Path(item['source_path'])
            if k.digest(path) != item['source_sha256']:
                raise ValueError('Extracted original changed')
            with zipfile.ZipFile(parent['path']) as archive:
                info = archive.getinfo(item['member_name'])
                if info.file_size > 100_000_000 or info.flag_bits & 1:
                    raise ValueError('Archive member guard reached')
                if hashlib.sha256(archive.read(info)).hexdigest() != item['source_sha256']:
                    raise ValueError('Member bytes differ from original ZIP')
            existing = db.execute('SELECT id,retrieval_status FROM documents WHERE sha256=?',
                                  (item['source_sha256'],)).fetchone()
            if existing and existing['retrieval_status'] in {'sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli'}:
                result.append({'member': item['member_name'], 'state': 'protected_not_imported'})
                continue
            try:
                media, ext = member_format(path)
            except (ValueError, subprocess.SubprocessError) as exc:
                entry = {'member': item['member_name'], 'state': 'unsupported_original_retained',
                         'reason': str(exc), 'source_path': str(path)}
                result.append(entry)
                print(json.dumps(entry, ensure_ascii=False), flush=True)
                continue
            review = images.get(item['source_sha256'])
            if media.startswith('image/') and (not review or review['final_label'] != 'visible_text_present'):
                entry = {'member': item['member_name'], 'state': 'image_review_pending',
                         'reason': 'No completed review confirming visible text', 'source_path': str(path)}
                result.append(entry)
                print(json.dumps(entry, ensure_ascii=False), flush=True)
                continue
            metadata = {**json.loads(parent['meta']), 'publisher_title': item['member_name'],
                'publisher_link_text': item['member_name'], 'source_url': parent['url'],
                'archive_parent_original': parent['path'], 'archive_parent_sha256': parent['sha256'],
                'archive_member_name': item['member_name'], 'archive_manifest': str(folder / 'members.json'),
                'source_capture_type': 'public_archive_member', 'actual_media': media, 'actual_extension': ext,
                'acquisition_collection': 'expansion_2020', 'text_validation': 'validation_not_run',
                'municipality_role': 'Context from publishing archive; individual authorship not inferred.'}
            if media == 'text/plain':
                metadata['plain_text_preserve_line_endings'] = True
                metadata['retrieval_text_extent'] = 'Strict UTF-8 source characters, including markup or configuration if present; not rendered prose or accepted semantic extraction.'
            years, scope, clue = k.scope(metadata, parent['url'])
            metadata.update(catalog_year_strings=years, scope_status=scope, date_evidence=clue)
            did = existing['id'] if existing else 'doc-' + item['source_sha256'][:20]
            added = not existing
            if not existing:
                original = store_file(path, parent['city'], metadata, item['source_sha256'], ext)
                if media.startswith('image/'):
                    metadata.update(image_text_status=review['final_label'], image_presence_review=str(folder / 'image-final.json'))
                    db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (did, parent['city'], str(original), item['source_sha256'], 1, 0, 0,
                         'image_only_needs_text', 'validation_not_run', 'catalog_only_not_source_validated',
                         json.dumps(metadata, ensure_ascii=False)))
                    db.execute('INSERT INTO document_formats VALUES(?,?,?)', (did, media, ext))
                    db.execute('INSERT INTO pages VALUES(?,?,?)', (did, 1, ''))
                else:
                    did, added = index_document(db, did, original, parent['city'], item['source_sha256'], metadata, media)
            locator = parent['url'] + '#archive-member=' + quote(item['member_name'], safe='')
            db.execute('INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)',
                       (did, 'archive_member_2020', locator, json.dumps(metadata, ensure_ascii=False)))
            db.execute('INSERT OR IGNORE INTO collection_2020_sources VALUES(?,?,?,?,?,?)',
                (did, parent['city'], locator, scope, json.dumps(years),
                 json.dumps({'archive_original': parent['path'], 'archive_member': item['member_name'],
                             'validation': 'not_run'}, ensure_ascii=False)))
            if review:
                db.execute('INSERT OR IGNORE INTO corpus_source_reviews VALUES(?,?,?,?)',
                    ('archive_image_2020:' + folder.name + ':' + review['item_id'], did, 1, json.dumps(review, ensure_ascii=False)))
            db.commit()
            stored = db.execute('SELECT retrieval_status,pages,text_pages FROM documents WHERE id=?', (did,)).fetchone()
            entry = {'member': item['member_name'], 'document_id': did, 'added': added,
                     'state': stored['retrieval_status'], 'pages': stored['pages'], 'text_pages': stored['text_pages']}
            result.append(entry)
            print(json.dumps(entry, ensure_ascii=False), flush=True)
        db.close()
        state.close()
    number = 1
    while (folder / ('registration-' + str(number) + '.json')).exists():
        number += 1
    k.dump(folder / ('registration-' + str(number) + '.json'),
           {'items': result, 'original_parent_and_members_verified': True,
            'text_and_semantic_validation': 'not_run'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    ingest(parser.parse_args().folder.resolve())
