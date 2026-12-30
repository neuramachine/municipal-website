"""Pin Reader module graphs, generated styles and same-origin data to one manifest."""
from base64 import b64encode
from hashlib import sha256
import gzip
import re
import json
from pathlib import Path

# These are quoted same-origin JS/CSS paths in the Reader templates and
# modules, including dynamic imports. Do not rewrite external URLs or data.
RESOURCE = re.compile(rb"""(["'])((?:/|\./|\.\./)[a-zA-Z0-9_./-]+\.(?:css|js)(?:\?v=[0-9]+)?)\1""")
TAG = re.compile(rb'([?&])__release=([a-f0-9]{64})$')


def encode_asset(body, headers, accepted):
    """Compress a versioned JS/CSS response before it crosses the origin link."""
    if len(body) < 1024:
        return body, headers
    headers = [*headers, ('Vary', 'Accept-Encoding')]
    if 'gzip' in {item.strip().lower() for item in accepted.split(',')}:
        body = gzip.compress(body, compresslevel=4, mtime=0)
        headers.append(('Content-Encoding', 'gzip'))
    return body, headers


def assets(body, pin, *, parameter=b"__release"):
    def version(match):
        quote, path = match.groups()
        return quote + path + (b'&' if b'?' in path else b'?') + parameter + b'=' + pin.encode() + quote
    return RESOURCE.sub(version, body)


def script_hash(raw):
    return "'sha256-" + b64encode(sha256(raw.replace(b'\r\n', b'\n').replace(b'\r', b'\n')).digest()).decode() + "'"


def page(body, policy, pin):
    # Only replace a previously trusted inline hash. Never bless an arbitrary
    # script found in server-rendered municipal text.
    for script in re.findall(rb'<script>(.*?)</script>', body, re.S):
        policy = policy.replace(script_hash(script), script_hash(assets(script, pin)))
    guard = ("""(() => {
const pin = '%s';
const refresh = () => { window.top.location.reload(); };
if (window.parent !== window && window.parent.readerRelease &&
    window.parent.readerRelease !== pin) { window.stop(); refresh(); return; }
window.readerRelease = pin;
const send = window.fetch.bind(window);
window.fetch = async function(input, init) {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.origin !== location.origin) return send(input, init);
  const request = new Request(input, init);
  request.headers.set('X-Reader-Release', pin);
  const result = await send(request);
  if (result.headers.get('X-Reader-Release') !== pin) {
    refresh();
    throw new Error('Reader release changed');
  }
  return result;
};
window.addEventListener('error', event => {
  const url = event.target?.src || event.target?.href;
  if (url && url.includes('__release=' + pin))
    send('/_account/session').then(r => {
      if (r.headers.get('X-Reader-Release') && r.headers.get('X-Reader-Release') !== pin) refresh();
    }).catch(() => {});
}, true);
})();""" % pin).encode()
    body = assets(body, pin)
    if b'<head>' not in body or 'script-src ' not in policy:
        raise ValueError('Missing Reader script policy')
    return (body.replace(b'<head>', b'<head><script>'+guard+b'</script>', 1),
            policy.replace('script-src ', 'script-src '+script_hash(guard)+' ', 1))


def pin_gateway(gateway, resident):
    # A cold Reader opens many connections together. Serve immutable resources
    # from this worker's verified bytes, without a second TCP connection per file.
    from gateway import ASSETS, READER_ASSETS
    site = resident.parent
    manifest = (site.parent/'release.json').read_bytes()
    gateway.release_pin = sha256(manifest).hexdigest()
    info = json.loads(manifest)
    files = info['files']
    if info.get('unified_reader') is True:
        from unified_site import prepare
        if not all(info.get(k) is True for k in ('reader_only','google_accounts','email_accounts')):
            raise ValueError('Incomplete unified Reader configuration')
        gateway.unified = prepare(site, files, gateway.release_pin)
    types = {'.json':'application/json', '.js':'text/javascript', '.css':'text/css', '.woff2':'font/woff2', '.svg':'image/svg+xml'}
    for url in ASSETS | READER_ASSETS:
        suffix = Path(url).suffix
        if suffix not in types:
            continue
        if url in READER_ASSETS:
            name = 'development/municipal_reader/site'+url
        elif url.startswith('/context-assets/'):
            name = 'development/municipal_context_map/web/'+Path(url).name
        else:
            name = 'development/municipal_website/site'+url
        if name not in files:
            raise RuntimeError('Unregistered Reader resource '+name)
        raw = (site/name).read_bytes()
        if sha256(raw).hexdigest() != files[name]:
            raise RuntimeError('Reader asset integrity mismatch')
        pinned = assets(raw, gateway.release_pin) if suffix in ('.js','.css') else raw
        gateway.pinned_assets[url] = (types[suffix], raw, pinned)
