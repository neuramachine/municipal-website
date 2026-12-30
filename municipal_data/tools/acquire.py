"""Discover public municipal files and download only the missing source delta.

Search words choose what to inspect; they never establish a document type or a
decision relationship. Third-party catalogs are discovery pointers only. Their
text, topics, summaries and decisions are not imported into the source corpus.
"""
from __future__ import annotations
import argparse
import collections
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import re
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup
from corpus import ROOT, connect, dump, now, digest, log, slug, store_file, index_document

UA = 'MunicipalCorpus/1.0 (public-document research; bounded requests)'
CITIES = [
 ('jerusalem', 'Jerusalem', 'ירושלים', ['jerusalem.muni.il', 'jerintsvcblob.blob.core.windows.net']),
 ('tel-aviv', 'Tel Aviv-Yafo', 'תל אביב-יפו', ['tel-aviv.gov.il']),
 ('haifa', 'Haifa', 'חיפה', ['haifa.muni.il']),
 ('petah-tikva', 'Petah Tikva', 'פתח תקווה', ['petah-tikva.muni.il']),
 ('rishon-lezion', 'Rishon LeZion', 'ראשון לציון', ['rishonlezion.muni.il']),
 ('bnei-brak', 'Bnei Brak', 'בני ברק', ['bnei-brak.muni.il']),
 ('netanya', 'Netanya', 'נתניה', ['netanya.muni.il']),
 ('ashdod', 'Ashdod', 'אשדוד', ['ashdod.muni.il']),
 ('beer-sheva', 'Beer Sheva', 'באר שבע', ['beer-sheva.muni.il']),
 ('beit-shemesh', 'Beit Shemesh', 'בית שמש', ['betshemesh.muni.il', 'handasabs.org.il']),
]
SEEDS = {
 'jerusalem': ['https://www.jerusalem.muni.il/'],
 'tel-aviv': ['https://www.tel-aviv.gov.il/Transparency/Pages/CityFunds.aspx', 'https://www.tel-aviv.gov.il/Transparency/Pages/Workplan.aspx', 'https://www.tel-aviv.gov.il/Transparency/Pages/Local.aspx'],
 'haifa': ['https://www.haifa.muni.il/city-and-muni/city-council/protocols/', 'https://www.haifa.muni.il/city-and-muni/finance/budget/', 'https://www.haifa.muni.il/city-and-muni/finance/non-profit-support/'],
 'petah-tikva': ['https://www.petah-tikva.muni.il/'],
 'rishon-lezion': ['https://www.rishonlezion.muni.il/'],
 'bnei-brak': ['https://www.bnei-brak.muni.il/freedom-information/', 'https://www.bnei-brak.muni.il/freedom-information/protocols/', 'https://www.bnei-brak.muni.il/freedom-information/reports/'],
 'netanya': ['https://www.netanya.muni.il/CityHall/transparency/MayorCityCouncil/Pages/CityCouncil17.aspx', 'https://www.netanya.muni.il/CityHall/transparency/Pages/CityComptroller.aspx'],
 'ashdod': ['https://www.ashdod.muni.il/'],
 'beer-sheva': ['https://www.beer-sheva.muni.il/'],
 'beit-shemesh': ['https://www.betshemesh.muni.il/sitemap/', 'https://www.betshemesh.muni.il/100548/', 'https://www.betshemesh.muni.il/101102/', 'https://www.handasabs.org.il/reports/'],
}
# These are discovery expressions, not semantic extraction rules.
DISCOVERY = re.compile(r'תקציב|תכני[תו].?עבודה|תוכני[תו].?עבודה|ביקורת|מבקר|דוחות|דו.חות|מכרזים|תכנון|מדיניות|פרוטוקול|שקיפות|חופש.המידע|budget|workplan|audit|protocol|transparency', re.I)
FILE = re.compile(r'\.(pdf|docx?|xlsx?|rtf)(?:$|[?#])', re.I)


def normalize_url(url):
    p = urlsplit(url.strip())
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), quote(unquote(p.path), safe='/:@-._~!$&\'()*+,;='), p.query, ''))


def get(url, timeout=30):
    req = Request(quote(url, safe=':/%?=&+#@;,~!$\'()*-._'), headers={'User-Agent': UA})
    with urlopen(req, timeout=timeout) as response:
        return response.read(), response.url, response.headers.get_content_type()


def allowed(url, hosts):
    p = urlsplit(url)
    return p.scheme in {'https', 'http'} and any(p.hostname == host or (p.hostname or '').endswith('.' + host) for host in hosts)


def add_queue(c, url, city, collection, metadata):
    url = normalize_url(url)
    existing = c.execute('SELECT document_id FROM source_urls WHERE url=?', (url,)).fetchone()
    # Compare decoded URLs as well, because historical catalogs mix encodings.
    if not existing:
        existing = c.execute('SELECT document_id FROM source_urls WHERE url=?', (unquote(url),)).fetchone()
    status, did = ('already_local', existing[0]) if existing else ('pending', None)
    c.execute('INSERT OR IGNORE INTO download_queue(url,municipality,collection,catalog_json,status,document_id) VALUES(?,?,?,?,?,?)',
              (url, city, collection, json.dumps(metadata, ensure_ascii=False), status, did))


def catalogs():
    c = connect()
    for row in list(c.execute('SELECT * FROM source_urls')):
        c.execute('INSERT OR IGNORE INTO source_urls VALUES(?,?,?)',
                  (normalize_url(row['url']), row['document_id'], row['metadata_json']))
    c.commit()
    totals = []
    for city_id, city, he, hosts in CITIES:
        url = 'https://goinfo.co.il/pro/protocols/ai/' + city_id + '.json'
        try:
            data, _, _ = get(url)
            obj = json.loads(data)
            path = ROOT / 'sources' / slug(city) / 'discovery' / 'catalog.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                path.write_bytes(data)
            records = obj.get('records', [])
            for year in obj.get('years', []):
                if str(year['year']) not in {'2024', '2025', '2026'}:
                    continue
                raw, _, _ = get(year['url'])
                target = path.with_name('catalog-' + str(year['year']) + '.json')
                if not target.exists():
                    target.write_bytes(raw)
                records.extend(json.loads(raw).get('records', []))
            count = 0
            for record in records:
                date = str(record.get('date') or '')
                if not '2024-01-01' <= date <= '2026-12-31':
                    continue
                # Keep only source-discovery fields, never third-party topics.
                entry = {'catalog_title': record.get('title'), 'catalog_date': date,
                         'discovery_index': url, 'catalog_provenance': 'third_party_unvalidated_pointer',
                         'date_validation': 'validation_not_run', 'document_type': None}
                page = urljoin('https://goinfo.co.il/pro/protocols/' + city_id + '/', record['url'])
                c.execute('INSERT OR IGNORE INTO download_queue(url,municipality,collection,catalog_json,status) VALUES(?,?,?,?,?)',
                          (normalize_url(page), city, 'protocol_archive_candidates', json.dumps(entry, ensure_ascii=False), 'resolve_source'))
                count += 1
            totals.append({'municipality': city, 'catalog_candidates_2024_2026': count, 'index_url': url})
            c.commit()
            print(json.dumps(totals[-1], ensure_ascii=False), flush=True)
        except Exception as exc:
            log('discovery', {'municipality': city, 'url': url, 'status': 'catalog_failed', 'error': str(exc)})
            totals.append({'municipality': city, 'error': str(exc)})
    dump(ROOT / 'metadata/catalog-discovery.json', {'at': now(), 'cities': totals,
         'role': 'Catalogs are discovery leads only; only original municipal files are indexed.'})
    c.close()


def resolve_one(row, hosts):
    try:
        raw, _, _ = get(row['url'])
        soup = BeautifulSoup(raw, 'html.parser')
        # Catalog pages explicitly link the municipal original. No inferred text
        # or alternative mirror is used if the municipal original is unavailable.
        candidates = [(a['href'], a.get_text(' ', strip=True)) for a in soup.find_all('a', href=True)
                      if allowed(a['href'], hosts) and FILE.search(a['href'])]
        if not candidates:
            return row, None, 'No official original link found'
        return row, candidates[0][0], None
    except Exception as exc:
        return row, None, str(exc)


def resolve():
    c = connect()
    for _, city, _, hosts in CITIES:
        rows = [dict(r) for r in c.execute("SELECT * FROM download_queue WHERE municipality=? AND status='resolve_source'", (city,))]
        counts = collections.Counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(resolve_one, row, hosts) for row in rows]
            for number, job in enumerate(as_completed(jobs), 1):
                row, original, error = job.result()
                if original:
                    meta = json.loads(row['catalog_json'])
                    meta['discovery_page'] = row['url']
                    add_queue(c, original, city, row['collection'], meta)
                    status = 'resolved'
                else:
                    status = 'resolve_failed'
                c.execute('UPDATE download_queue SET status=?,error=?,checked_at=?,attempts=attempts+1 WHERE url=?',
                          (status, error, now(), row['url']))
                # Do not hold the single SQLite writer lock while waiting for
                # another network response. Downloads may commit independently.
                c.commit()
                counts[status] += 1
                if number % 50 == 0 or number == len(rows):
                    c.commit()
                    print(json.dumps({'stage': 'resolve', 'municipality': city, 'processed': number, 'total': len(rows), 'counts': counts}), flush=True)
    c.commit()
    c.close()


def nearest_context(a):
    for parent in [a.parent, *list(a.parents)[:5]]:
        if parent is None:
            continue
        text = parent.get_text(' ', strip=True)
        if 20 < len(text) < 1800:
            return text
    return a.get_text(' ', strip=True)


def document_base(soup, page_url):
    base = soup.find('base', href=True)
    return urljoin(page_url, base['href']) if base else page_url


def official():
    c = connect()
    for city_id, city, _, hosts in CITIES:
        queue = [(url, 0) for url in SEEDS[city_id]]
        seen = set()
        successes = failures = 0
        while queue and len(seen) < 36:
            url, depth = queue.pop(0)
            url = normalize_url(url)
            if url in seen or not allowed(url, hosts):
                continue
            seen.add(url)
            previous = c.execute('SELECT * FROM acquisition_pages WHERE url=?', (url,)).fetchone()
            try:
                if previous and previous['status'] == 'saved':
                    raw = Path(previous['path']).read_bytes()
                else:
                    raw, final_url, media = get(url, timeout=25)
                    if media not in {'text/html', 'application/xhtml+xml'}:
                        continue
                    folder = ROOT / 'sources' / slug(city) / 'discovery'
                    folder.mkdir(parents=True, exist_ok=True)
                    path = folder / ('official-' + str(len(list(folder.glob('official-*.html'))) + 1) + '.html')
                    path.write_bytes(raw)
                    c.execute('INSERT OR REPLACE INTO acquisition_pages VALUES(?,?,?,?,?,?,?,?)',
                              (url, city, 'official_context_catalog', str(path), hashlib.sha256(raw).hexdigest(), 'saved', None, now()))
                soup = BeautifulSoup(raw, 'html.parser')
                base_url = document_base(soup, url)
                title = soup.title.get_text(' ', strip=True) if soup.title else ''
                for a in soup.find_all('a', href=True):
                    target = normalize_url(urljoin(base_url, a['href']))
                    if not allowed(target, hosts):
                        continue
                    label = a.get_text(' ', strip=True)
                    if FILE.search(target):
                        context = nearest_context(a)
                        years = set(re.findall(r'(?<!\d)(20\d{2})(?!\d)', label + ' ' + unquote(urlsplit(target).path) + ' ' + context))
                        if years and not (years & {'2024', '2025', '2026'}):
                            continue
                        add_queue(c, target, city, 'official_context_candidates', {
                            'publisher_link_text': label, 'publisher_context': context, 'discovery_page': url,
                            'publisher_page_title': title, 'catalog_year_strings': sorted(years),
                            'catalog_provenance': 'official_link_unvalidated_document_type', 'document_type': None})
                    elif depth < 2 and DISCOVERY.search(label + ' ' + unquote(target)) and target not in seen:
                        queue.append((target, depth + 1))
                successes += 1
                c.commit()
            except Exception as exc:
                failures += 1
                c.execute('INSERT OR REPLACE INTO acquisition_pages VALUES(?,?,?,?,?,?,?,?)',
                          (url, city, 'official_context_catalog', None, None, 'failed', str(exc), now()))
                c.commit()
        log('discovery', {'municipality': city, 'official_pages_saved': successes, 'official_pages_failed': failures,
                          'remaining_frontier': [u for u, _ in queue if u not in seen],
                          'limit': '36 official category pages per city, two link levels; document links uncapped'})
        print(json.dumps({'stage': 'official_discovery', 'municipality': city, 'saved': successes, 'failed': failures, 'frontier': len(queue)}), flush=True)
    c.close()


def budgets():
    """Use secondary directories only to discover original budget/report files."""
    c = connect()
    for city_id, city, _, hosts in CITIES:
        found = 0
        for url in ['https://goinfo.co.il/budget/' + city_id + '/',
                    'https://kesef.yohananov.co.il/' + city_id + '/']:
            try:
                raw, _, _ = get(url)
                folder = ROOT / 'sources' / slug(city) / 'discovery'
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / ('budget-directory-' + urlsplit(url).netloc + '.html')
                if not path.exists():
                    path.write_bytes(raw)
                soup = BeautifulSoup(raw, 'html.parser')
                base_url = document_base(soup, url)
                for a in soup.find_all('a', href=True):
                    target = urljoin(base_url, a['href'])
                    if not allowed(target, hosts) or not FILE.search(target):
                        continue
                    context = (a.find_parent('tr').get_text(' ', strip=True)
                               if a.find_parent('tr') else nearest_context(a))
                    years = set(re.findall(r'(?<!\d)(20\d{2})(?!\d)', context + ' ' + unquote(target)))
                    if years and not years.intersection({'2024', '2025', '2026'}):
                        continue
                    add_queue(c, target, city, 'budget_context_candidates', {
                        'discovery_page': url, 'catalog_title': a.get_text(' ', strip=True),
                        'catalog_context': context[:1800], 'catalog_year_strings': sorted(years),
                        'catalog_provenance': 'third_party_unvalidated_pointer', 'document_type': None})
                    found += 1
                c.commit()
            except Exception as exc:
                log('discovery', {'municipality': city, 'url': url, 'status': 'budget_directory_failed', 'error': str(exc)})
        print(json.dumps({'stage': 'budget_discovery', 'municipality': city, 'official_file_links': found}), flush=True)
    c.close()


def detect_format(path):
    """Identify actual file structure, not a possibly misleading URL suffix."""
    with Path(path).open('rb') as stream:
        magic = stream.read(1024)
    if magic.startswith(bytes.fromhex('d0cf11e0a1b11ae1')):
        import olefile
        with olefile.OleFileIO(path) as archive:
            names = {parts[-1] for parts in archive.listdir()}
        if names.intersection({'Workbook', 'Book'}):
            return 'application/vnd.ms-excel', '.xls'
        if 'WordDocument' in names:
            return 'application/msword', '.doc'
        raise ValueError('Unsupported compound Office file')
    if magic.startswith(b'PK'):
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
        if 'xl/workbook.xml' in names:
            return 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', '.xlsx'
        if 'word/document.xml' in names:
            return 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', '.docx'
        raise ValueError('Unsupported Office/ZIP file')
    if magic.lstrip().startswith(b'{\\rtf'):
        return 'application/rtf', '.rtf'
    # An archive can contain a PDF header within its first compressed member.
    # Recognized outer containers must win over embedded document signatures.
    if b'%PDF-' in magic:
        return 'application/pdf', '.pdf'
    raise ValueError('Response is not a supported PDF/Office document')


def download_one(row):
    error = None
    catalog = json.loads(row['catalog_json'])
    limit = int(catalog.get('retry_attempt_limit', 2))
    for attempt in range(1, limit + 1):
        temp_path = None
        try:
            headers = {'User-Agent': UA}
            if catalog.get('transport_full_range'):
                headers['Range'] = 'bytes=0-'
            request = Request(row['url'], headers=headers)
            timeout = 60 if catalog.get('retry_slow_response_once') else 30
            transport_identity = {'python': sys.version, 'ssl': ssl.OPENSSL_VERSION}
            if catalog.get('transport_python'):
                # The parent owns the temporary path, so a failed or timed-out
                # network helper cannot strand a partially downloaded original.
                with tempfile.NamedTemporaryFile(prefix='municipal-', delete=False) as temp:
                    temp_path = Path(temp.name)
                result = subprocess.run([catalog['transport_python'],str(ROOT/'tools/fetch_source.py')],
                    input=json.dumps({'url':row['url'],'headers':headers,'timeout':timeout,'destination':str(temp_path)}),
                    capture_output=True,text=True,timeout=240)
                if result.returncode:
                    raise ValueError('HTTP helper failed: '+result.stderr[-1800:])
                receipt=json.loads(result.stdout)
                final_url=receipt['final_url'];response_headers=receipt['response_headers']
                transport_identity=receipt['transport_identity']
            else:
                with urlopen(request, timeout=timeout) as response:
                    response_headers = {key: response.headers.get(key) for key in ['Content-Length', 'Content-Range', 'ETag', 'Last-Modified']}
                    with tempfile.NamedTemporaryFile(prefix='municipal-', delete=False) as temp:
                        temp_path = Path(temp.name)
                        while True:
                            block = response.read(1024 * 1024)
                            if not block:
                                break
                            temp.write(block)
                    final_url = response.url
            content_range = response_headers.get('Content-Range')
            content_length = response_headers.get('Content-Length')
            if content_length and content_length.isdigit() and temp_path.stat().st_size != int(content_length):
                raise ValueError('Incomplete HTTP response length; source not registered')
            if content_range:
                match = re.fullmatch(r'bytes 0-(\d+)/(\d+)', content_range)
                if not match or int(match[1]) + 1 != int(match[2]) or temp_path.stat().st_size != int(match[2]):
                    raise ValueError('Incomplete HTTP range response; source not registered')
            media, ext = detect_format(temp_path)
            return row, {'temp': str(temp_path), 'sha256': digest(temp_path), 'media': media,
                         'extension': ext, 'final_url': final_url, 'attempts': attempt,
                         'response_headers': response_headers, 'download_bytes': temp_path.stat().st_size,
                         'transport_identity': transport_identity}, None
        except Exception as exc:
            error = str(exc)
            if temp_path:
                temp_path.unlink(missing_ok=True)
            if isinstance(exc, HTTPError) and exc.code in {401, 403, 404, 410, 429}:
                break
            if attempt < limit:
                time.sleep(1)
    return row, {'attempts': attempt}, error


def retry_timeouts(city_filter=None):
    """Allow one later, longer attempt after the ordinary download queue drains."""
    c = connect()
    if c.execute("SELECT count(*) FROM download_queue WHERE status IN ('pending','resolve_source')").fetchone()[0]:
        raise RuntimeError('Drain the normal queue before retrying timeouts')
    count = 0
    for row in list(c.execute("SELECT * FROM download_queue WHERE status='download_failed' AND attempts<=2")):
        if city_filter and row['municipality'] != city_filter:
            continue
        meta = json.loads(row['catalog_json'])
        if 'timed out' not in (row['error'] or '').lower() or meta.get('retry_slow_response_once'):
            continue
        previous = {key: row[key] for key in ['status', 'attempts', 'error', 'checked_at']}
        meta.update({'retry_slow_response_once': True, 'retry_attempt_limit': 1,
                     'slow_retry_previous_state': previous})
        log('timeout-retry', {'url': row['url'], 'municipality': row['municipality'],
                             'previous': previous, 'additional_attempt_limit': 1, 'timeout_seconds': 60})
        c.execute("UPDATE download_queue SET status='pending',catalog_json=? WHERE url=?",
                  (json.dumps(meta, ensure_ascii=False), row['url']))
        count += 1
    c.commit()
    c.close()
    print(json.dumps({'timeouts_queued_for_one_later_attempt': count}), flush=True)


def download(city_filter=None, workers=2):
    c = connect()
    hashes = {r['sha256']: r['id'] for r in c.execute('SELECT id,sha256 FROM documents')}
    for _, city, _, _ in CITIES:
        if city_filter and city != city_filter:
            continue
        rows = [dict(r) for r in c.execute("SELECT * FROM download_queue WHERE municipality=? AND status='pending' ORDER BY collection DESC,url", (city,))]
        counts = collections.Counter()
        # Bound simultaneous requests; no model workers or shared jobs are used.
        with ThreadPoolExecutor(max_workers=workers) as pool:
            jobs = [pool.submit(download_one, row) for row in rows]
            for number, job in enumerate(as_completed(jobs), 1):
                row, result, error = job.result()
                did = None
                if error:
                    status = 'download_failed'
                else:
                    temp = Path(result['temp'])
                    meta = {**json.loads(row['catalog_json']), 'source_urls': [row['url']],
                            'source_url': row['url'], 'final_url': result['final_url'],
                            'retrieved_at': now(), 'acquisition_collection': row['collection']}
                    meta.update({key: result[key] for key in ['response_headers', 'download_bytes'] if key in result})
                    # Another city may have just registered identical bytes.
                    existing = c.execute('SELECT id FROM documents WHERE sha256=?', (result['sha256'],)).fetchone()
                    did = existing[0] if existing else None
                    if did:
                        status = 'duplicate_bytes'
                    else:
                        filename = Path(unquote(urlsplit(row['url']).path)).name or 'source' + result['extension']
                        # Preserve descriptive publisher names, with simple numeric
                        # suffixes only for collisions in the same municipality.
                        filename = re.sub(r'[\x00-\x1f/\\:*?"<>|]', '-', filename).strip('. ')
                        if len(filename.encode()) > 210:
                            filename = Path(filename).stem[:70] + result['extension']
                        named_dir = Path(tempfile.mkdtemp(prefix='municipal-file-'))
                        named = named_dir / filename
                        temp.rename(named)
                        target = store_file(named, city, meta, result['sha256'], result['extension'])
                        did, _ = index_document(c, 'doc-' + result['sha256'][:20], target, city, result['sha256'], meta, result['media'])
                        named.unlink()
                        named_dir.rmdir()
                        hashes[result['sha256']] = did
                        status = 'downloaded'
                    temp.unlink(missing_ok=True)
                    c.execute('INSERT OR IGNORE INTO source_urls VALUES(?,?,?)', (row['url'], did, json.dumps(meta, ensure_ascii=False)))
                    c.execute('INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)', (did, 'official_download', row['url'], json.dumps(meta, ensure_ascii=False)))
                c.execute('UPDATE download_queue SET status=?,document_id=?,attempts=attempts+?,error=?,checked_at=? WHERE url=?',
                          (status, did, result['attempts'], error, now(), row['url']))
                c.commit()
                log('downloads', {'url': row['url'], 'municipality': city, 'status': status, 'document_id': did,
                                  'error': error, 'attempts': result['attempts']})
                counts[status] += 1
                if number % 20 == 0 or number == len(rows):
                    print(json.dumps({'stage': 'download', 'municipality': city, 'processed': number,
                                      'total': len(rows), 'counts': counts}), flush=True)
    c.execute("INSERT INTO page_search(page_search) VALUES('optimize')")
    c.commit()
    c.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['catalogs', 'resolve', 'official', 'budgets', 'download', 'retry_timeouts'])
    parser.add_argument('--city', choices=[row[1] for row in CITIES], help='Limit downloads to one municipality')
    parser.add_argument('--workers', type=int, choices=[1, 2, 4, 8], default=2, help='Bound simultaneous file requests')
    args = parser.parse_args()
    if args.action == 'download':
        download(args.city, args.workers)
    elif args.action == 'retry_timeouts':
        retry_timeouts(args.city)
    else:
        globals()[args.action]()
