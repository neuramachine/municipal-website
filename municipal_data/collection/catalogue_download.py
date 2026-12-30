"""Anonymous access check for a file already identified in a public catalogue.

Only run during an online file collection. Replay and archive verification use
the durable receipt and never perform a network request.
"""
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urlsplit

import checkpoint_publication as historical
import delegated_storage as storage
import intake
import ledger as L


def _request(url, origin, limit, *, file=False):
    """One exact HTTPS request. No cookies, credentials, redirects or persistent URL."""
    L.running()
    u=urlsplit(url)
    public=storage.public(url)
    L.require(not u.fragment and historical._https(public),'Expected a public catalogue route')
    intake.check_public(public,[u.hostname])
    headers={'Origin':origin,'Referer':origin+'/','User-Agent':intake.UA}
    with closing(HTTPSConnection(u.hostname,timeout=45 if file else 15)) as connection:
        connection.request('GET',u.path+('?'+u.query if u.query else ''),headers=headers)
        with connection.getresponse() as response:
            L.require(response.status==200,'Public catalogue request did not succeed')
            size=int(response.getheader('Content-Length') or 0)
            if file:
                L.require(size==limit,'Catalogue file size changed')
                return intake.read_body(response,'file',size),response.headers.get_content_type()
            L.require(0<=size<=limit,'Catalogue reply too large')
            data=response.read(limit+1)
            L.require(0<len(data)<=limit and (not size or len(data)==size),'Incomplete catalogue reply')
            return data,None


def _visible(identity,transfer):
    location=shutil.which('node')
    L.require(location,'The catalogue guest viewer requires Node and Playwright.')
    node=Path(location)
    env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR','LANG','NODE_PATH','PLAYWRIGHT_BROWSERS_PATH')
         if k in os.environ}
    env.setdefault('NODE_PATH',str(node.parent.parent/'lib/node_modules'))
    request=dict(identity,filename=transfer['publisher_filename'],bytes=transfer['bytes'],media=transfer['media'])
    check=subprocess.run([node,Path(__file__).with_name('catalogue_view.cjs')],input=L.encode(request).encode(),
                         env=env,timeout=52,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True)
    return json.loads(check.stdout)


def _observe(db,item,link):
    identity,transfer,_,_=historical.catalogue_record(db,item,link)
    portal=urlsplit(identity['listing'])
    api=urlsplit(identity['endpoint'])
    L.require(portal.path=='/' and portal.hostname.partition('.')[2]==api.hostname.partition('.')[2]
              and api.hostname.count('.')>=2
              and 0<item['size']<=L.NORMAL_BYTES
              and storage.automatic_target(db,item['city'],identity['final_url']),
              'Unverified catalogue protocol or delivery location')
    origin='https://'+portal.hostname
    intake.check_public(origin+'/',[portal.hostname])
    intake.check_public(identity['endpoint'],[api.hostname])
    hashes=_visible(identity,transfer)
    route,_=_request(identity['endpoint'],origin,4096)
    target=json.loads(route)
    L.require(not urlsplit(target).fragment and storage.public(target)==identity['final_url'],
              'Changed catalogue destination')
    payload,media=_request(target,origin,item['size'],file=True)
    L.require(media==item['media'] and len(payload)==item['size'] and L.sha(payload)==item['sha'],
              'Public file differs from the saved original')
    return dict(identity,guest=hashes,route_sha256=L.sha(route),target_sha256=L.sha(target.encode()),
                http_status=200,body_sha256=item['sha'],bytes=len(payload),authentication='none',
                request_method='GET',observed_at=datetime.now(timezone.utc).isoformat(),received_media=media)


def verify(db,item,link):
    try:
        guest=_observe(db,item,link)
        return historical.catalogue_check(db,item,link,guest)
    except Exception:
        # Network exceptions can contain a temporary signed URL.
        L.running()
        raise ValueError('Could not confirm anonymous access to the exact catalogue file.') from None
