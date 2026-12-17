import json
from time import perf_counter
from urllib.request import Request, urlopen
import os
from pathlib import Path
from urllib.parse import urlsplit

ready=json.loads((Path(os.environ['rt'])/'ready.json').read_bytes())
preview=urlsplit(ready['url'])
if preview.scheme!='http' or preview.hostname!='127.0.0.1' or not preview.port:
    raise ValueError('Local reviewed preview required')
ORIGIN=f'http://127.0.0.1:{preview.port}'
def lookup(q, selected='', version=ready['catalogue']):
    t=perf_counter()
    req=Request(ORIGIN+'/context-api/search-suggestions', json.dumps(dict(query=q,reviewed=selected,catalogue=version)).encode(),
                headers={'Origin':ORIGIN,'Content-Type':'application/json'})
    with urlopen(req,timeout=8) as response:
        row=json.load(response)
    row['ms']=round(1000*(perf_counter()-t),2)
    return row
