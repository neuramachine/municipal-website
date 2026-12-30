"""Resolve the saved local inventory's official URLs without importing its claims."""
import hashlib
import json
import re
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from acquire import CITIES, FILE, add_queue, allowed, document_base, get, nearest_context, normalize_url
from corpus import ROOT, connect, log, now, slug


def main():
    metadata_path = ROOT / 'metadata/local-discovery-links.json'
    inputs = json.loads(metadata_path.read_text())
    hosts = {row[1]: row[3] for row in CITIES}
    c = connect()
    for entry in inputs['urls']:
        city, url = entry['municipality'], normalize_url(entry['url'])
        if not allowed(url, hosts[city]):
            continue
        prior = c.execute('SELECT * FROM acquisition_pages WHERE url=?', (url,)).fetchone()
        if prior and prior['status'] == 'failed':
            continue
        try:
            if FILE.search(url):
                add_queue(c, url, city, 'local_catalog_context_candidates', {'discovery_inventory': inputs['saved_source'], 'document_type': None})
                c.commit()
                continue
            if prior and prior['status'] == 'saved':
                from pathlib import Path
                raw = Path(prior['path']).read_bytes()
            else:
                raw, final_url, media = get(url, timeout=25)
                if media not in {'text/html', 'application/xhtml+xml'}:
                    raise ValueError('Unsupported discovery response: ' + media)
                folder = ROOT / 'sources' / slug(city) / 'discovery'
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / ('local-catalog-' + str(len(list(folder.glob('local-catalog-*.html'))) + 1) + '.html')
                path.write_bytes(raw)
                c.execute('INSERT OR REPLACE INTO acquisition_pages VALUES(?,?,?,?,?,?,?,?)',
                          (url, city, 'local_catalog_official_page', str(path), hashlib.sha256(raw).hexdigest(), 'saved', None, now()))
            soup = BeautifulSoup(raw, 'html.parser')
            base_url = document_base(soup, url)
            count = 0
            for a in soup.find_all('a', href=True):
                target = urljoin(base_url, a['href'])
                if not FILE.search(target) or not allowed(target, hosts[city]):
                    continue
                context = nearest_context(a)
                years = set(re.findall(r'(?<!\d)(20\d{2})(?!\d)', context + ' ' + unquote(urlsplit(target).path)))
                if years and not years.intersection({'2024', '2025', '2026'}):
                    continue
                add_queue(c, target, city, 'local_catalog_context_candidates', {
                    'discovery_inventory': inputs['saved_source'], 'discovery_page': url,
                    'publisher_link_text': a.get_text(' ', strip=True), 'publisher_context': context,
                    'catalog_year_strings': sorted(years), 'document_type': None,
                    'catalog_provenance': 'official_link_unvalidated_document_type'})
                count += 1
            c.commit()
            log('discovery', {'stage': 'local_catalog', 'municipality': city, 'url': url, 'official_file_links': count})
            print(json.dumps({'municipality': city, 'file_links': count}), flush=True)
        except Exception as exc:
            c.execute('INSERT OR REPLACE INTO acquisition_pages VALUES(?,?,?,?,?,?,?,?)',
                      (url, city, 'local_catalog_official_page', None, None, 'failed', str(exc), now()))
            c.commit()
            log('discovery', {'stage': 'local_catalog', 'municipality': city, 'url': url, 'status': 'failed', 'error': str(exc)})
    c.close()


if __name__ == '__main__':
    main()
