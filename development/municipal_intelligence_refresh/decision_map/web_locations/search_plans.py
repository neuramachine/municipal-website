"""Search the public planning register before review. A hit alone never publishes a shape."""
import argparse
import json
import re
import ssl
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.error import URLError
from urllib.request import urlopen

LAYER = 'https://ags.iplan.gov.il/arcgisiplan/rest/services/PlanningPublic/Xplan/MapServer/1/query'


def search(query, city):
    literal = lambda s: s.replace("'", "''")
    if re.fullmatch(r'\d{3}-\d{7}', query):
        where = "pl_number = '" + query + "'"
    elif re.fullmatch(r'\d{7}', query):
        where = "pl_number LIKE '%-" + query + "'"
    else:
        # ArcGIS LIKE interprets these as wildcards. A partial name is already
        # supported without accepting wildcard expressions from the input.
        if not query.strip() or any(c in query for c in '%_'):
            raise ValueError('Enter a place name or plan number')
        where = "pl_name LIKE '%" + literal(query) + "%'"
    if city:
        where += " AND jurstiction_area_name = '" + literal(city) + "'"
    params = dict(where=where, outFields='pl_number,pl_name,jurstiction_area_name,pl_url',
                  outSR=4326, returnGeometry='true', f='geojson')
    url = LAYER + '?' + urlencode(params)
    try:
        with urlopen(url, timeout=30) as response:
            data = json.load(response)
    except URLError as exc:
        if not isinstance(exc.reason, ssl.SSLError):
            raise
        raw = subprocess.check_output(['curl','--fail','--silent','--show-error','--max-time','30',url])
        data = json.loads(raw)
    if data.get('type') != 'FeatureCollection' or data.get('exceededTransferLimit') or data.get('properties', {}).get('exceededTransferLimit'):
        raise ValueError('Incomplete or invalid planning response')
    return dict(query=query, city=city, url=url, checked_at=datetime.now(timezone.utc).isoformat(), response=data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('query')
    parser.add_argument('output', type=Path)
    parser.add_argument('--city', default='')
    args = parser.parse_args()
    result = search(args.query, args.city)
    with args.output.open('x') as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    print([f['properties']['pl_number'] for f in result['response']['features']])
