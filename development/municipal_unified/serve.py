"""Unified, loopback-only municipal app over the managed Reader's public gateway."""
from hashlib import sha256
from html import unescape
import json
import re
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from urllib.parse import urlsplit
import notices

HOST = "127.0.0.1"
PORT = 31990
READER = 31982
ACCOUNTS = 31986
ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "municipal_resident"
DEPLOYMENT = ROOT.parent / "municipal_website/deployment/macos"
sys.path.insert(0, str(DEPLOYMENT))
from release_assets import assets, encode_asset

SHELL = "/_account/reader/"
PREVIEW_TAG = re.compile(rb"([?&])__preview=([a-f0-9]{64})$")
READER_STATUS = ROOT.parents[2] / "local-rag/reader-status.json"
ASSETS = {"/resident.css": (BASE / "resident.css", "text/css"),
          "/unified.css": (ROOT / "unified.css", "text/css")}
for module in ("app", "opening", "toolbar", "catalog", "questions", "question-views", "account", "layers", "directory", "desk", "context", "research", "studies", "markers", "share", "tracking"):
    ASSETS["/" + module + ".js"] = (ROOT / (module + ".js"), "text/javascript")
for module in ("map", "sources", "broad", "nearby"):
    ASSETS["/" + module + ".js"] = (BASE / (module + ".js"), "text/javascript")
for sheet in ("desk", "context", "tracking"):
    ASSETS["/" + sheet + ".css"] = (ROOT / (sheet + ".css"), "text/css")

# The frontend files are read directly from the working tree. The managed
# backend serves shared modules from its loaded worker.
VERSION_INPUTS = sorted({file for file, _ in ASSETS.values()} | {
    ROOT / "index.html", DEPLOYMENT / "katzrin.js",
    *(DEPLOYMENT.parents[1] / "updates" / f"resident-guide.{ext}" for ext in ("js", "css")),
})


def asset_version():
    digest = sha256()
    for file in VERSION_INPUTS:
        digest.update(sha256(file.read_bytes()).digest())
    if READER_STATUS.is_file():
        loaded = json.loads(READER_STATUS.read_bytes())["loaded"]
        digest.update(loaded["version"].encode())
    return digest.hexdigest()


# Use the managed Reader's resident dashboard and published resources. Its
# gateway stays responsible for admitting documents, queries and citations.
DASHBOARD = re.compile(
    r"/(?:municipalities/ask|mark\.svg|fonts/assistant-latin\.woff2"
    r"|(?:ask-layout|source-viewer|reader|question-answers)\.(?:css|js)"
    r"|(?:layout|ask-mobile|ask-typography)\.css|research-mode\.js"
    r"|(?:municipality-menu|citizen-guidance)\.(?:json|js)|question-answers\.json"
    r"|progress-timeline/(?:(?:neighborhoods|entity-places|question-previews|decision-map)\.js|timeline\.(?:js|css))"
    r"|context-assets/protocol-map\.(?:js|css)"
    r"|context-api/(?:context|places?|corpus|municipality-document-counts|geo-search)"
    r"|question-source-page|municipalities/api/(?:source|ui/rag-dashboard/narratives/source/[a-zA-Z0-9_.%:~-]+))"
)
READ = re.compile(
    r"/(?:progress-timeline/(?:reviewed\.json|(?:question-header|evidence-map|menu-search|decision-history|"
    r"decision-changes|timeline-background|city-questions|national-statistics|finance|finance-cases|public-duties|duty-records)\.js)"
    r"|reader\.js|api/(?:presentation|resident-content)|_account/session|fonts/assistant-hebrew\.woff2"
    r"|context-api/(?:resident-geography|(?:reader|corpus)-source/doc-[a-f0-9]{20}"
    r"|map-(?:center|config|circle-points|object))"
    r"|vendor/ol\.(?:js|css)|local-osm\.json|govmap-focus\.html"
    r"|(?:map-focus|govmap-focus|local-map|local-geography)\.js)"
)
WRITE = {notices.PREFIX + "preferences", "/context-api/ask", "/_account/katzrin-reader", "/_account/login", "/_account/register", "/_account/logout", "/_account/google"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Don't log resident queries, source URLs or cookies.

    def local(self):
        return (self.headers.get_all("Host") == [f"{HOST}:{PORT}"]
                and self.path.startswith("/") and not self.path.startswith("//")
                and self.headers.get("Sec-Fetch-Site") != "cross-site")

    def reply(self, code, body, kind, extra=()):
        if code == 200 and PREVIEW_TAG.search(self.path.encode()) and urlsplit(self.path).path.endswith((".js", ".css")):
            body, extra = encode_asset(body, extra, self.headers.get("Accept-Encoding", ""))
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        # Only the fingerprinted shared viewer helper is used by both documents.
        pinned = code == 200 and self.path.startswith("/map-focus.js?") and PREVIEW_TAG.search(self.path.encode())
        self.send_header("Cache-Control", "private, max-age=300" if pinned else "private, no-store")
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
        target = self.path
        version = None
        tag = PREVIEW_TAG.search(target.encode()) if path.endswith((".js", ".css")) else None
        if path == SHELL or tag or (path == "/govmap-focus.html" and urlsplit(target).query):
            version = asset_version()
            if tag:
                if tag[2].decode() != version:
                    return self.reply(409, b"", "text/plain")
                target = target[:tag.start()]
        if path in (notices.PREFIX + "state", notices.PREFIX + "preview"):
            return notices.request(self, self.server.notices, f"http://{HOST}:{PORT}")
        if path == "/cities.json":
            return self.cities()
        # Keep the session cookie confined to its original /_account/ path.
        # Never forward it to the archive or broaden its cookie path.
        if path == "/":
            return self.reply(302, b"", "text/plain", [("Location", "/_account/reader/" + self.path[1:])])
        if re.fullmatch(r"/_account/reader/[a-z.-]*", path):
            return self.relay(port=ACCOUNTS, target=path, version=version)
        if path == "/_account/katzrin.js":
            return self.relay(port=ACCOUNTS, target=target, version=version)
        if path in ("/terms", "/privacy"):
            return self.relay()
        if path in ASSETS:
            file, mime = ASSETS[path]
            content = file.read_bytes()
            if version:
                if asset_version() != version:
                    return self.reply(409, b"", "text/plain")
                content = assets(content, version, parameter=b"__preview")
            return self.reply(200, content, mime + "; charset=utf-8", [
                ("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                 "connect-src 'self' https://www.govmap.gov.il/api/search-service/autocomplete; "
                 "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
            ])
        if path == "/progress-timeline/":
            return self.reply(302, b"", "text/plain", [("Location", "/" + self.path[len(path):])])
        if not READ.fullmatch(path) and not DASHBOARD.fullmatch(path):
            return self.send_error(404)
        self.relay(target=target, version=version)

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
        body = self.rfile.read(int(size))
        if self.path == notices.PREFIX + "preferences":
            try:
                fields = json.loads(body)
            except (ValueError, RecursionError):
                return self.send_error(400)
            return notices.request(self, self.server.notices, f"http://{HOST}:{PORT}", fields)
        if self.path.startswith("/_account/"):
            try:
                fields = json.loads(body)
            except (ValueError, RecursionError):
                return self.send_error(400)
            if self.path == "/_account/katzrin-reader":
                if (not isinstance(fields, dict) or set(fields) != {"side","view","search"}
                        or fields["side"] != "current" or not all(isinstance(v,str) for v in fields.values())):
                    return self.send_error(400)
                return self.relay(body, port=ACCOUNTS)
            allowed = set() if self.path in {"/_account/logout", "/_account/google"} else {"email", "password"}
            if not isinstance(fields, dict) or set(fields) != allowed or not all(
                    isinstance(value, str) for value in fields.values()):
                return self.send_error(400)
        self.relay(body)

    def cities(self):
        # Read only the Reader's public directory, without sending account cookies.
        # Other municipalities belong to the archive, never the Katzrin index.
        upstream = HTTPConnection(HOST, READER, timeout=5)
        try:
            upstream.request("GET", "/progress-timeline/")
            response = upstream.getresponse()
            raw = response.read(262144).decode("utf-8", errors="replace")
            meta = re.search(r'<meta name="reader-archive" content="([^"]+)"', raw)
            menu = json.loads(unescape(meta[1])) if response.status == 200 and meta else {}
            directory = {group: {key: name for key, name in menu.get(group, {}).items()
                                 if re.fullmatch(r"municipality-[a-z0-9-]+", key) and isinstance(name, str)}
                         for group in ("reviewed", "documents")}
            return self.reply(200, json.dumps(directory).encode(), "application/json")
        except (OSError, HTTPException, ValueError, AttributeError):
            return self.reply(502, b"{}", "application/json")
        finally:
            upstream.close()

    def relay(self, body=None, *, port=READER, target=None, version=None):
        headers = {k: self.headers[k] for k in ("Accept", "Accept-Encoding", "Cookie", "X-Reader-Search", "X-Municipal-Edition") if k in self.headers}
        dashboard = urlsplit(self.path).path == "/municipalities/ask"
        if dashboard or version:
            headers.pop("Accept-Encoding", None)
        if target == "/_account/reader/":
            headers["X-Reader-Shell"] = "1"
        if body is not None:
            headers.update({"Content-Type": "application/json", "Origin": f"http://{HOST}:{port}"})
        # A full archive text search can outlast other reads. The Reader's
        # public gateway already limits that request to 135 seconds.
        timeout = 140 if urlsplit(self.path).path == "/context-api/corpus" else 35
        upstream = HTTPConnection(HOST, port, timeout=timeout)
        try:
            upstream.request(self.command, target or self.path, body=body, headers=headers)
            res = upstream.getresponse()
            carry = [(k, v) for k, v in res.getheaders() if k.lower() in {
                "content-security-policy", "content-disposition", "set-cookie", "x-municipal-edition",
                "retry-after", "content-encoding", "x-account-refresh-after", "x-municipal-content", "x-municipal-conflicts"
            }]
            content = res.read()
            if version and res.status == 200:
                if asset_version() != version:
                    return self.reply(409, b"", "text/plain")
                content = assets(content, version, parameter=b"__preview")
            if dashboard and res.status == 200:
                # The enclosing application already owns sign-in and search.
                # Leave the dashboard's script and its CSP hash intact.
                # The preview proxy has no diagnostic collector. Keep it private.
                content = re.sub(rb'<script defer src="/_diagnostics/browser\.js(?:\?__release=[a-f0-9]{64})?"></script>', b'', content)
                content = re.sub(rb'<script defer src="/_account/[^"]+"></script>|<link rel="stylesheet" href="/_account/[^"]+">', b'', content)
                content = content.replace(b'</head>', b'<link rel="stylesheet" href="/desk.css"></head>', 1)
            self.reply(res.status, content, res.getheader("Content-Type", "application/octet-stream"), carry)
        except (OSError, HTTPException):
            self.reply(502, json.dumps({"status": "reader_unavailable"}).encode(), "application/json")
        finally:
            upstream.close()


if __name__ == "__main__":
    with ThreadingHTTPServer((HOST, PORT), Handler) as server:
        server.notices = notices.Notices()
        print(f"Unified municipal site on http://{HOST}:{PORT}/ using Reader {READER}", flush=True)
        server.serve_forever()
