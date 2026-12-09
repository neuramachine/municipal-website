"""Local browser-map configuration. Credentials never enter the geographic DB."""
import math
import os
import re
from pathlib import Path


def browser_config():
    token = os.environ.get('GOVMAP_API_KEY', '').strip()
    if not token:
        path = Path(os.environ.get('GOVMAP_KEY_FILE', Path(__file__).parent / '.local/govmap-key')).expanduser()
        try:
            content = path.read_text().strip()
        except FileNotFoundError:
            content = ''
        # Existing key files may use the older name=value format.
        match = re.search(r'(?:apk_key|api_key)\s*=\s*([^\s`]+)', content)
        token = match.group(1) if match else content
    if not token:
        raise ValueError('GovMap browser configuration unavailable')
    return {'token': token}


def itm_center(query):
    """Convert a temporary navigation point, without admitting a source match."""
    x, y = float(query['x']), float(query['y'])
    if not all(math.isfinite(n) for n in (x, y)):
        raise ValueError('Invalid coordinate')
    if not (33 <= x <= 37 and 29 <= y <= 34):
        raise ValueError('Navigation point outside the supported map area')
    from geo_cache import convert
    try:
        east, north = convert(x,y,4326,2039)
    except ModuleNotFoundError as error:
        if error.name != 'pyproj':
            raise
        raise ValueError('The geographic projection library is unavailable') from error
    return {'x': round(east, 2), 'y': round(north, 2)}
