"""Recover publisher-declared base URLs and bounded public URL alternatives."""
import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote
from bs4 import BeautifulSoup
from acquire import CITIES, FILE, add_queue, allowed, document_base, nearest_context
from corpus import connect, log


def main():
    c = connect()
    hosts = {row[1]: row[3] for row in CITIES}
    repairs = []
    for page in list(c.execute("SELECT * FROM acquisition_pages WHERE status='saved'")):
        soup = BeautifulSoup(Path(page['path']).read_bytes(), 'html.parser')
        base = document_base(soup, page['url'])
        if base == page['url']:
            continue
        for a in soup.find_all('a', href=True):
            target = urljoin(base, a['href'])
            old = urljoin(page['url'], a['href'])
            if target == old or not FILE.search(target) or not allowed(target, hosts[page['municipality']]):
                continue
            context = nearest_context(a)
            years = set(re.findall(r'(?<!\d)(20\d{2})(?!\d)', context + ' ' + unquote(target)))
            if years and not years.intersection({'2024', '2025', '2026'}):
                continue
            add_queue(c, target, page['municipality'], 'official_link_retry', {
                'discovery_page': page['url'], 'publisher_base': base, 'publisher_link_text': a.get_text(' ',strip=True),
                'publisher_context': context, 'retry_of': old, 'document_type': None,
                'catalog_provenance': 'official_base_element_link'})
            repairs.append({'original_candidate': old, 'corrected_publisher_link': target, 'basis': 'Saved official HTML base element'})
        c.commit()
    observed = {urlsplit(r[0]).hostname for r in c.execute('SELECT url FROM acquisition_pages UNION SELECT url FROM source_urls')}
    for row in list(c.execute("SELECT * FROM download_queue WHERE status='download_failed'")):
        p = urlsplit(row['url'])
        target = None
        if p.scheme == 'http':
            target = urlunsplit(('https', p.netloc, p.path, p.query, ''))
        elif not p.hostname.startswith('www.') and 'www.' + p.hostname in observed:
            target = urlunsplit((p.scheme, 'www.' + p.netloc, p.path, p.query, ''))
        else:
            # Published links sometimes use an obsolete publisher subdomain.
            # Try only the same allowed municipality's observed public host.
            for base_host in hosts[row['municipality']]:
                public_host = 'www.' + base_host
                if p.hostname.endswith('.' + base_host) and p.hostname != public_host and public_host in observed:
                    target = urlunsplit((p.scheme, public_host, p.path, p.query, ''))
                    break
        if target:
            meta = json.loads(row['catalog_json'])
            meta.update({'retry_of': row['url'], 'url_retry_basis': 'HTTPS or already-observed public www host; original failure retained'})
            add_queue(c, target, row['municipality'], 'official_link_retry', meta)
            repairs.append({'original_candidate': row['url'], 'alternative_candidate': target, 'basis': meta['url_retry_basis']})
    c.commit()
    c.close()
    log('link-repairs', {'repairs': repairs, 'initial_failures_retained': True})
    print(json.dumps({'candidate_repairs': len(repairs)}), flush=True)


if __name__ == '__main__':
    main()
