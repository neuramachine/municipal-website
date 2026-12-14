"""Load the latest complete checkpoint once. No crawling or writes to the corpus."""
from collections import Counter, defaultdict
from contextlib import closing
import csv
import importlib.util
import json
from pathlib import Path
import sqlite3
import time

import ledger as L

def survey_tools():
    spec = importlib.util.spec_from_file_location('survey',L.REMAINING/'survey-official-registers.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def coverage(rows, years):
    for row in rows:
        city = row['municipality']
        if row['council_audit_scope']=='later_194_authorities':
            for year in row['council_years_missing_dated_original'].split(','):
                if year.strip():
                    yield city,'council',int(year)
        if row['latest_signed_fy2025_audit_status']=='no_signed_original_verified':
            yield city,'signed_audit',2025
        if row['plan_inventory_gap_after_2022']=='no_recent_original_verified':
            yield city,'planning',0
        if row['annual_work_programme_inventory_gap_after_2022']=='no_recent_annual_programme_verified':
            yield city,'programme',0
        if row['regular_budget_stage_check_scope']=='later_194_authority_grid':
            for field,kind in [('annual_budget_proposal_or_public_schedule_years_checked','budget_book'),
                               ('direct_council_budget_adoption_years_checked','adoption'),
                               ('direct_ministry_budget_approval_years_checked','ministry')]:
                checked = {int(y) for y in row[field].split(',') if y.strip()}
                for year in set(years)-checked:
                    yield city,kind,year

def load_queue(db, archive, path, hosts):
    data = L.read(path)
    counts = Counter(x['status'] for x in data['items'])
    L.require(dict(counts)==data['status_counts'] and len(data['items'])==data['distinct_delivered_originals'],
              'Inconsistent intake totals')
    verified = {}
    for ledger in sorted((L.REMAINING/'register-delta').glob('*/verified-import/verification.json')):
        rec = L.read(ledger)
        if rec.get('passed') is True:
            for x in rec['items']:
                verified[x['sha256']] = (x['document_id'],str(ledger))
    for x in data['items']:
        status = x['status']
        links = x['official_links']
        cities = {z['municipality'] for z in links}
        doc = receipt = None
        stage, step = 'downloaded','process'
        reason = status.replace('_',' ')
        if x['archive_bindings']:
            binding = max(x['archive_bindings'],key=lambda b:b[2])
            actual = archive.execute('SELECT sha256,municipality,text_pages,retrieval_status FROM documents WHERE id=?',
                                     (binding[0],)).fetchone()
            L.require(actual and actual['sha256']==x['sha256'] and actual['municipality']==binding[1]
                      and actual['retrieval_status']!='sealed_not_opened','Archive binding changed, inspect '+binding[0])
            doc = binding[0]
            stage,step = 'stored','done' if actual['text_pages'] else 'recover'
            if x['sha256'] in verified and verified[x['sha256']][0]==doc:
                receipt = {'verification':verified[x['sha256']][1]}
            links = sorted(links,key=lambda z:z['municipality']!=actual['municipality'])
        elif status!='needs_source_review' or len(cities)!=1 or not cities<=hosts.keys():
            step = 'prior_review' if status.startswith('staged_') else 'inspect'
            if len(cities)!=1 or not cities<=hosts.keys():
                reason = 'Confirm the correct authority or national scope before processing'
        L.insert_item(db,x['sha256'],x['physical_path'],x['media'],x['bytes'],links,
                      stage,step,'checkpoint',reason,doc,receipt)
    failures = defaultdict(list)
    for link in data['failed_or_incomplete_url_deliveries']:
        failures[link['url']].append(link)
    L.require(len(failures)==data['distinct_unresolved_delivery_urls'],'Delivery counts changed')
    for url, attempts in failures.items():
        s = attempts[-1]
        city = s.get('municipality','')
        ident = L.add_source(db,city,'file',url,s.get('title_hint',''),s.get('family_cues',[]),
                   s.get('year_cues',[]),'checkpoint',attempts,hosts.get(city,[]),'failed')
        L.problem(db,city,'source',ident,'Delivery',s.get('reason') or 'Unresolved public delivery')
    return counts

def registers(db, archive, coverage_rows, hosts, tools):
    """Rebuild individual outstanding pointers using the same inputs as register-coverage-readback."""
    root = L.REMAINING
    attempts = set()
    for path in (root/'register-delta').glob('*/intake.json'):
        attempts.update(x['candidate']['url'] for x in L.read(path)['items'])
    for x in L.read(root/'remaining-literal-publisher-attachments-readback.json')['items']:
        attempts.add(x['url'])
        if x['relation']=='recover_literal_publisher_url_inside_viewer_wrapper':
            attempts.add(x['register_locator']['literal_link']['resolved_url'])
    matte = L.read(root/'matte-asher-wrapped-minutes-recovered/delivery.json')
    attempts.add(matte['url'])
    attempts.update(x['literal_link']['resolved_url'] for x in matte['original_wrapper_locators'])
    known = {r[0] for r in archive.execute('SELECT url FROM source_urls')}
    gap = root/'priority-gap-registers'
    extras = [root/'priority-alternate-registers',root/'remaining-priority-registers',gap,
              *sorted(p for p in gap.iterdir() if p.is_dir())]
    for row in coverage_rows:
        city = row['municipality']
        paths = [Path(row['evidence'])] + [p/(str(row['authority_code'])+'.json') for p in extras]
        seen = set()
        for path in paths:
            if not path.is_file():
                continue
            survey = L.read(path)
            L.require(survey['municipality']==city,'Survey scope mismatch')
            for page in survey['publisher_pages']:
                url = page['request_url']
                if page.get('status')==200 and page.get('attachment_count'):
                    title = page.get('title') or ''
                    L.add_source(db,city,'register',url,title,tools.register_types(title,url),[],
                                 'checkpoint',{'survey':str(path)},hosts[city])
            for link in survey['document_links']:
                url = link['url']
                if url in seen or url in known or url in attempts:
                    continue
                seen.add(url)
                locs = link['locators']
                loc = max(locs,key=lambda x:len(x.get('publication_row') or ''))
                years = sorted({y for x in locs for y in tools.locator_year_clues(x)} or set(tools.url_year_cues(url)))
                hints = sorted({f for x in locs for f in tools.locator_families(x,url)})
                label = loc['literal_link']['publisher_link_text'] or loc.get('publication_row') or ''
                L.add_source(db,city,'file',url,label,hints,years,'survey',
                             {'survey':str(path),'page':loc['publisher_page'],'receipt':loc['publisher_receipt']},
                             hosts[city])
    for item in L.read(L.COHORT/'publisher-source-map.json')['municipalities']:
        city = item['municipality']
        if city not in hosts:
            continue
        for page in item['observed_publisher_pages']:
            if page.get('status')==200 and page.get('links_seen'):
                title = page.get('title') or ''
                L.add_source(db,city,'register',page['url'],title,tools.register_types(title,page['url']),[],
                    'checkpoint',{'receipt':page.get('capture_receipt')},hosts[city])

def initialize():
    L.STATE.mkdir(exist_ok=True)
    target = L.STATE/'collection.sqlite3'
    with L.exclusive('.init.lock'):
        if target.is_file():
            with closing(L.ledger('ro')) as db:
                L.require(db.execute("SELECT 1 FROM meta WHERE key='checkpoint'").fetchone(), 'Incomplete ledger')
            return
        number = max(int(p.name.split('-')[1]) for p in L.REMAINING.glob('checkpoint-*-readback.json')
                     if p.name.split('-')[1].isdigit() and p.name.count('-')==2)
        readback = L.read(L.REMAINING/f'checkpoint-{number}-readback.json')
        matrix = Path(readback['municipality_gap_table'])
        report = Path(readback['coverage'])
        L.require(L.digest(matrix)==readback['municipality_gap_table_sha256']
                  and L.digest(report)==readback['coverage_sha256'],'Checkpoint input checksum mismatch')
        proof = L.read(readback['municipality_gap_table_source_proof'])
        with matrix.open(encoding='utf-8') as stream:
            rows = list(csv.DictReader(stream,delimiter='\t'))
        facts = L.read(report)
        by_city = {r['municipality']:r for r in facts['items']}
        tools = survey_tools()
        tmp = target.with_suffix('.building')
        # Only an interrupted bootstrap can leave this private scratch file.
        tmp.unlink(missing_ok=True)
        with closing(L.connect(tmp,'rwc')) as db, closing(L.connect(L.ARCHIVE,'ro')) as arc, db:
            db.executescript(L.SCHEMA)
            arc.execute('BEGIN')
            authorities = {r['municipality']:r for r in arc.execute("""SELECT s.municipality,s.authority_code,
              c.registry_name_he,c.primary_site_candidate FROM municipal_collection_scope s
              JOIN municipal_authority_catalog c USING(authority_code) WHERE s.collection_decision='collect'""")}
            L.require(set(authorities)=={r['municipality'] for r in rows},'Scope changed. Reconcile the baseline.')
            counts = {r[0]:tuple(r)[1:] for r in arc.execute('SELECT municipality,count(*),sum(text_pages>0) FROM documents GROUP BY municipality')}
            hosts = {}
            for row in rows:
                city = row['municipality']
                a = authorities[city]
                L.require(int(row['authority_code'])==a['authority_code'],'Authority codes disagree')
                home = a['primary_site_candidate'] or ''
                host = L.domain(home)
                hosts[city] = [host] if host else []
                record = dict(row, untried=by_city.get(city,{}).get('register_coverage',{}).get('download_not_attempted',0)
                              if city in by_city else None)
                db.execute('INSERT INTO authorities VALUES(?,?,?,?,?,?,?,?)',
                           (city,a['authority_code'],a['registry_name_he'],home,L.encode(hosts[city]),
                            L.encode(record),*counts.get(city,(0,0))))
            db.executemany('INSERT INTO gaps(city,kind,year) VALUES(?,?,?)',coverage(rows,proof['budget_matrix_years']))
            queue = Path(readback['register_queue_receipt'])
            print('Reading saved deliveries and checking database bindings',flush=True)
            statuses = load_queue(db,arc,queue,hosts)
            print('Reconstructing register links from local receipts',flush=True)
            registers(db,arc,facts['items'],hosts,tools)
            from registers import add_routes
            add_routes(db,tools)
            meta = dict(checkpoint=number,created=time.time(),matrix=str(matrix),coverage=str(report),
                        queue=str(queue),queue_sha256=L.digest(queue),statuses=statuses,
                        archive_at_checkpoint=facts['archive_documents'],untried=facts['register_coverage']['download_not_attempted'])
            db.executemany('INSERT INTO meta VALUES(?,?)',((k,L.encode(v)) for k,v in meta.items()))
            db.commit()
            L.require(db.execute('PRAGMA quick_check').fetchone()[0]=='ok','Ledger failed SQLite check')
        tmp.rename(target)

if __name__=='__main__':
    initialize()

