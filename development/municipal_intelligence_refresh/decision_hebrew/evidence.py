"""Physical pages from one hash-bound original. No path or SQL arguments from the model."""
import base64
import hashlib
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CORPUS = ROOT / "municipal_data/database/corpus.sqlite3"
SOURCES = ROOT / "municipal_data/sources"
WORK = ROOT / "runs/decision-hebrew"
TAXONOMY = json.loads((HERE.parent / "decision_pipeline/taxonomy.json").read_text())["types"]
ACCESS = {"native_text_indexed", "partial_native_text", "partial_text_indexed",
          "image_only_needs_text", "reviewed_ocr_text_indexed", "reviewed_ocr_excerpt_indexed",
          "fallback_text_needs_review", "original_with_catalog_title_only"}
PUNCT = str.maketrans("״“”׳‘’", '"""\'\'\'')


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def unique_fields(pairs):
    require(len(dict(pairs)) == len(pairs), "Duplicate JSON field")
    return dict(pairs)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


# Horizontal extraction gaps only. Never join digits, cross rows or erase signs.
DISPLAY_GAP = re.compile(r"(?<=\d)[^\S\r\n]+(?=%|:[^\S\r\n]*\d)|(?<=:)[^\S\r\n]+(?=\d)")


def normal(s):
    """Search/compare only. Never write this representation as a quotation."""
    s = unicodedata.normalize("NFC", s).translate(PUNCT)
    s = re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", s)
    return " ".join(DISPLAY_GAP.sub("",s).split())


def passage(s):
    """Only a single sentence stop after a full word. Keep digits, initials and ellipses."""
    return re.sub(r'(?<=[א-ת]{2})\.$', '', normal(s))


def percentage_context(s):
    """Compare surrounding text only. A PDF can omit the horizontal gap
    between a Hebrew word and a percentage. Keep row breaks and signs distinct."""
    return normal(re.sub(r"(?<=[א-ת])[^\S\r\n]+(?=[0-9]+(?:[.,][0-9]+)?[^\S\r\n]*%(?![\d%]))", "", s))


def proof_paths(value, path=""):
    """Keep the location in the submitted object, including nested dates."""
    if isinstance(value, list):
        for i, v in enumerate(value):
            yield from proof_paths(v, f"{path}/{i}")
    elif isinstance(value, dict):
        if value.keys() == {"page", "quote", "source"}:
            yield path, value
        else:
            for key, v in value.items():
                yield from proof_paths(v, f"{path}/{key}")


def proofs(value):
    for _, proof in proof_paths(value):
        yield proof


def original_span(text, quote):
    """Recover the original slice for whitespace, direction marks or quotation variants."""
    if quote in text:
        return quote
    tokens = []
    offsets = []
    gaps = {i for m in DISPLAY_GAP.finditer(text) for i in range(*m.span())}
    for i, char in enumerate(text):
        if i in gaps:
            continue
        if char.isspace():
            if tokens and tokens[-1] != " ":
                tokens.append(" ")
                offsets.append(i)
        elif n := normal(char):
            tokens.append(n)
            offsets.append(i)
    hay, needle = "".join(tokens), normal(quote)
    pos = hay.find(needle)
    if needle and pos >= 0 and hay.find(needle, pos + 1) == -1:
        return text[offsets[pos]:offsets[pos + len(needle) - 1] + 1]
    # Never stop before a qualification, number or suffix to accommodate an added full stop.
    short = passage(quote)
    end = len(hay.rstrip())
    if short != needle and hay[:end].endswith(short) and hay.count(short) == 1:
        start = offsets[end-len(short)]
        if not normal(text[:start].split("\n")[-1]):
            return text[start:offsets[end-1]+1]
    return None


def catalogue_record(db, document, archive_check):
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    columns = {r[1] for r in db.execute("PRAGMA table_info(documents)")}
    marker = "metadata_status" if "metadata_status" in columns else "NULL"
    row = db.execute(f"""SELECT id,municipality,source_path,sha256,pages,retrieval_status,
                         metadata_json,{marker} AS marker FROM documents WHERE id=?""", (document,)).fetchone()
    require(row and row["municipality"], "Missing catalogue record")
    if archive_check is not None:
        grant = archive_check(db, row)
        require(grant, "Collection source review is not authorized")
        return row, grant
    require(row["retrieval_status"] in ACCESS, "Missing, restricted or unsupported catalogue record")
    # Standalone readers cannot open a managed source via a legacy alias.
    require(not db.execute(f"""SELECT 1 FROM documents WHERE sha256=? AND municipality=?
        AND ({marker} GLOB 'municipal_archive_*'
          OR retrieval_status IN ('archive_verified_passages','archive_original_only')
          OR CASE WHEN json_valid(metadata_json) THEN
               json_type(metadata_json,'$.collection_review.archive_policy') IS NOT NULL
               OR json_type(metadata_json,'$.collection_evidence.archive_class') IS NOT NULL END)
        LIMIT 1""", (row["sha256"], row["municipality"])).fetchone(),
        "Managed archive original requires independent English review or the Desk's Hebrew source review")
    return row, None


class Source:
    def __init__(self, document, catalogue=CORPUS, sources=SOURCES, *, archive_check=None):
        self.catalogue = catalogue
        self.archive_check = archive_check
        with closing(sqlite3.connect(catalogue.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            row, self.archive_review = catalogue_record(db, document, archive_check)
            texts = dict(db.execute("SELECT page,raw_text FROM pages WHERE document_id=? ORDER BY page",
                                    (document,)))
        path = Path(row["source_path"]).resolve(strict=True)
        require(path.is_relative_to(sources.resolve()) and path.is_file(), "Outside original archive")
        fmt = path.suffix.lower().lstrip(".")
        require(fmt in {"pdf", "png", "jpg", "jpeg", "tif", "tiff", "bmp"},
                "Requires original pagination and visual verification")
        raw = path.read_bytes()
        require(digest(raw) == row["sha256"], "Original hash mismatch")
        try:
            meta = json.loads(row["metadata_json"] or "{}")
        except ValueError:
            meta = {}
        meta = meta if isinstance(meta, dict) else {}
        self.pdf = pymupdf.open(stream=raw, filetype=fmt)
        try:
            self.pages = len(self.pdf)
            require(not self.pdf.needs_pass and self.pages and self.pdf.is_pdf == (fmt == "pdf"),
                    "Locked, empty or incompatible original")
            require(row["pages"] in (None, 0, self.pages) and
                    all(type(p) is int and 1 <= p <= self.pages for p in texts),
                    "Physical pagination conflicts with catalogue")
            self.text = {i: texts.get(i) or "" for i in range(1, self.pages + 1)}
            # Catalogue OCR is a page locator, never a line of original text.
            # Mixed records may also contain unmodified native pages.
            self.scan_hints = {}
            if row["retrieval_status"] not in ("native_text_indexed", "partial_native_text"):
                for n, text in self.text.items():
                    if text and ("ocr" in row["retrieval_status"] or
                                 normal(text) != normal(self.pdf[n-1].get_text("text"))):
                        self.scan_hints[n] = text
                        self.text[n] = ""
            self.info = dict(document=document, municipality=row["municipality"], source=str(path),
                             sha256=row["sha256"], url=meta.get("source_url") or meta.get("url"),
                             retrieval=row["retrieval_status"], pages=self.pages,
                             indexed=row["pages"], renderer=pymupdf.VersionBind,
                             text_sha256=digest(encode(list(texts.items())).encode()))
            if self.archive_review:
                self.info["archive_review"] = self.archive_review["binding"]
        except BaseException:
            self.close()
            raise

    def recheck_archive(self):
        """Revalidate the authority for this exact in-memory original, including any new aliases."""
        if self.archive_review:
            with closing(sqlite3.connect(self.catalogue.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                _, grant = catalogue_record(db, self.info["document"], self.archive_check)
            require(grant == self.archive_review and digest(Path(self.info["source"]).read_bytes()) == self.info["sha256"],
                    "Collection source changed during review")

    def close(self):
        self.pdf.close()

    def overview(self):
        return dict(target=self.info["municipality"], pages=self.pages,
                    samples=[dict(page=i, chars=len(s), start=normal(s)[:80])
                             for i, s in self.text.items() if i <= 6 or i == self.pages])

    def render(self, page, box):
        image = self.pdf[page - 1]
        w, h = image.rect.width, image.rect.height
        require(0 < w <= 40000 and 0 < h <= 40000, "Invalid page geometry")
        clip = pymupdf.Rect(*[x * d / 1000 for x, d in zip(box or (0, 0, 1000, 1000), (w, h, w, h))])
        scale = min(10, 1800 / max(clip.width, clip.height))
        pix = image.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False, annots=True)
        return pix.tobytes("jpeg", jpg_quality=90)

    def read(self, mode, page, count, offset, query, box, *, delivered=frozenset()):
        require(all(type(v) is int for v in (page, count, offset)) and
                1 <= page <= self.pages and 1 <= count <= 3 and offset >= 0 and
                isinstance(query, str) and len(query) <= 160 and isinstance(box, list),
                "Invalid range or arguments")
        pages = list(range(page, min(self.pages + 1, page + count)))
        if mode == "search":
            require(normal(query) and not box and not offset, "Invalid search")
            hits = []
            for i in range(page, self.pages + 1):
                s = normal(self.text[i])
                pos = s.casefold().find(normal(query).casefold())
                if pos >= 0:
                    hits.append(dict(page=i, excerpt=s[max(0, pos-140):pos+300]))
                    if len(hits) == 12:
                        break
            return encode(hits), []
        require(not query, "Unexpected query")
        if mode == "text":
            require(not box and (not offset or count == 1), "Invalid text selection")
            return encode([dict(page=i, text=self.text[i][offset:offset+6000],
                                more=len(self.text[i]) > offset+6000) for i in pages]), []
        require(mode == "image" and not offset and (not box or (
            count == 1 and len(box) == 4 and all(type(n) is int for n in box)
            and 0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 1000)),
            "Invalid image selection")
        # Scope coverage to the calling investigation. A crop never earns page credit.
        views = [(i, box) for i in pages]
        if box and page not in delivered:
            views.insert(0, (page, []))
        out, full = [], []
        for i, region in views:
            raw = self.render(i, region)
            require(raw, "Missing original image")
            data = base64.b64encode(raw).decode()
            out.extend([dict(type="input_text", text=encode(dict(page=i, box=region))),
                        dict(type="input_image", detail="high", image_url="data:image/jpeg;base64," + data)])
            if not region:
                full.append(i)
        return out, full


# The physical page is the unit of delivery. Line numbers only select exact spans.
ADDRESS = re.compile(r"(?:p([1-9]\d*)\.(?:image|(region[1-9]|zoom[1-9]\d{0,5}))|t([1-9]\d*):([1-9]\d*)(?:-([1-9]\d*))?)")
MAX_PAGES = 10
MAX_TEXT = 24000


def batches(source):
    """Assign every page exactly once. Include the adjacent pages as context."""
    result, pages, size = [], [], 0
    for p in range(1, source.pages + 1):
        n = len(source.text[p])
        if pages and (len(pages) == MAX_PAGES or size + n > MAX_TEXT):
            result.append(pages)
            pages, size = [], 0
        pages.append(p)
        size += n
    return result + [pages]


def address(ref):
    m = ADDRESS.fullmatch(ref)
    require(m, "Unknown source address")
    return int(m[1] or m[3]), m


class Evidence:
    def __init__(self, source, pages, regions=()):
        self.source = source
        self.pages = sorted(set(pages))
        self.lines = {}
        self.views = {}
        self.content = []
        for page in self.pages:
            require(1 <= page <= source.pages, "Page outside original")
            lines = source.text[page].splitlines(keepends=True)
            offsets = [0]
            for line in lines:
                offsets.append(offsets[-1] + len(line))
            self.lines[page] = offsets
            numbered = "".join(f"t{page}:{i} {line}" for i, line in enumerate(lines, 1))
            self.content.append(dict(type="input_text", text=numbered or f"p{page} · no indexed text"))
            self.image(f"p{page}.image", page, [])
        for key in sorted(set(regions)):
            page, m = address(key)
            require(page in self.lines and m[2], "Unknown enlargement")
            if m[2].startswith("zoom"):
                from .scan_search import box
                self.image(key, page, box(source, page, int(m[2][4:])))
                continue
            row, col = divmod(int(m[2][-1])-1, 3)
            # Overlap adjacent cells so a row on a grid boundary stays legible.
            self.image(key, page, [max(0, col*333-45), max(0, row*333-45),
                                   min(1000, (col+1)*333+45), min(1000, (row+1)*333+45)])

    def image(self, key, page, box):
        raw = self.source.render(page, box)
        require(raw, "Original view unavailable")
        self.views[key] = dict(page=page, box=box, sha256=digest(raw))
        self.content.extend([dict(type="input_text", text=key),
                             dict(type="input_image", detail="high",
                                  image_url="data:image/jpeg;base64," + base64.b64encode(raw).decode())])

    def resolve(self, ref):
        page, m = address(ref)
        require(page in self.lines, "Page not delivered")
        result = dict(address=ref, page=page, original=self.source.info["sha256"])
        if m[1]:
            require(ref in self.views, "Original view not delivered")
            # A visual interpretation is never a source quotation.
            return dict(result, source="visual", quote="", view=self.views[ref])
        first, last = int(m[4]), int(m[5] or m[4])
        points = self.lines[page]
        require(first <= last < len(points), "Unknown line range")
        start, end = points[first-1], points[last]
        quote = self.source.text[page][start:end]
        require(quote.strip(), "Empty evidence")
        return dict(result, source="text", start=start, end=end, quote=quote,
                    text_sha256=self.source.info["text_sha256"], view=self.views[f"p{page}.image"])
