"""Survey official register seeds and compare literal document links with SQLite."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
STOP = HERE.parents[1] / "thin-business-directories" / "STOP"
SPEC = spec_from_file_location("official_capture", HERE.parent / "capture-official-pages.py")
capture = module_from_spec(SPEC)
SPEC.loader.exec_module(capture)

REGISTER_CUES = {
    "protocols": re.compile(r"protocol|minutes|פרוטוקול|ישיבות (?:מועצה|מליאה)|محاضر|جلسات|بروتوكول|اجتماعات? المجلس", re.I),
    "finance": re.compile(r"budget|financ|תקציב|דוחות כספיים|דוחות לתושב|ميزاني|مالية", re.I),
    "planning": re.compile(r"planning|handasa|הנדסה|תכנון|הפקדה|تخطيط|هندسة", re.I),
    "work_plans": re.compile(r"work[ -]?plans?|action plans?|ת[כק]ני(?:ת|ות)[ -]+עבודה|خطط العمل|خطة عمل", re.I),
    "procurement": re.compile(r"tenders?|מכרזים|קולות קוראים|مناقص", re.I),
    "audit": re.compile(r"audit|מבקר|דוחות ביקורת|مراقب", re.I),
}
YEARS = re.compile(r"(?<![0-9])(?:19[0-9]{2}|20[0-2][0-9])(?![0-9])")
NUMERIC_UPLOAD_NAME = re.compile(r"^\d{9,11}(?:\.\d+)?\.[A-Za-z0-9]+$")
MEDIA = {"text/html", "application/xhtml+xml"}


def running():
    if STOP.exists():
        raise SystemExit(42)


def transport(url):
    return quote(url, safe=":/?#[]@!$&'()*+,;=%")


def register_types(label, url):
    cue = label + " " + unquote(urlsplit(url).path)
    return [family for family, pattern in REGISTER_CUES.items() if pattern.search(cue)]


def locator_families(location, attachment_url):
    literal = location["literal_link"]["publisher_link_text"]
    row = location["publication_row"] or literal
    families = register_types(row, attachment_url)
    if not families and location.get("publisher_page"):
        families = register_types(location.get("publisher_title", ""), location["publisher_page"])
    return families


def locator_year_clues(location):
    literal = location["literal_link"]["publisher_link_text"]
    years = YEARS.findall(literal) or YEARS.findall(location["publication_row"])
    if not years and location.get("publisher_page"):
        # A generic attachment label can sit on a detail page whose title contains the date.
        years = YEARS.findall(location.get("publisher_title", "")) or url_year_cues(location["publisher_page"])
    return years


def url_year_cues(url):
    path = unquote(urlsplit(url).path)
    if NUMERIC_UPLOAD_NAME.fullmatch(path.rsplit("/", 1)[-1]):
        path = path.rsplit("/", 1)[0]
    return YEARS.findall(path)


def navigation(url, domain):
    parts = urlsplit(url)
    return (parts.scheme in {"http", "https"} and capture.allowed(url, domain)
            and not capture.collection.FILE.search(url)
            and not capture.collection.IMAGE.search(url)
            and not capture.collection.ASSET.search(url)
            and "preview=" not in parts.query)


def fetch(city, domain, url, label, source):
    running()
    return capture.fetch({"city": city, "domain": domain, "url": url, "title_hint": label,
                          "route": "publisher_page", "discovery_evidence": source})


def child_links(record, domain, register_context=()):
    delivery = record.get("capture") or {}
    if delivery.get("media") not in MEDIA or not delivery.get("path"):
        return [], {}
    page = BeautifulSoup(Path(delivery["path"]).read_bytes(), "html.parser")
    origin = delivery["final_url"]
    base = urljoin(origin, page.base.get("href", "")) if page.base else origin
    children, contexts = [], {}
    page_families = register_context or register_types(record.get("publisher_page_title") or "", origin)
    for tag in page.select("a[href],iframe[src]"):
        literal = tag.get("href") or tag.get("src")
        url = urljoin(base, literal)
        label = tag.get_text(" ", strip=True) or tag.get("title", "")
        if tag.name == "a" and capture.collection.FILE.search(url):
            parent = tag.find_parent("tr") or tag.parent
            row = parent.get_text(" ", strip=True)[:500]
            contexts.setdefault(transport(url), row)
        if not navigation(url, domain):
            continue
        frame = tag.name == "iframe" and "filebrowser" in urlsplit(url).path
        folder = "filebrowser" in urlsplit(url).path and "sub=" in urlsplit(url).query
        years = [int(y) for y in YEARS.findall(label)]
        families = register_types(label, url)
        relation = set(tag.get("rel") or ())
        classes = set(tag.get("class") or ())
        pagination = bool(page_families and (
            relation.intersection({"next", "prev"}) or "page-numbers" in classes
        ))
        if pagination:
            families = sorted(set(families) | set(page_families))
        if frame or pagination or (folder and any(y >= 2020 for y in years)) or (families and label):
            children.append({"url": url, "label": label, "literal": literal, "html_base": base,
                             "register_families": families, "folder": frame or folder or pagination,
                             "pagination": pagination,
                             "parent_receipt": record["capture_receipt"]})
    return children, contexts


def survey(authority, output, followup=False):
    running()
    code, city = authority["authority_code"], authority["municipality"]
    path = output / f"{code}.json"
    if path.exists():
        return
    home = authority["official_route"]["url"]
    domain = capture.host(home)
    discovery_path = HERE / f"discovery-{code}.json"
    discovery = capture.read(discovery_path) if discovery_path.exists() else {}
    gap_path = HERE / f"gap-discovery-{code}.json"
    gap = capture.read(gap_path) if followup and gap_path.exists() else {}
    # One seed per family plus the authority homepage provides evidence for the
    # first register pass. The saved child queue supports subsequent passes.
    seeds = {home: ("Official authority homepage", authority["official_route"]["source_evidence"])}
    covered = set()
    for search in (discovery, gap):
        for hit in search.get("hits", []):
            url, label = hit["url"], hit["title"]
            families = set(register_types(label, url))
            if navigation(url, domain) and (families - covered or (followup and families)):
                seeds[url] = label, search["brave_receipt"]
                covered.update(families)
    results, queue, links = [], {}, {}
    visited = set()
    if followup:
        prior = capture.read(HERE / "authority-register-survey" / path.name)
        results.extend(prior["publisher_pages"])
        visited.update(transport(row["request_url"]) for row in results)
        links.update((row["url"], row) for row in prior["document_links"])
        queue.update((row["url"], row) for row in prior["unvisited_register_routes"])

    def read_page(url, label, source):
        record = fetch(city, domain, url, label, source)
        children, context = child_links(record, domain)
        for child in children:
            queue.setdefault(child["url"], child)
        for item in record["public_attachment_links"]:
            u = transport(item["resolved_url"])
            row = context.get(u, "")
            locator = {"publisher_page": (record.get("capture") or {}).get("final_url"),
                       "publisher_title": record.get("publisher_page_title") or "",
                       "publisher_receipt": record["capture_receipt"], "literal_link": item,
                       "publication_row": row}
            entry = links.setdefault(u, {"url": u, "locators": []})
            if locator not in entry["locators"]:
                entry["locators"].append(locator)
        hit = record.get("capture") or {}
        results.append({"request_url": url, "title": label,
                        "capture_receipt": record["capture_receipt"], "failure": record["failure"],
                        "media": hit.get("media"), "status": hit.get("http_status"),
                        "attachment_count": len(record["public_attachment_links"])})

    for url, (label, source) in seeds.items():
        u = transport(url)
        if u not in visited:
            read_page(url, label, source)
            visited.add(u)
    seen_families = set(covered)
    for _ in range(2):
        selected = []
        routes = list(queue.items())
        if followup:
            routes.sort(key=lambda pair: (
                not pair[1]["folder"],
                not bool(set(pair[1]["register_families"]) & {"protocols", "finance"}),
                not any(int(y) >= 2023 for y in YEARS.findall(pair[1]["label"])),
                len(pair[0]),
            ))
        for url, row in routes:
            families = set(row["register_families"])
            if transport(url) in visited or (not followup and not row["folder"] and not families - seen_families):
                continue
            selected.append(row)
            visited.add(transport(url))
            seen_families.update(families)
            if followup and len(selected) == 12:
                break
        for row in selected:
            read_page(row["url"], row["label"], row)

    with sqlite3.connect(capture.collection.DB.as_uri() + "?mode=ro", uri=True) as db:
        for url, entry in links.items():
            known = db.execute(
                "SELECT d.id,d.municipality,d.text_pages,d.retrieval_status FROM source_urls s "
                "JOIN documents d ON d.id=s.document_id WHERE s.url=?", (url,),
            ).fetchone()
            entry["exact_archive_binding"] = known
            cues = set()
            for row in entry["locators"]:
                cues.update(YEARS.findall(row["publication_row"]))
                cues.update(YEARS.findall(row["literal_link"]["publisher_link_text"]))
            entry["register_year_cues"] = sorted(cues or set(url_year_cues(url)))

    running()
    capture.save(path, {"municipality": city, "authority_code": code, "homepage": home,
                        "search_receipt": discovery.get("brave_receipt"), "gap_search_receipt": gap.get("brave_receipt"),
                        "publisher_pages": results,
                        "unvisited_register_routes": [x for u, x in queue.items() if transport(u) not in visited],
                        "document_links": list(links.values())})
    bound = sum(bool(x["exact_archive_binding"]) for x in links.values())
    print(city, len(results), "routes,", len(links), "links,", bound, "known", flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--followup", action="store_true")
    args = parser.parse_args()
    running()
    output = HERE / ("authority-register-followup" if args.followup else "authority-register-survey")
    output.mkdir(exist_ok=True)
    items = [x for x in capture.read(HERE / "authority-baseline.json")["items"]
             if x["collection_decision"] == "collect" and not (output / f"{x['authority_code']}.json").exists()]
    if args.followup:
        prior = HERE / "authority-register-survey"
        items.sort(key=lambda row: bool(capture.read(prior / f"{row['authority_code']}.json")["document_links"]))
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for _ in pool.map(lambda row: survey(row, output, args.followup), items[:args.limit]):
            pass


if __name__ == "__main__":
    main()
