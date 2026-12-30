"""Read official publisher indexes and record their public attachment links."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from fcntl import LOCK_EX, flock
from hashlib import sha256
from pathlib import Path
import json
import re
import shutil
import sqlite3
import sys
from urllib.parse import quote, urlsplit

from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[2]
sys.path.insert(0, str(DATA / "tools"))
import collect_2020 as collection
import document_links_2020 as published_links

OFFICIAL_PRIORITY = re.compile(r"תקציב|כספים|כספי|ארנונה|ת[כק]ני(?:ת|ות)|תכנו(?:ן|ני)|פרוטוקול|דו[״\"']?ח|budget|financial|planning|ميزانية|تقارير", re.I)


def transient_failure(message):
    if not message:
        return False
    if message.startswith("RuntimeError: Disk reserve below 25 GB;"):
        return shutil.disk_usage(collection.OUT).free >= collection.DOWNLOAD_DISK_RESERVE
    return bool("timed out" in message.lower() or re.search(r"HTTP Error 50[0234]\b", message))


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    with path.open("x") as file:
        json.dump(obj, file, ensure_ascii=False, indent=2)
        file.write("\n")


def host(url):
    return (urlsplit(url).hostname or "").removeprefix("www.")


def allowed(url, hostname):
    h = host(url)
    return h == hostname or h.endswith("." + hostname)


def title(hit):
    return BeautifulSoup(hit.get("title", ""), "html.parser").get_text(" ", strip=True)


def queue(sites, known_urls):
    brave = DATA / "expansion_2020/brave"
    seed = []
    for city in sites:
        term = f"thin-directory-30-public-docs-finance-planning-{city['authority_code']}"
        receipt = brave / (term + ".receipt.json")
        result = brave / (term + ".json")
        assert read(receipt)["status"] == "success", receipt
        domain = host(city["site"])
        pages, files, captured_leads = [], [], []
        for hit in read(result).get("web", {}).get("results", []):
            url = hit.get("url", "")
            if not url.startswith(("http://", "https://")) or not allowed(url, domain):
                continue
            val = collection.canonical(url)
            if collection.ASSET.search(val) or collection.IMAGE.search(val):
                continue
            label = title(hit)
            kind = "attachment" if collection.FILE.search(val) else "publisher_page"
            item = {"city": city["municipality"], "url": val, "title_hint": label, "domain": domain,
                    "route": kind, "search_receipt": str(receipt), "known_exact_url": val in known_urls}
            captured_leads.append(item)
            if kind == "publisher_page":
                pages.append(item)
            elif val not in known_urls:
                files.append(item)
        save(HERE / "search-leads" / (str(city["authority_code"]) + ".json"), captured_leads)
        pages.sort(key=lambda p: (not bool(OFFICIAL_PRIORITY.search(p["title_hint"])),
                                  not any(term in p["title_hint"] for term in ("תקציב", "דוחות", "הנדסה", "תכנון"))))
        files.sort(key=lambda p: not bool(OFFICIAL_PRIORITY.search(p["title_hint"])))
        first = (pages[:2] + files[:2]) or [
            {"city": city["municipality"], "url": city["site"], "title_hint": "", "domain": domain,
             "route": "publisher_page", "search_receipt": str(receipt), "known_exact_url": False}
        ]
        seed.extend({p["url"]:p for p in first}.values())
    return seed


def fetch(item, *, retry_transient=False, retry_transport=False):
    original_url = item["url"]
    transport_url = quote(original_url, safe=":/?#[]@!$&'()*+,;=%")
    if transport_url != original_url:
        # Keep the publisher's address with the encoded HTTP request and reuse cached deliveries.
        item = {**item, "url": transport_url, "publisher_url_before_encoding": original_url}
    ident = sha256((item["city"] + "\n" + item["url"]).encode()).hexdigest()[:24]
    receipt = HERE / "captures" / (ident + ".json")
    # The underlying downloader uses a shared partial file for each URL.
    # Serialize matching captures before either worker opens that file.
    lock = receipt.parent / f".capture-{int(ident[:2], 16) % 32:02d}.lock"
    with lock.open("a") as file:
        flock(file, LOCK_EX)
        if receipt.exists():
            prior = read(receipt)
            failure = prior["failure"] or ""
            interrupted = failure.startswith("FileNotFoundError:") and failure.endswith(".partial'")
            if retry_transient and transient_failure(failure):
                item = {**item, "prior_transient_failure_receipt": str(receipt)}
                receipt = receipt.with_name(f"{receipt.stem}-transient-retry.json")
            elif retry_transport and "fallback deferred: before-body media scope check required" in failure:
                item = {**item, "prior_transport_failure_receipt": str(receipt)}
                receipt = receipt.with_name(f"{receipt.stem}-verified-transport-retry.json")
            elif interrupted:
                # Preserve the interrupted capture and allow one retry under the lock.
                item = {**item, "prior_partial_file_failure_receipt": str(receipt)}
                receipt = receipt.with_name(f"{receipt.stem}-retry.json")
                if receipt.exists():
                    prior = read(receipt)
                    if retry_transient and transient_failure(prior["failure"]):
                        item = {**item, "prior_transient_failure_receipt": str(receipt)}
                        receipt = receipt.with_name(f"{ident}-transient-retry.json")
            else:
                return prior
        return fetch_locked(item, receipt)


def fetch_locked(item, receipt):
    if receipt.exists():
        return read(receipt)
    _, hit, failure = collection.fetch(item, reject_media_prefixes=("image/", "video/", "audio/", "font/"))
    at = collection.now()
    output = {"lead": item, "observed_at": at, "capture": hit, "failure": failure,
              "capture_receipt": str(receipt), "public_attachment_links": []}
    if failure or hit.get("body_skipped") or not hit.get("path"):
        save(receipt, output)
        return output
    if hit.get("media") in ("text/html", "application/xhtml+xml"):
        raw = Path(hit["path"]).read_bytes()
        if allowed(hit["final_url"], item["domain"]):
            try:
                published = published_links.extract(raw, hit["final_url"], [item["domain"]])
            except ValueError as exc:
                output["link_extraction_failure"] = str(exc)
            else:
                output["publisher_page_title"] = published["page_title"]
                output["public_attachment_links"] = [
                    doc for doc in published["items"]
                    if doc["route_kind"] in ("file", "attachment_external")
                    and not collection.IMAGE.search(doc["resolved_url"])
                    and not collection.ASSET.search(doc["resolved_url"])
                ]
    save(receipt, output)
    return output


def main():
    scope = read(HERE / "scope.json")
    with closing(sqlite3.connect(collection.DB.as_uri() + "?mode=ro", uri=True)) as db:
        known_urls = {collection.canonical(u) for (u,) in db.execute("SELECT url FROM source_urls")
                      if u.startswith(("https://","http://"))}
    for name in ("captures", "search-leads"):
        (HERE / name).mkdir(exist_ok=True)
    rows = queue(scope["sites"], known_urls)
    save(HERE / "official-seeds.json", rows)
    with ThreadPoolExecutor(max_workers=6) as worker:
        results = list(worker.map(fetch, rows))
    counts = Counter("failed" if row["failure"] else "skipped_media" if row["capture"].get("body_skipped")
                     else row["lead"]["route"] for row in results)
    save(HERE / "official-seed-results.json", {"counts": dict(counts), "captures": [
        {"city": r["lead"]["city"], "url": r["lead"]["url"], "receipt": r["capture_receipt"],
         "public_attachment_count": len(r["public_attachment_links"]), "failure": r["failure"]}
        for r in results
    ]})
    print("official publisher seed captures", dict(counts), "literal linked attachments",
          sum(len(r["public_attachment_links"]) for r in results), flush=True)


if __name__ == "__main__":
    main()
