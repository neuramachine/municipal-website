"""Check selected originals' container evidence without extracting text.

This is separate from the acquisition router and reads source bytes directly.
Known binary headers and document package members establish only file format,
not accuracy, dates, authorship, readability, or semantic document categories.
"""
from pathlib import Path
import argparse
import collections
import csv
import io
import json
import sqlite3
import zipfile
import collect_2020 as k


def csv_evidence(raw):
    """Conservative comma-delimited UTF-8 evidence, without guessing encoding.

    Other CSV dialects remain unconfirmed instead of being silently relabeled.
    This verifies stored record structure, not column meanings or values.
    """
    text = raw.decode('utf-8-sig', errors='strict')
    assert '\x00' not in text, 'NUL bytes are not admitted as UTF-8 CSV text'
    widths = collections.Counter(len(row) for row in csv.reader(io.StringIO(text), strict=True) if row)
    evidence = {'strict_text_encoding': 'utf-8-sig', 'delimiter': ',',
                'record_count': sum(widths.values()), 'field_count_frequencies': dict(widths)}
    return evidence, len(widths) == 1 and next(iter(widths), 0) > 1 and sum(widths.values()) >= 2


def check(inputs, output):
    assert not output.exists()
    ids = []
    for path in inputs:
        result = json.loads(path.read_text())
        assert result['passed']
        ids.extend(row['document_id'] for row in result['items'])
    items = []
    with k.task_lock():
        db = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
        for did in sorted(set(ids)):
            row = db.execute('SELECT d.source_path,d.sha256,d.retrieval_status,f.extension FROM documents d JOIN document_formats f ON f.document_id=d.id WHERE d.id=?', (did,)).fetchone()
            path, sha, status, extension = row
            assert status not in {'sealed_not_opened', 'excluded_by_existing_inventory', 'excluded_non_israeli'}
            source = Path(path)
            assert source.resolve().is_relative_to((k.ROOT / 'sources').resolve())
            assert k.digest(source) == sha, 'Selected original differs from its saved fingerprint'
            with source.open('rb') as stream:
                head = stream.read(64)
            evidence, passed = {}, False
            if extension == '.pdf':
                evidence = {'pdf_header': head[:8].decode('ascii', errors='backslashreplace')}
                passed = head.startswith(b'%PDF-')
            elif extension in {'.doc', '.xls'}:
                # Compound Office files are distinguished by their actual
                # internal stream names, not their filenames or HTTP headers.
                import olefile
                if head.startswith(bytes.fromhex('d0cf11e0a1b11ae1')):
                    with olefile.OleFileIO(path) as compound:
                        streams = compound.listdir()
                    evidence = {'compound_streams': streams}
                    names = {tuple(name) for name in streams}
                    passed = ('WordDocument',) in names if extension == '.doc' else bool({('Workbook',), ('Book',)} & names)
            elif extension in {'.docx', '.xlsx', '.pptx'}:
                required = {'.docx': 'word/document.xml', '.xlsx': 'xl/workbook.xml', '.pptx': 'ppt/presentation.xml'}[extension]
                with zipfile.ZipFile(path) as archive:
                    names = archive.namelist()
                evidence = {'required_document_part': required, 'document_part_present': required in names,
                            'content_types_present': '[Content_Types].xml' in names,
                            'duplicate_package_member_names': len(names) != len(set(names))}
                passed = evidence['document_part_present'] and evidence['content_types_present'] and not evidence['duplicate_package_member_names']
            elif extension == '.rtf':
                evidence = {'rtf_header_hex': head[:12].hex()}
                passed = head.startswith(b'{\\rtf')
            elif extension == '.csv' and source.stat().st_size <= 50_000_000:
                try:
                    evidence, passed = csv_evidence(source.read_bytes())
                except (UnicodeDecodeError, csv.Error, AssertionError) as exc:
                    evidence = {'unconfirmed_csv_reason': type(exc).__name__ + ': ' + str(exc)}
            items.append({'document_id': did, 'source_path': path, 'source_sha256': sha,
                          'registered_extension': extension, 'header_hex': head[:16].hex(),
                          'source_container_evidence': evidence, 'original_sha256_verified': True,
                          'passed': passed})
        db.close()
        result = {'at': k.now(), 'passed': all(r['passed'] for r in items),
                  'processed_source_records': len(ids), 'unique_originals_checked': len(items),
                  'format_counts_by_unique_original': dict(collections.Counter(r['registered_extension'] for r in items)),
                  'inputs': [str(p) for p in inputs], 'items': items,
                  'scope': 'Original binary headers, internal Office package/stream membership and conservative UTF-8 comma-delimited CSV structure. No image rendering, OCR, inferred semantic labels or text/date accuracy acceptance.'}
        k.dump(output, result)
    print(json.dumps({key: result[key] for key in ('passed', 'processed_source_records', 'unique_originals_checked', 'format_counts_by_unique_original')}))
    if not result['passed']:
        raise SystemExit('Unconfirmed document containers: inspect saved original evidence before accepting the scope check.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    check([p.resolve() for p in args.input], args.output.resolve())
