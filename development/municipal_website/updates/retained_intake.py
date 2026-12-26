"""Find prior local originals for missing Reader PDFs. This cannot issue an access grant."""
from collections import Counter, defaultdict
from hashlib import file_digest, sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urljoin
from zipfile import ZipFile

from inputs import DOCS, NAME, REFRESH, check, decisions, live_reader, read, ro, sha


def records(directory, wanted):
    """Inspect source fields only. Never turn narrative, labels or locators into research inputs."""
    found = defaultdict(list)
    hashes = {}
    for name in ('sources.json', 'edition.json', 'release.json'):
        for register in sorted(directory.rglob(name)):
            if register.resolve() != register or not register.is_file():
                continue
            # Bind the proof to the actual bytes parsed, including during another local edit.
            raw = register.read_bytes()
            data = json.loads(raw)
            if not isinstance(data, dict):
                continue
            sources = data if name == 'sources.json' else data.get('sources', {})
            rows = list(sources.values()) if isinstance(sources, dict) else []
            stages = data.get('stages')
            if isinstance(stages, dict):
                rows.extend(s.get('source') for s in stages.values() if isinstance(s, dict))
            proof = None
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get('sha'), str):
                    continue
                h, url, path = row['sha'], row.get('url'), row.get('path')
                if h not in wanted or not isinstance(url, str) or not url or not isinstance(path, str):
                    continue
                original = Path(path)
                if (not original.is_relative_to(directory) or original.resolve() != original
                        or not original.is_file()):
                    continue
                if original not in hashes:
                    hashes[original] = sha(original)
                if hashes[original] != h:
                    continue
                # A registry can bind several files. The queue contains no text from that registry.
                if proof is None:
                    proof = sha256(raw).hexdigest()
                    check(proof == sha(register), 'Research source register changed')
                found[h].append(dict(original=path, url=url, register=str(register), register_sha=proof))
    return found


def reconcile(items, found):
    by_url = defaultdict(set)
    for doc, item in items.items():
        for url in item['urls']:
            by_url[url].add(item['reader_sha'])
    rows = {}
    for doc, item in sorted(items.items()):
        h = item['publisher_sha']
        matches = found.get(h, [])
        same = [p for p in matches if p['url'] in item['urls']]
        issues = []
        if item['version']:
            issues.append('separate Reader version')
        if item['other_owner']:
            issues.append('also held by a different municipality')
        if not matches:
            issues.append('missing local publisher file')
        elif not same:
            issues.append('different source URL')
        if len({r['url'] for r in matches}) > 1:
            issues.append('multiple recorded URLs')
        if any(len(by_url[u]) > 1 for u in item['urls']):
            issues.append('same URL for different Reader files')
        if matches and any(Path(p['original']).suffix.lower() != '.pdf' for p in matches):
            issues.append('different original format')
        # Preserve every distinct location, with its own independent SHA check.
        evidence = {}
        for p in matches:
            evidence.setdefault((p['original'], p['url']), p)
        rows[doc] = dict(item, evidence=list(evidence.values()), issues=issues,
                         status='needs_review', access_granted=False)
    return rows


def prepare(parent, fingerprint, selected, directory=REFRESH):
    """Build a read-only intake list for a bound set of website copies absent from Collection."""
    check(parent.resolve() == parent and directory.resolve() == directory, 'Use canonical roots')
    check(selected and all(isinstance(h, str) and re.fullmatch('[a-f0-9]{64}', h) for h in selected),
          'Explicit PDF digests required')
    release = parent/'release.json'
    check(sha(release) == fingerprint, 'Reader edition changed')
    spec = read(release)
    check(not spec.get('replay') and not spec.get('synthetic'), 'Expected retained Reader sources')
    root = parent/'site/resident'
    def checked(name):
        path = root/name
        check(path.resolve() == path and sha(path) == spec['files']['resident/'+name], 'Changed Reader '+name)
        return path
    catalogue = read(checked('publishers.json'))
    items = {}
    identities = set(selected)
    for p in catalogue.values():
        if p['sha256'] in selected and p.get('source_version'):
            identities.add(p['source_version']['publisher_sha256'])
    with live_reader(decisions.CORPUS) as owner:
        known, other = set(), set()
        hashes = sorted(identities)
        for i in range(0, len(hashes), 500):
            batch = hashes[i:i+500]
            query = 'select sha256,municipality from documents where sha256 in (' + ','.join('?'*len(batch)) + ')'
            for h, town in owner.execute(query, batch):
                (known if town == NAME else other).add(h)
    check(not known.intersection(selected), 'Reconcile current archive entries before intake')
    with ro(checked('corpus.sqlite3')) as db, ZipFile(checked('official-sources.zip')) as archive:
        for doc, h, path, raw, state in db.execute(
                'select id,sha256,source_path,metadata_json,retrieval_status from documents '
                'where municipality=? and media_type=?', (NAME, 'application/pdf')):
            if h not in selected:
                continue
            p = catalogue[doc]
            check(spec['citations'][doc] == p['sha256'] == h and p['mime'] == 'application/pdf'
                  and doc not in spec.get('preview_admissions', {})
                  and not state.startswith(('excluded', 'sealed')), 'Conflicting or held Reader entry')
            version = p.get('source_version', {})
            check(version == json.loads(raw).get('source_version', {}), 'Different publisher version')
            publisher = version['publisher_sha256'] if version else h
            check(re.fullmatch('[a-f0-9]{64}', publisher) and publisher not in known,
                  'Review existing publisher record separately')
            with archive.open(path) as f:
                check(file_digest(f, 'sha256').hexdigest() == h, 'Reader bytes changed')
            items[doc] = dict(reader_sha=h, publisher_sha=publisher, urls=p['urls'], version=version,
                              other_owner=h in other or publisher in other)
    check({r['reader_sha'] for r in items.values()} == set(selected) and len(items) == len(set(selected)),
          'Missing or ambiguous Reader PDF')
    found = records(directory, {r['publisher_sha'] for r in items.values()})
    rows = reconcile(items, found)
    check(sha(release) == fingerprint, 'Reader edition changed during inspection')
    return dict(municipality=NAME, release=fingerprint, scope='local provenance review only',
                research=False, publication=False, files=rows,
                summary=dict(requested=len(rows), matched=sum(bool(r['evidence']) for r in rows.values()),
                             exact=sum(bool(r['evidence']) and not r['version'] for r in rows.values()),
                             conflicts=dict(Counter(i for v in rows.values() for i in v['issues']))))


def recheck(parent, queue, directory=REFRESH):
    """Re-read both inventories before a private reviewer opens a list. No model or publication access."""
    expected = prepare(parent, queue['release'], {x['reader_sha'] for x in queue['files'].values()}, directory)
    check(queue == expected, 'Source, registry or review selection changed')
    return expected['summary']


def archived_receipts(meta, h, directory=DOCS/'municipal_data/expansion_2020'):
    """Trace a prior archive import. This cannot issue Reader or downstream use rights."""
    def local(value):
        p = Path(value)
        check(p.is_relative_to(directory) and p.resolve(strict=True) == p and p.is_file(),
              'Receipt outside archive')
        return p

    def reference(row):
        p = local(row['path'])
        check(sha(p) == row['sha256'], 'Changed review receipt')
        return p

    binding = meta['source_publication_binding']
    plan = binding['review_plan']
    source, written = binding['source'], binding['source_review']
    check(plan == meta['verified_written_source_review'], 'Different archived review')
    verified = reference(plan)
    result = read(verified)
    inputs = local(verified.parent/'source-only.json')
    check(sha(inputs) == result['source_sha256'], 'Changed archive source register')
    matching = [key for key,row in read(inputs)['items'].items() if row == source]
    check(len(matching) == 1 and result['items'][matching[0]] == written
          and written['original_sha256'] == source['sha256'] == h
          and written['municipality'] == source['municipality'] == NAME
          and source['url'] == source['final_url'] == meta['source_url'],
          'Different document or review')
    check(result['review_receipts'], 'No review files')
    for row in result['review_receipts']:
        reference(row)
    if written.get('independent_source_receipt'):
        reference(written['independent_source_receipt'])

    def capture(key, url, media):
        path = local(source[key])
        packet = read(path)
        rec = packet['capture']
        check(not packet.get('failure') and rec['request_method'] == 'GET'
              and rec['authentication'] == 'none' and rec['http_status'] == 200
              and rec['media'] == media and rec['request_url'] == rec['final_url'] == url
              and packet['lead']['city'] == NAME and packet['lead']['url'] == url,
              'Missing public capture')
        body = local(rec['path'])
        check(sha(body) == rec['sha256'], 'Changed capture bytes')
        return packet, body, sha(path)

    pdf, original, file_receipt = capture('receipt', source['url'], 'application/pdf')
    check(original == local(source['path']) and pdf['capture']['sha256'] == h,
          'Different original bytes')
    index, page, listing = capture('publisher_index_receipt', source['publisher_page'], 'text/html')
    link = source['literal_publisher_link']
    start, size = link['source_byte_offset'], link['source_tag_bytes']
    html = page.read_bytes()
    check(link in index['public_attachment_links'] and link == pdf['lead']['literal_publisher_link']
          and link['resolved_url'] == source['url']
          and start >= 0 and size > 0
          and html[start:start+size] == link['raw_start_tag'].encode(),
          'Changed publisher listing')
    class Listing(HTMLParser):
        base = href = None
        def handle_starttag(self, name, attrs):
            if name == 'base' and self.base is None:
                self.base = dict(attrs).get('href')
            if name == 'a' and self.get_starttag_text() == link['raw_start_tag']:
                self.href = dict(attrs).get('href')
    parsed = Listing()
    parsed.feed(html.decode())
    parsed.close()
    base = urljoin(source['publisher_page'], parsed.base or '')
    check(parsed.href and urljoin(base, parsed.href) == source['url'], 'Different listing target')
    # Report the recorded extent as-is. A verified file never expands a page review.
    scope = written['pdf_scope']
    return dict(source=h, url=source['url'], listing=listing, capture=file_receipt,
                review=plan, included=scope['include_pages'], deferred=scope.get('deferred_pages', []),
                held=list(scope.get('held_pages', [])), access_granted=False, status='needs_review')
