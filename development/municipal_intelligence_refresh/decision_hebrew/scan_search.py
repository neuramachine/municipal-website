"""Look up locations locally. Only original pixels cross the evidence boundary."""
from contextlib import nullcontext
from difflib import SequenceMatcher
from functools import lru_cache
import json
import re
import sqlite3
import sys

from .evidence import ROOT, WORK, digest, encode, normal, require

COLLECTION = ROOT / "municipal_data/collection"


@lru_cache(maxsize=1)
def collection():
    # Collection's command-line modules use sibling imports.
    sys.path.insert(0, str(COLLECTION))
    try:
        import local_ocr
    finally:
        sys.path.remove(str(COLLECTION))
    for module in (local_ocr, local_ocr.worker, local_ocr.L):
        require((COLLECTION / (module.__name__ + ".py")).samefile(module.__file__),
                "Unexpected scan search module")
    return local_ocr


def lines(ocr, page):
    w, h = page["width"], page["height"]
    result = []
    for line in ocr.usable(page):
        left, top, right, bottom = line["box"]
        require(0 <= left < right <= w and 0 <= top < bottom <= h, "Invalid scan location")
        # Keep separate cells separate. The view includes the row, margins and
        # adjacent lines, so a match in a table never assigns a value to an owner.
        result.append([normal(line["text"]), round(500 * (top + bottom) / h)])
    return result


def prepare(src):
    lock = getattr(src, "pdf_lock", nullcontext())
    work = getattr(src, "scan_work", None)
    check = getattr(src, "scan_check", lambda: None)
    ocr = collection()
    with lock:
        wanted = list(ocr.scans(src.pdf))
    if not wanted:
        return {}
    pages = {str(n): dict(via="unavailable", lines=[]) for n in wanted}
    index = ocr.database()
    # An explicitly redirected run must never populate the operational index.
    # Test harnesses can also supply their own Collection state for both desks.
    isolated = work and work.resolve() not in (WORK, ROOT / "runs/municipal_decisions")
    if isolated and index == ocr.DEFAULT_INDEX:
        index = work / "scan-search.sqlite3"

    def receive(n, page, via):
        pages[str(n)] = dict(via=via, lines=lines(ocr, page))

    try:
        ocr.read_scans(src.pdf, src.info["sha256"], wanted, check=check, render_lock=lock,
                       original=src.info["source"] if work else None, index=index, receive=receive)
    except (OSError, RuntimeError, ValueError, sqlite3.Error, KeyError, TypeError):
        pass  # Unavailable locators never suppress inspection of the original.
    return dict(version=ocr.worker.VERSION, pages=pages)


def pin(src, db):
    """Resume uses the identical locator map, even if OCR has since been improved."""
    doc = src.info["document"]
    db.execute("CREATE TABLE IF NOT EXISTS scan_snapshot(doc TEXT PRIMARY KEY, data TEXT, sha TEXT)")
    saved = db.execute("SELECT data,sha FROM scan_snapshot WHERE doc=?", (doc,)).fetchone()
    if saved:
        require(digest(encode([src.info, saved[0]]).encode()) == saved[1], "Changed scan snapshot")
        snapshot = json.loads(saved[0])
        if hasattr(src, "scan"):
            require(src.scan == snapshot, "Different scan snapshot for the paired readers")
        src.scan = snapshot
        return
    if not hasattr(src, "scan"):
        try:
            src.scan = prepare(src)
        except (ImportError, AttributeError, OSError, ValueError, RuntimeError, sqlite3.Error):
            src.scan = dict(unavailable=True)
        for page, hints in getattr(src, "scan_hints", {}).items():
            pages = src.scan.setdefault("pages", {})
            if not pages.get(str(page), {}).get("lines"):
                pages[str(page)] = dict(via="catalogue", lines=[
                    [normal(s), None] for s in hints.splitlines() if s.strip()])
    data = encode(src.scan)
    with db:
        db.execute("INSERT INTO scan_snapshot VALUES(?,?,?)",
                   (doc, data, digest(encode([src.info, data]).encode())))


def summary(src):
    scan = getattr(src, "scan", {})
    if scan:
        return dict(version=scan.get("version"), pages=[
            dict(page=int(n), via=row["via"], lines=len(row["lines"]))
            for n,row in scan.get("pages", {}).items()], searches=[])


def box(src, page, index):
    items = getattr(src, "scan", {}).get("pages", {}).get(str(page), {}).get("lines", [])
    require(1 <= index <= len(items), "Unknown scan location")
    y = items[index-1][1]
    require(y is not None, "Scan location has no geometry")
    return [0, max(0, y-72), 1000, min(1000, y+72)]


def hits(scan, term):
    """Rank whole matches before shared words and nearby spellings. Never infer a fact."""
    term = normal(term).casefold()
    if not term or len(term) > 80:
        return []
    try:
        pattern, _ = collection().scan_pattern(term)
    except (ImportError, OSError, ValueError):
        pattern = None
    words = set(re.findall(r"[א-ת]{3,}", term))
    result = []
    for n, row in scan.get("pages", {}).items():
        for i, (text, y) in enumerate(row["lines"], 1):
            tokens = set(re.findall(r"[א-ת]{3,}", text)) if words else set()
            if (pattern.search(text) if pattern else term in text.casefold()):
                rank = 0
            elif words & tokens:
                rank = 1
            elif any(min(len(a), len(b)) >= 4 and abs(len(a)-len(b)) <= 1 and
                     SequenceMatcher(None, a, b).ratio() >= .8 for a in words for b in tokens):
                rank = 2
            else:
                continue
            result.append((rank, int(n), i, y))
    return sorted(result)


def search(src, terms, pages, regions, *, limit=4):
    """Interleave queries, de-duplicate nearby strips and stay inside the existing view budget."""
    scan = getattr(src, "scan", {})
    found = []
    for term in list(dict.fromkeys(terms))[:6]:
        matches = hits(scan, term)
        found.append(dict(term=term, matches=len(matches), views=[], candidates=matches))
    used = []
    for _ in range(2):
        for query in found:
            for _, n, i, y in query["candidates"]:
                if n not in pages and len(pages) >= 16:
                    continue
                if y is None:
                    key = f"p{n}.image"
                    if key in query["views"]:
                        continue
                    pages.add(n)
                    query["views"].append(key)
                    break
                key = f"p{n}.zoom{i}"
                nearby = next((r for p, pos, r in used if p == n and abs(pos-y) < 45), None)
                if nearby:
                    if nearby not in query["views"]:
                        query["views"].append(nearby)
                        break
                    continue
                if len(used) >= limit or len(regions) >= 9:
                    continue
                pages.add(n)
                regions.add(key)
                query["views"].append(key)
                used.append((n, y, key))
                break
    for query in found:
        candidates = query.pop("candidates")
        if not query["views"] and candidates:
            # All crops already committed to cited evidence. Point to the
            # matching page if present instead of treating this as a miss.
            n = next((n for _,n,_,_ in candidates if n in pages), None)
            if n:
                query["views"].append(f"p{n}.image")
    return found


def row_context(src, requested, regions):
    """Consecutive grid crops can cut a line in two. Find its full-width original."""
    bands = {}
    for ref in set(requested):
        m = re.fullmatch(r"p([1-9]\d*)\.region([1-9])", ref)
        if m and ref in regions:
            band = (m[1], (int(m[2])-1)//3)
            bands.setdefault(band, []).append(ref)
    for (n, row), refs in sorted(bands.items()):
        if len(refs) < 2 or len(regions) >= 9:
            continue
        lines = src.scan["pages"].get(n, {}).get("lines", [])
        center = (row + .5) * 1000/3
        nearest = min(((abs(y-center), i) for i, (_, y) in enumerate(lines, 1)
                       if y is not None and abs(y-center) <= 150), default=None)
        if nearest:
            key = f"p{n}.zoom{nearest[1]}"
            regions.add(key)
            yield dict(across=sorted(refs), matches=1, views=[key])


def corroborate(entries):
    """Only after the blind readings, look for material values elsewhere on the scans."""
    for entry in entries.values():
        if entry["error"]:
            continue
        row = entry["raw"]
        if row["kind"] == "decision":
            money = row.get("money")
            if isinstance(money, dict):
                for amount in money.get("amounts", []):
                    if isinstance(amount.get("number"), str):
                        yield amount["number"]
            for item in row.get("details") or []:
                if item.get("kind") in ("person", "location", "organization") and item.get("value"):
                    yield item["value"][:80]
    for entry in entries.values():
        if entry["error"]:
            continue
        row = entry["raw"]
        for d in row.get("dates") or ([row["date"]] if row.get("date") else []):
            if isinstance(d, dict) and re.fullmatch(r"\d{4}-\d\d-\d\d", str(d.get("value"))):
                year, month, day = d["value"].split("-")
                yield f"{day}/{month}/{year}"
                yield f"{day}/{month}/{year[-2:]}"
