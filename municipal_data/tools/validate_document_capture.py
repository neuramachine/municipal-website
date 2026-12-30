"""Validate exact captured documents with explicit per-run file bindings."""
from pathlib import Path
import collections, hashlib, json, sqlite3, sys, subprocess
ROOT = Path('/Users/igor/Desktop/projects/DocSegmantation/municipal_data')
sys.path.insert(0, str(ROOT / 'tools'))
import collect_2020 as k
import argparse, re
parser = argparse.ArgumentParser()
parser.add_argument('--batch', required=True)
parser.add_argument('--driver', type=Path, required=True)
parser.add_argument('--output', type=Path)
parser.add_argument('--new-discovery', action='store_true')
args = parser.parse_args()
assert re.fullmatch(r'document_routes_\d+', args.batch), 'Unexpected capture batch name'
folder = k.OUT / args.batch
driver = args.driver.resolve()
log_path = k.OUT / (folder.name.replace('_', '-') + '.log')
output = args.output.resolve() if args.output else folder / 'checks.json'
assert output.is_relative_to(k.OUT.resolve()) and not output.exists(), 'Preserve prior evidence'
assert folder.is_dir() and driver.is_file() and log_path.is_file()

selection = json.loads((folder / 'selection.json').read_text())
if args.new_discovery:
    assert 'new_discovery_path' in selection and 'new_discovery_sha256' in selection, 'Follow-up discovery binding is required'
capture = json.loads((folder / 'captures.json').read_text())
items = selection['items']
results = capture['items']
selected_ids = [i['item_id'] for i in items]
result_ids = [r['source']['item_id'] for r in results]
receipt_paths = sorted(folder.glob('DR*.json'))
receipt_ids = [p.stem for p in receipt_paths]
failures = []

def check(ok, description):
    if not ok:
        failures.append(description)

check(len(set(selected_ids)) == len(selected_ids), 'Duplicate selection IDs')
check(len(set(result_ids)) == len(result_ids), 'Duplicate aggregate IDs')
check(set(selected_ids) == set(result_ids) == set(receipt_ids), 'Selection, aggregate and receipt coverage differ')
check(len(set((i['row']['city'], i['row']['url']) for i in items)) == len(items), 'Duplicate city/URL selection')
selected = {i['item_id']: i for i in items}
aggregate = {r['source']['item_id']: r for r in results}
for path in receipt_paths:
    receipt = json.loads(path.read_text())
    check(receipt == aggregate.get(path.stem), path.stem + ': receipt differs from aggregate')
    check(receipt['source'] == selected.get(path.stem), path.stem + ': source differs from selection')

# Query protection lists before opening any captured source body. A protected
# response is left unopened and explicitly reported as an incomplete check.
with sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True) as db:
    clause = "retrieval_status IN ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli')"
    protected_ids = {r[0] for r in db.execute('SELECT id FROM documents WHERE ' + clause)}
    protected_hashes = {r[0] for r in db.execute('SELECT sha256 FROM documents WHERE ' + clause) if r[0]}
    protected_urls = {k.canonical(r[0]) for r in db.execute('SELECT url FROM source_urls WHERE document_id IN (SELECT id FROM documents WHERE ' + clause + ')') if r[0].startswith(('http://', 'https://'))}

counts = collections.Counter()
by_city = collections.defaultdict(collections.Counter)
media_counts = collections.Counter()
error_items = []
protected_not_opened = []
verified_body_count = 0
verified_body_bytes = 0
header_skip_checks = 0
min_disk = None
remaining_partials = []
for record in results:
    item_id = record['source']['item_id']
    row = record['source']['row']
    response = record.get('response') or {}
    partial_path = k.OUT / 'responses' / k.slug(row['city']) / (hashlib.sha256(row['url'].encode()).hexdigest()[:24] + '.partial')
    if partial_path.exists():
        remaining_partials.append(str(partial_path))
    counts['selected'] += 1
    by_city[row['city']]['selected'] += 1
    sampled = record['free_disk_bytes_before_request']
    min_disk = sampled if min_disk is None else min(min_disk, sampled)
    protected_source = row['document_id'] in protected_ids or json.loads(row['meta']).get('previous_document_id') in protected_ids or row['sha256'] in protected_hashes or k.canonical(row['url']) in protected_urls
    check(not protected_source, item_id + ': selected source now matches protection list')
    if response:
        media_counts[response.get('media')] += 1
        check(response.get('request_url') == row['url'], item_id + ': request URL changed')
        check(response.get('request_method') == 'GET' and response.get('authentication') == 'none', item_id + ': unexpected request method/authentication')
    if response.get('path'):
        counts['saved_bodies'] += 1
        counts['saved_bytes'] += response['bytes']
        by_city[row['city']]['saved_bodies'] += 1
        by_city[row['city']]['saved_bytes'] += response['bytes']
        if protected_source or response.get('sha256') in protected_hashes:
            protected_not_opened.append(item_id)
            continue
        path = Path(response['path'])
        check(path.resolve().is_relative_to((k.OUT / 'responses').resolve()), item_id + ': unexpected body path')
        if not path.is_file():
            failures.append(item_id + ': missing saved body')
            continue
        size = path.stat().st_size
        with path.open('rb') as body:
            digest = hashlib.file_digest(body, 'sha256').hexdigest()
        check(size == response['bytes'], item_id + ': saved byte size mismatch')
        check(digest == response['sha256'], item_id + ': saved SHA-256 mismatch')
        verified_body_count += 1
        verified_body_bytes += size
    elif response.get('body_skipped'):
        counts['header_only_skips'] += 1
        by_city[row['city']]['header_only_skips'] += 1
        check(not response.get('path') and not response.get('sha256') and response.get('bytes_saved') == 0 and not response.get('bytes'), item_id + ': skipped response references a body')
        header_skip_checks += 1
    elif record.get('error'):
        counts['failed'] += 1
        by_city[row['city']]['failed'] += 1
        error_items.append({'item_id': item_id, 'city': row['city'], 'error': record['error'], 'receipt': str(folder / (item_id + '.json'))})
    elif record.get('not_attempted_reason'):
        counts['not_attempted'] += 1
        by_city[row['city']]['not_attempted'] += 1
    else:
        failures.append(item_id + ': no terminal outcome')
for key in ('selected', 'saved_bodies', 'header_only_skips', 'failed', 'not_attempted', 'saved_bytes'):
    counts.setdefault(key, 0)
# The driver summary is independently checked against physical receipt records.
log_records=[json.loads(line) for line in log_path.open()]
log_rows={r['id']:r for r in log_records if 'id' in r}
check(set(log_rows)==set(selected_ids), 'Log receipt coverage differs')
for record in results:
 key=record['source']['item_id'];line=log_rows.get(key,{})
 check(line.get('request_url')==record['source']['row']['url'],key+': log source mismatch')
 check(line.get('error')==record.get('error'),key+': log error mismatch')
 check(line.get('not_attempted_reason')==record.get('not_attempted_reason'),key+': log deferral mismatch')
last=log_records[-1]
for key in ('saved_bodies','header_only_skips','failed','not_attempted'):
 check(last[key]==counts[key], 'Driver summary differs: '+key)
selected_by_city=collections.Counter(source['row']['city'] for source in items)
for city,actual in selection['actual_budgets'].items():
 check(actual==selected_by_city[city] and 0<=actual<=selection['requested_budgets'][city], 'Actual city selection differs from requested cap: '+city)
check(sum(selection['actual_budgets'].values())==len(items),'Actual city budgets do not sum to selection')
for source in items:
 check(k.scope(json.loads(source['row']['meta']), source['row']['url'])[1]=='catalog_year_in_range_2020', source['item_id']+': selection lacks recent year clue')
if args.new_discovery or 'new_discovery_path' in selection or 'new_discovery_sha256' in selection:
 discovery_path=Path(selection['new_discovery_path'])
 check(k.digest(discovery_path)==selection['new_discovery_sha256'],'New-discovery registry hash differs')
 registry=json.loads(discovery_path.read_text())['items']
 new_keys={(r['city'],r['url']) for r in registry if r['new_frontier'] and r['kind']!='page'}
 check({(r['row']['city'],r['row']['url']) for r in items} <= new_keys,'Follow-up includes a URL outside the authenticated new discovery registry')
exclusions={(r['city'],r['url']) for r in selection['prior_batch_excluded_source_keys']}
check(len(exclusions)==103, 'Prior exclusion set size differs')
check(not (exclusions & {(r['row']['city'],r['row']['url']) for r in items}), 'Prior interrupted attempts repeated')
import authority_scope_2020 as authority_scope
for city,proof in selection['collection_scope_proofs'].items():
 check(proof==authority_scope.require_collection(city), 'Population proof changed: '+city)
check(not remaining_partials, 'Partial transfer files remain for selected URLs')
check(sum(counts[key] for key in ('saved_bodies', 'header_only_skips', 'failed', 'not_attempted')) == counts['selected'], 'Terminal outcome count mismatch')
check((folder / 'capture.py').read_bytes() == driver.read_bytes(), 'Saved capture script differs from executed driver')
proc = subprocess.run(['pgrep', '-f', r'(^|[[:space:]])(' + '|'.join(re.escape(path) for path in sorted({str(args.driver.absolute()), str(driver)})) + ')$'], capture_output=True, text=True)
check(proc.returncode == 1 and not proc.stdout.strip(), 'Capture process is still present or cleanup could not be checked')
report = {'at': k.now(), 'status': 'passed' if not failures and not protected_not_opened else 'partial',
          'scope': 'Capture integrity and coverage only. No semantic text inspection, publication-date validation, labels, source review, ingestion or database mutation.',
          'selection_count': len(items), 'aggregate_count': len(results), 'receipt_count': len(receipt_paths),
          'counts': dict(counts), 'counts_by_authority': {city: dict(value) for city, value in by_city.items()},
          'media_counts': dict(media_counts), 'verified_body_count': verified_body_count,
          'verified_body_bytes': verified_body_bytes, 'header_skip_body_absence_checks': header_skip_checks,
          'protected_captures_not_opened': protected_not_opened, 'failures': failures,
          'error_items': error_items, 'minimum_per_request_free_disk_bytes': min_disk,
          'capture_process_absent': proc.returncode == 1 and not proc.stdout.strip(),
          'remaining_partial_paths': remaining_partials,
          'no_independent_semantic_review': 'No semantic labels were created; independent semantic review was outside this collection subtask.'}
report['checker_binding'] = {'batch': args.batch, 'driver': str(driver), 'log': str(log_path), 'checker': str(Path(__file__).resolve()), 'checker_sha256': k.digest(__file__)}
k.dump(output, report)
print(json.dumps(report))
if failures or protected_not_opened:
    raise SystemExit(1)
