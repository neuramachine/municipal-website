"""Consolidate source bytes and index raw text without admitting new semantic claims.

Publisher/catalog fields are provenance, not verified document labels. Existing
sealed and excluded source decisions are preserved. No website files are edited.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit
from source_copy import copy_source

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
MUNI = PROJECT.parent / 'Municipality'
DB = ROOT / 'database/corpus.sqlite3'
PRIOR = PROJECT / 'development/municipal_context_map/data/inventory.sqlite3'
INVENTORY = PROJECT / 'development/codex_semantic_decisions_poc_v1/data/SOURCE_INVENTORY.jsonl'


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def dump(path, value, *, ensure_ascii=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Readers may register completed acquisition receipts while another worker
    # saves its next response. Publish only a complete JSON file, and preserve
    # the previous receipt if a write is interrupted.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.' + path.name + '-', suffix='.partial',
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(value, ensure_ascii=ensure_ascii, indent=2) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def log(name, value):
    with (ROOT / 'logs' / (name + '.jsonl')).open('a') as stream:
        stream.write(json.dumps({'at': now(), **value}, ensure_ascii=False) + '\n')


def connect():
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    return c


def slug(value):
    return re.sub(r'[^a-z0-9]+', '-', (value or 'unassigned').lower()).strip('-')


def init():
    if DB.exists():
        return
    # SQLite backup includes committed WAL contents and never mutates the source.
    src = sqlite3.connect('file:' + str(PRIOR) + '?mode=ro', uri=True)
    dst = sqlite3.connect(DB)
    src.backup(dst)
    dst.executescript('''
      CREATE TABLE corpus_metadata(key TEXT PRIMARY KEY,value_json TEXT NOT NULL);
      CREATE TABLE provenance(document_id TEXT NOT NULL REFERENCES documents(id),
        source_kind TEXT NOT NULL,locator TEXT NOT NULL,payload_json TEXT NOT NULL,
        PRIMARY KEY(document_id,source_kind,locator));
      CREATE INDEX document_hash ON documents(sha256);
      CREATE TABLE source_urls(url TEXT PRIMARY KEY,document_id TEXT REFERENCES documents(id),
        metadata_json TEXT NOT NULL);
      CREATE INDEX source_urls_document ON source_urls(document_id);
      CREATE TABLE download_queue(url TEXT PRIMARY KEY,municipality TEXT NOT NULL,
        collection TEXT NOT NULL,catalog_json TEXT NOT NULL,status TEXT NOT NULL,
        document_id TEXT,attempts INTEGER NOT NULL DEFAULT 0,error TEXT,checked_at TEXT);
      CREATE TABLE acquisition_pages(url TEXT PRIMARY KEY,municipality TEXT,collection TEXT,
        path TEXT,sha256 TEXT,status TEXT,error TEXT,retrieved_at TEXT);
      CREATE TABLE document_formats(document_id TEXT PRIMARY KEY REFERENCES documents(id),
        media_type TEXT NOT NULL,extension TEXT NOT NULL);
    ''')
    dst.execute('INSERT INTO corpus_metadata VALUES(?,?)', ('baseline', json.dumps({
        'created_at': now(), 'source_database': str(PRIOR), 'inventory': str(INVENTORY),
        'inventory_sha256': digest(INVENTORY), 'documents': dst.execute('SELECT count(*) FROM documents').fetchone()[0],
        'pages': dst.execute('SELECT count(*) FROM pages').fetchone()[0],
        'native_text_status': 'unvalidated_retrieval_only',
        'semantic_policy': 'New raw text never becomes a verified decision or link.'})))
    dst.commit()
    src.close()
    dst.close()


def source_name(path, metadata, extension):
    name = Path(path).name
    if re.fullmatch(r'[a-f0-9]{32,}\.bin', name):
        urls = metadata.get('source_urls') or []
        name = Path(unquote(urlsplit(urls[0]).path)).name if urls else 'source' + extension
    name = re.sub(r'[\x00-\x1f/\\:*?"<>|]', '-', name).strip('. ') or 'source' + extension
    if len(name.encode()) > 210:
        name = name[:70] + extension
    suffix = Path(name).suffix.lower()
    if suffix in {'.bin', '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.rtf', '.html', '.txt'}:
        if suffix != extension.lower():
            name = Path(name).stem + extension
    elif not name.lower().endswith(extension.lower()):
        name += extension
    return name


def store_file(source, city, metadata, sha, extension, *, name_hint=None):
    folder = ROOT / 'sources' / slug(city) / 'originals'
    folder.mkdir(parents=True, exist_ok=True)
    # A display-name hint avoids a full staging copy solely to rename a source.
    name = source_name(name_hint if name_hint is not None else source, metadata, extension)
    target = folder / name
    suffix = 2
    while target.exists():
        if digest(target) == sha:
            return target
        target = folder / (Path(name).stem + '-' + str(suffix) + extension)
        suffix += 1
    method = copy_source(source, target)
    if digest(target) != sha:
        target.unlink()
        raise ValueError('Copied source bytes differ')
    log('source-copy', {'source_path': str(source), 'target_path': str(target),
                       'sha256': sha, 'bytes': target.stat().st_size, 'method': method,
                       'source_inode': Path(source).stat().st_ino,
                       'target_inode': target.stat().st_ino,
                       'separate_file_identity': (Path(source).stat().st_dev, Path(source).stat().st_ino) != (target.stat().st_dev, target.stat().st_ino)})
    return target


def enrich_manifests(c):
    paths = [MUNI / 'storage/raw/tel_aviv/tel_aviv_protocols_manifest.jsonl',
             MUNI / 'storage/raw/hod_hasharon/hod_hasharon_protocols_manifest.jsonl',
             MUNI / 'rag_eval/data/raw_docs/ashdod_council/download_manifest.jsonl',
             MUNI / 'rag_eval/data/raw_docs/ashdod_council_by_year/download_manifest.jsonl']
    hashes = {r['sha256']: r['id'] for r in c.execute('SELECT id,sha256 FROM documents')}
    count = 0
    for path in paths:
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            row = json.loads(line)
            did = hashes.get(row.get('sha256'))
            url = row.get('source_url')
            if not did or not url:
                continue
            c.execute('INSERT OR IGNORE INTO source_urls VALUES(?,?,?)',
                      (url, did, json.dumps({'manifest': str(path), 'catalog': row}, ensure_ascii=False)))
            c.execute('INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)',
                      (did, 'local_manifest', url, json.dumps(row, ensure_ascii=False)))
            count += 1
    c.commit()
    return count


def local():
    init()
    c = connect()
    rows = [json.loads(line) for line in INVENTORY.read_text().splitlines()]
    totals = collections.Counter()
    for number, row in enumerate(rows, 1):
        did = row['id']
        # Do not open protected source content, including through duplicate aliases.
        if row['sealed'] or row['processing_status'] == 'blocked' or row['processing_status'].startswith('excluded'):
            totals['protected_or_excluded_not_copied'] += 1
            continue
        if row.get('municipality') in {'Herefordshire Council', 'Broadland District Council'}:
            totals['non_israeli_not_copied'] += 1
            c.execute('DELETE FROM pages WHERE document_id=?', (did,))
            c.execute('DELETE FROM page_search WHERE document_id=?', (did,))
            c.execute("UPDATE documents SET pages=0,text_pages=0,characters=0,retrieval_status='excluded_non_israeli' WHERE id=?", (did,))
            continue
        original = Path(row['original_path'])
        if not original.is_file() or digest(original) != row['sha256']:
            totals['missing_or_changed'] += 1
            log('local', {'id': did, 'status': 'missing_or_changed', 'path': str(original)})
            continue
        ext = '.pdf' if row['is_pdf'] else original.suffix.lower()
        if ext == '.bin':
            ext = '.doc'
        target = store_file(original, row.get('municipality'), row, row['sha256'], ext)
        for alias in row['paths']:
            c.execute('INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)',
                      (did, 'local_file', alias, json.dumps({'original_inventory': str(INVENTORY)}, ensure_ascii=False)))
        for url in row.get('source_urls', []):
            c.execute('INSERT OR IGNORE INTO source_urls VALUES(?,?,?)', (url, did, json.dumps({'inventory': str(INVENTORY)})))
        c.execute('UPDATE documents SET source_path=? WHERE id=?', (str(target), did))
        c.execute('INSERT OR IGNORE INTO document_formats VALUES(?,?,?)',
                  (did, 'application/pdf' if row['is_pdf'] else 'application/msword', ext))
        log('local', {'id': did, 'status': 'consolidated', 'original': str(original),
                      'path': str(target), 'sha256': row['sha256'], 'text': 'reused_unvalidated_native_text'})
        totals['consolidated'] += 1
        if number % 100 == 0:
            c.commit()
            print(json.dumps({'stage': 'local', 'processed': number, 'total': len(rows), 'counts': totals}), flush=True)
    c.commit()
    totals['manifest_records'] = enrich_manifests(c)
    dump(ROOT / 'metadata/local-summary.json', {'at': now(), 'counts': totals,
         'source_input_bytes': sum(r['size_bytes'] for r in rows), 'prior_candidates': len(rows)})
    c.close()
    print(json.dumps({'stage': 'local_complete', 'counts': totals}), flush=True)


def pdf_pages(path, recover_complex=False):
    """Read in a bounded child without loading the crashing native PDF engine.

    Isolation alone preserved the parent but still produced macOS crash alerts.
    Use the independently source-checked Python reader directly for all new PDFs.
    A failed or timed-out source retains its original and explicit partial state.
    """
    total, captured = 0, {}
    diagnostics = []
    fallback_used = False
    for engine in ['pypdf']:
        with tempfile.TemporaryDirectory(prefix='municipal-extraction-') as temporary:
            target = Path(temporary) / 'pages.jsonl'
            errors = Path(temporary) / 'errors.txt'
            peak_rss = 0
            stream_limit = 6_000_000 if recover_complex else 2_000_000
            command = [sys.executable, str(ROOT / 'tools/pdf_text.py'), str(path),
                       str(target), '--engine', engine, '--stream-work-limit', str(stream_limit)]
            with errors.open('w') as error_stream:
                try:
                    if engine == 'pypdf':
                        # Every isolated reader is bounded, including concurrent
                        # ordinary reads. Only recovery increases stream work.
                        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=error_stream) as process:
                            started = time.monotonic()
                            code = None
                            while process.poll() is None:
                                rss = subprocess.run(['ps', '-p', str(process.pid), '-o', 'rss='],
                                                     capture_output=True, text=True).stdout.strip()
                                peak_rss = max(peak_rss, int(rss) * 1024 if rss else 0)
                                if peak_rss > 2_000_000_000 or time.monotonic() - started > 180:
                                    code = 'memory_limit_2GB' if peak_rss > 2_000_000_000 else 'timeout_180_seconds'
                                    process.kill()
                                    process.wait()
                                    break
                                time.sleep(0.5)
                            code = process.returncode if code is None else code
                    else:
                        result = subprocess.run(command, stdout=subprocess.DEVNULL,
                                                stderr=error_stream, timeout=180)
                        code = result.returncode
                except subprocess.TimeoutExpired:
                    code = 'timeout_180_seconds'
            extracted, reported_total, page_errors, encryption_status = {}, 0, [], None
            if target.exists():
                # Only physical LF separates records. U+2028/U+2029 may occur
                # inside a valid JSON source-text string from earlier readers.
                for line in target.read_text().split('\n'):
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue  # A fault may interrupt the last output record.
                    if 'total_pages' in row:
                        reported_total = row['total_pages']
                    elif 'page_error' in row:
                        page_errors.append(row)
                    elif 'page' in row:
                        extracted[row['page']] = row['text']
                    elif 'encryption_status' in row:
                        encryption_status = row['encryption_status']
            diagnostic = {'engine': engine, 'returncode': code, 'completed_pages': len(extracted),
                          'reported_pages': reported_total, 'page_errors': page_errors,
                          'stream_work_limit': stream_limit, 'peak_rss_bytes_sampled': peak_rss or None,
                          'encryption_status': encryption_status,
                          'stderr_excerpt': errors.read_text(errors='replace')[:1800],
                          'stderr_tail': errors.read_text(errors='replace')[-1800:]}
            diagnostics.append(diagnostic)
            if total and reported_total and reported_total != total:
                diagnostic['page_count_conflict'] = True
                break
            total = total or reported_total
            for page, text in extracted.items():
                if page not in captured:
                    captured[page] = text
            if code == 0:
                break
    complete = total > 0 and len(captured) == total and diagnostics[-1]['returncode'] == 0
    info = {'isolated_pdf_readers': diagnostics, 'fallback_used': fallback_used,
            'pdf_reader_policy': 'pypdf_only_native_engine_disabled',
            'bounded_complex_recovery': recover_complex,
            'extraction_complete': complete, 'completed_pages': len(captured), 'reported_pages': total}
    if fallback_used or not complete or any(d['stderr_excerpt'] for d in diagnostics):
        log('pdf-reader', {'source_path': str(path), **info})
    return [(i, captured.get(i, '')) for i in range(1, total + 1)], info


def search_text(text):
    """Retain raw text and add generic search alternatives for PDF joins.

    A PDF may place a number and a word next to each other without a space.
    Supplement only mixed letter/number tokens, so source text is unchanged and
    this works across languages, municipalities, identifiers and document types.
    """
    boundary = r'(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)'
    extra = []
    for token in re.findall(r'\w+', text):
        separated = re.sub(boundary, ' ', token)
        if separated != token:
            extra.extend([separated, separated[::-1]])
    return text + '\n' + '\n'.join(line[::-1] for line in text.splitlines()) + '\n' + ' '.join(extra)


def index_document(c, did, path, city, sha, metadata, media_type='application/pdf', replace_text=False,
                   pdf_extraction=None, *, reviewed_extraction=None):
    existing = c.execute('SELECT id FROM documents WHERE sha256=?', (sha,)).fetchone()
    if existing and not replace_text:
        return existing[0], False
    if existing:
        did = existing[0]
    pages = []
    reader_info = {}
    status, reason = 'not_processed', ''
    try:
        if reviewed_extraction is not None:
            if pdf_extraction is not None:
                raise ValueError('Reviewed extraction and PDF extraction cannot both be supplied')
            pages, extraction_info = reviewed_extraction
            if media_type == 'application/pdf':
                reader_info = extraction_info
            else:
                metadata = {**metadata, **extraction_info}
        elif media_type == 'application/pdf':
            # A bounded caller may extract independent files concurrently, then
            # serialize SQLite writes here. The extraction and status rules stay identical.
            pages, reader_info = pdf_extraction if pdf_extraction is not None else pdf_pages(path, recover_complex=bool(metadata.get('page_error_recovery_attempted')))
        elif media_type == 'text/html':
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(Path(path).read_bytes(), 'html.parser')
            for tag in soup(['script', 'style', 'noscript', 'nav', 'footer', 'header']):
                tag.decompose()
            body = soup.find('main') or soup.find('article') or soup.body or soup
            text = body.get_text('\n', strip=True)
            embedded = metadata.get('public_embedded_page_data')
            if embedded:
                # Opt-in only after source-context review. These original JSON
                # values are searchable source material, not rendered prose or
                # accepted semantic extraction. Existing HTML behavior is kept
                # for every source without this explicit provenance binding.
                review_path = Path(embedded['review_path'])
                if embedded['source_sha256'] != sha or digest(review_path) != embedded['review_sha256']:
                    raise ValueError('Embedded page data source/review binding changed')
                review = json.loads(review_path.read_text())
                judgment = next(item for item in review['items'] if item['item_id'] == embedded['review_item'])
                if judgment['final_label'] != 'public_page_data_supported':
                    raise ValueError('Public embedded page source review is incomplete')
                from next_page_data_2020 import page_payloads
                payloads = page_payloads(path)
                if not payloads:
                    raise ValueError('Reviewed public page-data representation is absent')
                text += '\n\nPublic embedded page data (unvalidated JSON source values):\n' + json.dumps(payloads, ensure_ascii=False, indent=2)
                metadata = {**metadata, 'retrieval_text_extent': 'Native HTML plus original public embedded page-data values serialized as JSON; rendered visibility, dates and semantics are unvalidated.'}
            pages = [(1, text)]
        elif media_type in {'application/msword', 'application/rtf'}:
            result = subprocess.run(['textutil', '-convert', 'txt', '-stdout', str(path)], capture_output=True, timeout=60)
            if result.returncode:
                raise ValueError(result.stderr.decode(errors='replace')[:400])
            pages = [(1, result.stdout.decode('utf-8', errors='replace'))]
        elif media_type.endswith('wordprocessingml.document'):
            with zipfile.ZipFile(path) as archive:
                document = ET.fromstring(archive.read('word/document.xml'))
            namespace = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
            pages = [(1, '\n'.join(''.join(node.itertext()) for node in document.findall('.//w:p', namespace)))]
        elif media_type in {'text/plain', 'application/json'}:
            # Public UI data can be an original JSON response. Retain its exact
            # serialized text; do not pretend it is a rendered municipal page.
            preserve_line_endings = media_type == 'application/json' or metadata.get('plain_text_preserve_line_endings')
            pages = [(1, Path(path).read_bytes().decode('utf-8') if preserve_line_endings else Path(path).read_text())]
        elif media_type.endswith('presentationml.presentation'):
            from formats_2020 import pptx_pages
            pages, section_info = pptx_pages(path)
            metadata = {**metadata, **section_info}
        elif media_type.endswith('spreadsheetml.sheet'):
            from formats_2020 import xlsx_pages
            pages, section_info = xlsx_pages(path)
            metadata = {**metadata, **section_info}
        elif media_type == 'application/vnd.ms-excel':
            import xlrd
            book = xlrd.open_workbook(path, on_demand=True)
            pages = [(i, sheet.name + '\n' + '\n'.join('\t'.join(str(value) for value in sheet.row_values(row))
                     for row in range(sheet.nrows))) for i, sheet in enumerate(book.sheets(), 1)]
            book.release_resources()
        else:
            raise ValueError('Unsupported format; original retained')
        ntext = sum(bool(text.strip()) for _, text in pages)
        status = 'native_text_indexed' if ntext == len(pages) and ntext else ('partial_native_text' if ntext else 'image_only_needs_text')
        if reader_info.get('fallback_used'):
            status = 'fallback_text_needs_review' if reader_info.get('extraction_complete') else ('partial_native_text' if ntext else 'index_failed')
            reason = 'Native PDF reader failed; see isolated_pdf_readers. Fallback text remains unvalidated.'
        elif reader_info and not reader_info.get('extraction_complete'):
            status, reason = 'index_failed', 'PDF reader did not return every page.'
    except Exception as exc:
        status, reason, pages = 'index_failed', str(exc), []
    # Some malformed font mappings yield surrogate code points. SQLite cannot
    # store these as UTF-8. Preserve the exact parser output separately and keep
    # the affected page empty: replacing characters would invent source text.
    rejected = []
    writable_pages = []
    for page, text in pages:
        try:
            text.encode('utf-8', errors='strict')
        except UnicodeEncodeError as exc:
            rejected.append({'page': page, 'raw_text': text, 'error': str(exc)})
            text = ''
        writable_pages.append((page, text))
    if rejected:
        rejected_path = ROOT / 'metadata' / 'rejected_text' / (did + '.json')
        payload = {'source_sha256': sha, 'source_path': str(path),
                   'reason': 'Invalid Unicode from extraction; not searchable or source-validated.',
                   'pages': rejected}
        if rejected_path.exists():
            if json.loads(rejected_path.read_text()) != payload:
                raise ValueError('Different rejected-text evidence already exists: ' + str(rejected_path))
        else:
            dump(rejected_path, payload, ensure_ascii=True)
        metadata = {**metadata, 'rejected_text_path': str(rejected_path),
                    'invalid_unicode_pages': [r['page'] for r in rejected]}
        status, reason = 'index_failed', 'Invalid Unicode on extracted pages; original and lossless escaped text retained.'
    pages = writable_pages
    ntext = sum(bool(text.strip()) for _, text in pages)
    metadata = {**metadata, **reader_info, 'processing_reason': reason, 'text_validation': 'validation_not_run',
                'page_locator_kind': 'pdf_page' if media_type == 'application/pdf' else 'sheet_or_document_section'}
    if existing:
        # Keep source identity, provenance and prior semantic review states.
        c.execute('DELETE FROM pages WHERE document_id=?', (did,))
        c.execute('DELETE FROM page_search WHERE document_id=?', (did,))
        c.execute('UPDATE documents SET source_path=?,pages=?,text_pages=?,characters=?,retrieval_status=?,metadata_json=? WHERE id=?',
                  (str(path), len(pages), ntext, sum(len(text) for _, text in pages), status, json.dumps(metadata, ensure_ascii=False), did))
    else:
        c.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                  (did, city, str(path), sha, len(pages), ntext, sum(len(text) for _, text in pages),
                   status, 'validation_not_run', 'catalog_only_not_source_validated', json.dumps(metadata, ensure_ascii=False)))
    c.execute('INSERT OR REPLACE INTO document_formats VALUES(?,?,?)', (did, media_type, Path(path).suffix))
    for page, text in pages:
        c.execute('INSERT INTO pages VALUES(?,?,?)', (did, page, text))
        if text.strip():
            # Raw order is preserved. Reversed lines are search alternatives only.
            navigation = search_text(text)
            c.execute('INSERT INTO page_search VALUES(?,?,?)', (did, page, navigation))
    log('processing', {'id': did, 'status': status, 'pages': len(pages), 'text_pages': ntext,
                       'reason': reason, 'source_path': str(path),
                       'raw_excerpt': pages[0][1][:180] if pages else '', 'semantic_status': 'validation_not_run'})
    return did, True


def scan():
    c = connect()
    known_paths = {r[0] for r in c.execute("SELECT locator FROM provenance WHERE source_kind='local_file'")}
    known_hashes = {r['sha256']: r['id'] for r in c.execute('SELECT id,sha256 FROM documents')}
    candidates = []
    for root in [PROJECT, MUNI]:
        command = ['rg', '--files', '-uuu', str(root)]
        for pattern in ['*.pdf', '*.PDF', '*.bin', '*.doc', '*.docx', '*.rtf', '*.xlsx', '*.xls', '!.git', '!node_modules', '!.venv', '!.detector_envs', '!gomodcache', '!runtime_src', '!upstream', '!municipal_data', '!source_inputs', '!inputs', '!curator']:
            command += ['-g', pattern]
        result = subprocess.run(command, capture_output=True, text=True, timeout=300)
        if result.returncode not in (0, 1):
            raise RuntimeError(result.stderr)
        candidates.extend(p for p in result.stdout.splitlines() if p not in known_paths)
    totals = collections.Counter()
    for number, name in enumerate(sorted(set(candidates)), 1):
        p = Path(name)
        if any(part in {'fixtures', 'docs', 'runtime_source', 'runtime_source_v0.34.2', 'worktrees'} for part in p.parts):
            totals['non_source_location'] += 1
            continue
        with p.open('rb') as stream:
            magic = stream.read(1024)
        pdf = b'%PDF-' in magic
        office = magic.startswith(bytes.fromhex('d0cf11e0a1b11ae1'))
        zipped_office = magic.startswith(b'PK')
        rtf = magic.lstrip().startswith(b'{\\rtf')
        if not pdf and not office and not zipped_office and not rtf:
            totals['unsupported_candidate'] += 1
            continue
        sha = digest(p)
        if sha in known_hashes:
            c.execute('INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)', (known_hashes[sha], 'local_file', name, '{}'))
            totals['duplicate_bytes'] += 1
            continue
        # An unidentified new file remains unassigned; filename keywords do not
        # become municipality or document-type labels.
        metadata = {'original_path': name, 'discovery': 'local_delta', 'source_urls': [], 'sealed': False}
        from acquire import detect_format
        try:
            media, extension = detect_format(p)
        except ValueError:
            totals['unsupported_candidate'] += 1
            continue
        target = store_file(p, None, metadata, sha, extension)
        did, added = index_document(c, 'doc-' + sha[:20], target, None, sha, metadata,
                                   media)
        c.execute('INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)', (did, 'local_file', name, '{}'))
        known_hashes[sha] = did
        totals['new_unassigned_sources'] += int(added)
        if number % 100 == 0:
            c.commit()
            print(json.dumps({'stage': 'local_delta', 'processed': number, 'total': len(candidates), 'counts': totals}), flush=True)
    c.commit()
    dump(ROOT / 'metadata/local-delta.json', {'at': now(), 'searched_roots': [str(PROJECT), str(MUNI)], 'new_paths_checked': len(candidates), 'counts': totals})
    c.close()
    print(json.dumps({'stage': 'local_delta_complete', 'counts': totals}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['local', 'scan'])
    args = parser.parse_args()
    {'local': local, 'scan': scan}[args.action]()
