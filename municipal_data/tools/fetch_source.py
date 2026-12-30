"""Use a current TLS runtime for HTTP only; document readers stay unchanged."""
import json
import ssl
import sys
from urllib.request import Request,urlopen


request=json.load(sys.stdin)
with urlopen(Request(request['url'],headers=request['headers']),timeout=request['timeout']) as response:
    headers={key:response.headers.get(key) for key in ['Content-Length','Content-Range','ETag','Last-Modified']}
    with open(request['destination'],'wb') as stream:
        while True:
            block=response.read(1024*1024)
            if not block:break
            stream.write(block)
    print(json.dumps({'final_url':response.url,'response_headers':headers,'media':response.headers.get_content_type(),
        'transport_identity':{'python':sys.version,'ssl':ssl.OPENSSL_VERSION}}),flush=True)
