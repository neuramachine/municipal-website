"""Optional publisher evidence for issuer checks. This never classifies a document."""

import json
import sqlite3
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from store import ROOT, read_db, sha


class Links(HTMLParser):
    def __init__(self, page, target):
        super().__init__()
        self.page = page
        self.target = target
        self.active = False
        self.labels = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            self.active = bool(href) and unquote(urljoin(self.page, href)) == unquote(self.target)
            if self.active:
                self.labels.append("")

    def handle_endtag(self, tag):
        if tag == "a":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.labels[-1] += data


def archived(path, expected):
    file = Path(path).resolve()
    if (
        not file.is_relative_to((ROOT / "municipal_data").resolve())
        or not file.is_file()
        or file.stat().st_size > 8_000_000
    ):
        raise ValueError("Outside the local archive or oversized")
    raw = file.read_bytes()
    if sha(raw) != expected:
        raise ValueError("Archive changed")
    return json.loads(raw)


def evidence(db, doc):
    """Use the captured publisher anchor, never a search hit or catalogue title."""
    try:
        corpus = db.execute("select value from meta where name='corpus'").fetchone()[0]
        with closing(read_db(corpus)) as source:
            row = source.execute(
                "select metadata_json from documents where id=? and sha256=?", (doc["doc"], doc["sha"])
            ).fetchone()
        meta = json.loads(row[0])
        if not meta.get("download_capture_receipt") or not meta.get("source_catalog_path"):
            return None
        receipt = archived(meta["download_capture_receipt"], meta["download_capture_receipt_sha256"])
        result = receipt["result"]
        url = doc["url"]
        if (
            result["http_status"] != 200
            or result["sha256"] != doc["sha"]
            or not url
            or result["final_url"] != url
            or result["request_url"] != url
        ):
            return None
        posts = archived(meta["source_catalog_path"], meta["source_catalog_sha256"])
        post = posts[meta["source_record_index"]]
        page = post["link"]
        host = urlsplit(url)
        if (
            host.scheme != "https"
            or not host.hostname
            or urlsplit(page).scheme != "https"
            or urlsplit(page).netloc != host.netloc
            or post["id"] != meta["publisher_record_id"]
        ):
            return None
        parser = Links(page, url)
        parser.feed(post["content"]["rendered"])
        parser.close()
        labels = {" ".join(text.split()) for text in parser.labels if text.strip()}
        if len(labels) != 1 or len(next(iter(labels))) > 500:
            return None
        return dict(
            publisher_page=page,
            link_text=labels.pop(),
            document_url=url,
            document_sha256=doc["sha"],
            captured=receipt["at"],
            catalog_sha256=meta["source_catalog_sha256"],
            receipt_sha256=meta["download_capture_receipt_sha256"],
        )
    except (OSError, KeyError, IndexError, ValueError, TypeError, AttributeError, sqlite3.Error):
        # Other collection formats and incomplete archives have no such attestation.
        return None
