"""Discover leads on cited Hebrew PDF pages. Association with the selected
agenda item, place identity and coordinates require separate source review."""

import hashlib
import json
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import pymupdf
from municipal_assets import registered_asset

ROOT = Path(__file__).resolve().parent
HOUSE = re.compile(r"[1-9]\d{0,3}[א-ת]?\Z")


def tokens(text):
    # PDF text extraction can join the street to the house number.
    text = re.sub(r"(?<=[א-ת])(?=\d)|(?<=\d)(?=[א-ת]{2})", " ", text)
    text = re.sub(r"(?<=\d)[./,־-](?=\d)", "_", text)
    return re.findall(r"\w+", re.sub("[\u05b0-\u05c7\"״׳']", "", text))


class SourceScan:
    def __init__(self, graph):
        self.index = defaultdict(lambda: defaultdict(list))
        self.lengths = defaultdict(set)
        source_bytes = (ROOT / "directory.json").read_bytes()
        self.directory_hash = hashlib.sha256(source_bytes).hexdigest()
        for city, directory in json.loads(source_bytes).items():
            for name in directory["streets"]:
                self.add(city, name, "street", directory["sources"][0])
            for name, url in directory["sites"]:
                self.add(city, name, "facility", url)
        for city, feature, payload in graph.execute(
            "SELECT city,feature_id,place FROM decision_map_bindings WHERE feature_id IS NOT NULL"
        ):
            place = json.loads(payload)
            for name in [place["name_he"], *place.get("aliases", [])]:
                self.add(city, name, "known_place", feature)

    def add(self, city, name, kind, ref):
        words = tuple(tokens(name))
        if not words or (kind != "street" and len(words) < 2):
            return
        self.index[city][words].append((kind, name, ref))
        self.lengths[city].add(len(words))

    def line_hits(self, city, line):
        words = tokens(line)
        for start, word in enumerate(words):
            for n in self.lengths[city]:
                end = start + n
                if end > len(words):
                    continue
                tail = tuple(words[start + 1 : end])
                for first in (word, word[1:] if word[:1] in "ובכלמשה" else ""):
                    for kind, name, ref in self.index[city].get((first, *tail), ()):
                        if kind != "street":
                            yield (kind, name, ref)
                            continue
                        # Hebrew PDF text layers can put house numbers on either side.
                        for number in (
                            words[max(0, start - 1) : start] + words[end : end + 1]
                        ):
                            if HOUSE.fullmatch(number):
                                yield ("numbered_address", f"{name} {number}", ref)

    def inspect(self, city, evidence):
        pages = []
        for ev in evidence:
            file = registered_asset(ev["original_path"])
            if file.suffix.lower() != ".pdf":
                continue
            if (
                file_digest(file, file.stat().st_mtime_ns, file.stat().st_size)
                != ev["document_sha256"]
            ):
                raise ValueError("Changed original: " + str(file))
            for page in dict.fromkeys(ev["physical_pages"]):
                lines = source_lines(str(file), ev["document_sha256"], page)
                hits = []
                for line in lines:
                    hits.extend(
                        dict(kind=k, query=q, reference=ref, line=line)
                        for k, q, ref in sorted(set(self.line_hits(city, line)))
                    )
                pages.append(
                    dict(
                        evidence=ev["id"],
                        sha256=ev["document_sha256"],
                        page=page,
                        status="text_scanned" if lines else "no_searchable_text",
                        candidates=hits,
                    )
                )
        return pages


@lru_cache(maxsize=256)
def file_digest(file, mtime, size):
    h = hashlib.sha256()
    with file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=512)
def source_lines(file, digest, page):
    with pymupdf.open(file) as pdf:
        pg = pdf[page - 1]
        margins = set()
        for i in (page - 2, page):
            if 0 <= i < len(pdf):
                margins.update(s.strip() for s in pdf[i].get_text().splitlines())
        lines = []
        for block in pg.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
            for entry in block.get("lines", []):
                s = "".join(span["text"] for span in entry["spans"]).strip()
                if not s or (
                    s in margins
                    and (
                        entry["bbox"][1] < pg.rect.height * 0.09
                        or entry["bbox"][3] > pg.rect.height * 0.9
                    )
                ):
                    continue
                lines.append(s)
        return lines


def resolve_addresses(cache, queries, cities):
    """Save GovMap responses before visits, separate from reviewed map bindings."""
    import subprocess
    from tempfile import TemporaryDirectory

    cache.execute("""CREATE TABLE IF NOT EXISTS page_address_searches
        (municipality TEXT, query TEXT, govmap_packet TEXT NOT NULL,
         PRIMARY KEY(municipality,query))""")
    lookup = ROOT.parent / "web_locations/search_points.cjs"
    for city, names in sorted(queries.items()):
        pending = sorted(
            names
            - {
                row[0]
                for row in cache.execute(
                    "SELECT query FROM page_address_searches WHERE municipality=?",
                    (city,),
                )
            }
        )
        # Commit bounded groups. A provider outage leaves these queries
        # pending for the next preparation run and never creates a negative match.
        for start in range(0, len(pending), 12):
            group = pending[start : start + 12]
            terms = [name + " " + cities[city]["name_he"] for name in group]
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "govmap.json"
                subprocess.run(
                    ["node", str(lookup), str(path), *terms], check=True, timeout=300
                )
                packets = json.loads(path.read_text())
            if [p["request"]["searchText"] for p in packets] != terms:
                raise ValueError("GovMap address response does not match its request")
            with cache:
                cache.executemany(
                    "INSERT OR IGNORE INTO page_address_searches VALUES(?,?,?)",
                    [
                        (city, name, json.dumps(p, ensure_ascii=False))
                        for name, p in zip(group, packets)
                    ],
                )
