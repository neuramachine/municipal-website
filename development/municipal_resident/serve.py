"""Separate, loopback-only resident UI over the managed Reader's public gateway."""
import json
import re
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HOST = "127.0.0.1"
PORT = 31989
READER = 31982
ROOT = Path(__file__).resolve().parent
ASSETS = {"/": ("index.html", "text/html"), "/resident.css": ("resident.css", "text/css")}
for module in ("resident", "map", "catalog", "questions", "sources", "broad", "nearby"):
    ASSETS["/" + module + ".js"] = (module + ".js", "text/javascript")
READ = re.compile(
    r"/(?:progress-timeline/(?:reviewed\.json|(?:question-header|evidence-map|menu-search|decision-history|"
    r"decision-changes|change-cases|timeline-background|city-questions|national-statistics)\.js)"
    r"|reader\.js|api/presentation|_account/session|fonts/assistant-hebrew\.woff2"
    r"|context-api/(?:resident-geography|(?:reader|corpus)-source/doc-[a-f0-9]{20}"
    r"|map-(?:center|config|circle-points|object))"
    r"|vendor/ol\.(?:js|css)|local-osm\.json|govmap-focus\.html"
    r"|(?:map-focus|govmap-focus|local-map|local-geography)\.js)"
)
WRITE = {"/context-api/ask", "/context-api/search-suggestions"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Don't log resident queries, source URLs or cookies.

    def local(self):
        return (self.headers.get_all("Host") == [f"{HOST}:{PORT}"]
                and self.path.startswith("/") and not self.path.startswith("//")
                and self.headers.get("Sec-Fetch-Site") != "cross-site")

    def reply(self, code, body, kind, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            pass

    def do_GET(self):
        if not self.local():
            return self.send_error(403)
        path = urlsplit(self.path).path
        if path in ASSETS:
            file, mime = ASSETS[path]
            return self.reply(200, (ROOT / file).read_bytes(), mime + "; charset=utf-8", [
                ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                 "connect-src 'self' https://www.govmap.gov.il/api/search-service/autocomplete; "
                 "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
            ])
        if not READ.fullmatch(path):
            return self.send_error(404)
        self.relay()

    def do_POST(self):
        if (not self.local() or self.path not in WRITE
                or self.headers.get_all("Origin") != [f"http://{HOST}:{PORT}"]
                or len(self.headers.get_all("Content-Length", [])) != 1
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding")):
            return self.send_error(403)
        size = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,4}", size) or not 1 <= int(size) <= 8192:
            return self.send_error(413)
        self.relay(self.rfile.read(int(size)))

    def relay(self, body=None):
        headers = {k: self.headers[k] for k in ("Accept", "Accept-Encoding", "Cookie", "X-Reader-Search") if k in self.headers}
        if body is not None:
            headers.update({"Content-Type": "application/json", "Origin": f"http://{HOST}:{READER}"})
        upstream = HTTPConnection(HOST, READER, timeout=35)
        try:
            upstream.request(self.command, self.path, body=body, headers=headers)
            res = upstream.getresponse()
            carry = [(k, v) for k, v in res.getheaders() if k.lower() in {
                "content-security-policy", "content-disposition", "set-cookie", "x-municipal-edition",
                "retry-after", "content-encoding", "x-account-refresh-after"
            }]
            self.reply(res.status, res.read(), res.getheader("Content-Type", "application/octet-stream"), carry)
        except (OSError, HTTPException):
            self.reply(502, json.dumps({"status": "reader_unavailable"}).encode(), "application/json")
        finally:
            upstream.close()


if __name__ == "__main__":
    with ThreadingHTTPServer((HOST, PORT), Handler) as server:
        print(f"Resident site on http://{HOST}:{PORT}/ using Reader {READER}", flush=True)
        server.serve_forever()
