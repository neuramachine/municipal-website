"""Read saved official SharePoint table responses, including nullable fields.

Only original file URLs and their publisher row metadata enter the queue. The
publisher fields remain unvalidated catalog observations, not dataset labels.
"""
import json
import re
from pathlib import Path
from urllib.parse import urljoin

from acquire import CITIES, FILE, add_queue, allowed
from corpus import ROOT, connect, log


def file_urls(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key.lower() == 'url' and isinstance(child, str):
                yield child.replace('\\/', '/')
            else:
                yield from file_urls(child)
    elif isinstance(value, list):
        for child in value:
            yield from file_urls(child)
    elif isinstance(value, str):
        if value.lstrip().startswith(('{', '[')):
            try:
                yield from file_urls(json.loads(value))
            except (TypeError, ValueError):
                pass


def main():
    c = connect()
    counts = {}
    for _, city, _, hosts in CITIES:
        pages = list(c.execute("SELECT url,path FROM acquisition_pages WHERE municipality=? AND status='saved'", (city,)))
        for page in pages:
            path = Path(page['path']).with_suffix('.json')
            if not path.exists():
                continue
            data = json.loads(path.read_text())
            if not isinstance(data, dict) or 'items' not in data:
                continue
            found = 0
            for row in data.get('items') or []:
                fields = row.get('Fields') or []
                # Preserve catalog years; do not infer meeting/document dates.
                years = set(re.findall(r'(?<!\d)(20\d{2})(?!\d)', json.dumps(fields, ensure_ascii=False)))
                if years and not years.intersection({'2024', '2025', '2026'}):
                    continue
                links = list(row.get('Attachments') or []) + list(file_urls(fields))
                for link in links:
                    target = urljoin(page['url'], link.replace('\\/', '/'))
                    if not allowed(target, hosts) or not FILE.search(target):
                        continue
                    add_queue(c, target, city, 'official_context_candidates', {
                        'discovery_page': page['url'], 'saved_publisher_response': str(path),
                        'publisher_fields': fields, 'catalog_year_strings': sorted(years),
                        'catalog_provenance': 'official_link_unvalidated_document_type',
                        'document_type': None})
                    found += 1
            c.commit()
            counts[str(path)] = found
    log('discovery', {'stage': 'saved_publisher_tables', 'official_file_links': counts})
    print(json.dumps(counts, ensure_ascii=False), flush=True)
    c.close()


if __name__ == '__main__':
    main()
