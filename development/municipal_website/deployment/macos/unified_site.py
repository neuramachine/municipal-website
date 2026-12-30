"""Resident Reader assets served by the release gateway, never by a preview proxy."""
from hashlib import sha256

ROOT = '/_account/reader/'
MODULES = {
    'municipal_unified': ('index.html opening.js toolbar.js app.js account.js catalog.js questions.js question-views.js '
                          'layers.js directory.js desk.js context.js research.js studies.js markers.js share.js '
                          'tracking.js unified.css context.css tracking.css desk.css'),
    'municipal_resident': 'resident.css map.js sources.js broad.js nearby.js',
}
PUBLIC = {name: 'development/' + folder + '/' + name
          for folder, names in MODULES.items() for name in names.split()}
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data: blob:; connect-src 'self' https://www.govmap.gov.il/api/search-service/autocomplete; "
          "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")


def prepare(site, files, pin):
    from release_assets import assets, page
    routes = {}
    for name, path in PUBLIC.items():
        f = site / path
        raw = f.read_bytes()
        if f.is_symlink() or sha256(raw).hexdigest() != files.get(path):
            raise ValueError('Unverified resident Reader file: ' + name)
        if name == 'index.html':
            for resource in ('resident.css', 'unified.css', 'context.css', 'tracking.css', 'app.js'):
                raw = raw.replace(b'"/' + resource.encode() + b'"', b'"./' + resource.encode() + b'"')
            raw, policy = page(raw, POLICY, pin)
            routes[ROOT] = (raw, [('Content-Type','text/html; charset=utf-8'),
                                 ('Content-Security-Policy',policy)])
        else:
            mime = 'text/javascript' if name.endswith('.js') else 'text/css'
            routes[ROOT+name] = (assets(raw, pin), [('Content-Type',mime+'; charset=utf-8')])
    return routes
