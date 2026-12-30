"""Match printed accounting amounts without inferring a sign from a business label."""
from decimal import Decimal, InvalidOperation
import re

from .evidence import normal, original_span, require

DIGITS = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
TOKEN = re.compile(r"(?<![\d.])(?<!\d,)" + DIGITS + r"(?!\d|[.,]\d)")
SIGN = r"[+＋﹢\-−﹣－‒–‐‑]"
PRINTED = re.compile(rf"({SIGN})?\s*({DIGITS})(?:\s*({SIGN}))?")
PLUS = "+＋﹢"


def signed(sign, digits):
    return ("+" if sign in PLUS else "-") + digits if sign else digits


def parse(value):
    match = PRINTED.fullmatch(normal(value))
    require(match and not (match[1] and match[3]),
            "שמור ב־value את המספר המודפס עם הסימן והרווחים, ללא מטבע או מכפיל.")
    return signed(match[1] or match[3], match[2])


def tokens(text):
    """Use the full occurrence, including a separated or RTL-extracted terminal sign."""
    for m in TOKEN.finditer(text):
        start, end = m.span()
        before, after = text[:start], text[end:]
        left = re.search(SIGN + r" *$", before)
        right = re.match(r" *" + SIGN + r"(?! *\d)(?= *$|[),;])", after)
        sign = ""
        if left:
            prefix = before[:left.start()]
            mark = left[0][0]
            # A joining hyphen after Hebrew is not a mathematical minus.
            joining = mark in "-‐‑–" and re.search("[א-ת]$", prefix)
            # An en dash spaced on both sides after a label is punctuation.
            # A mathematical minus (or a separated ASCII minus) stays signed.
            separator = mark == "–" and left[0].endswith(" ") and re.search("[א-ת] $", prefix)
            if not joining and not separator:
                if re.search(rf"(?:{SIGN}|\d)$", prefix):
                    continue
                start, sign = left.start(), mark
        if right:
            if sign:
                continue
            end, sign = end + right.end(), right[0][-1]
        yield m.start(), signed(sign, m[0]), text[start:end]


def occurrences(lines):
    """Keep row context with the same offsets used to match normalized quotations."""
    offset = 0
    for line in lines:
        for i, key, _ in tokens(line):
            yield offset + i, key, line
        offset += len(line) + 1


def anchored(p, literal, source):
    """A short quote may have cut off a sign, decimal or leading digit."""
    quote = normal(p["quote"])
    if literal.lstrip("+-") not in quote:
        return
    # Keep physical row boundaries when deciding whether a minus is trailing
    # (common in RTL text indexes). Never take it from the row above or below.
    lines = [s for line in source.text[p["page"]].splitlines() if (s := normal(line))] if source else []
    page = " ".join(lines)
    starts = [m.start() for m in re.finditer(re.escape(quote), page)]
    positions = {at: key for at, key, _ in occurrences(lines)}
    for i, key, printed in tokens(quote):
        if key != literal:
            continue
        if starts:
            # Match at the offset within THIS citation, not anywhere on the page.
            matches = [at+i for at in starts if positions.get(at+i) == key]
            if not matches:
                continue
            yield from ((p["page"], offset, printed) for offset in matches)
        elif not source or p["source"] == "visual":
            # When the index has moved a sign to the other end of the number,
            # compare whole tokens. Never make a new sign out of a cropped quote.
            bare = key.lstrip("+-")
            candidates = [at for at, token in positions.items() if token.lstrip("+-") == bare]
            if candidates and quote == printed:
                yield from ((p["page"], at, printed) for at in candidates if positions[at] == key)
            else:
                # Overlapping visual excerpts of the same printed line are
                # one anchor, even if the second also covers the next line.
                lines = [normal(line) for line in p["quote"].splitlines() if normal(line)]
                pos = i
                for line in lines:
                    if pos < len(line):
                        yield p["page"], (line, pos), printed
                        break
                    pos -= len(line) + 1


def locate(f, citations, source=None):
    literal = parse(f["value"])
    require(Decimal(literal.replace(",", "")) == Decimal(f["number"]),
            "הסכום אינו תואם למספר המודפס. בדוק את הסימן מול השורה, אל תשנה אותו לצורך אימות.")
    basis = f.get("basis")
    indices = range(len(citations))
    if basis:
        indices = [basis["citation"] - 1]
        refs = indices + [i-1 for i in basis["context"]]
        require(all(0 <= i < len(citations) for i in refs) and len(refs) == len(set(refs)),
                "basis · ציין מיקומי ראיות שונים וקיימים החל מאחת")
    hits = [(n, point) for n in indices for point in anchored(citations[n], literal, source)]
    require(hits, "הסכום המלא אינו בראיות. צטט את השורה עם הסימן המקורי, גם כשיש רווח. "
                  "אין לשנות מספר, סימן או שיוך כדי להתאים לציטוט אחר.")
    labels = {k: normal(f[k]) for k in ("owner", "stage", "period") if f[k]}
    if len(hits) > 1:
        for label in labels.values():
            narrowed = [h for h in hits if label in normal(citations[h[0]]["quote"])]
            if narrowed:
                hits = narrowed
    require(len({p[:2] for _, p in hits}) == 1,
            "יש כמה מופעים לסכום. צטט רצף מזהה מהשורה המתאימה ובחר אותו ב־basis.citation.")
    idx, (page, point, printed) = hits[0]
    # A named row elsewhere on the same page can contradict even a single
    # citation. Check its actual position, including when both signs are equal.
    lines = [s for line in source.text[page].splitlines() if (s := normal(line))] if source else []
    rows = [(at, k, line) for at, k, line in occurrences(lines)
            if k.lstrip("+-") == literal.lstrip("+-")]
    if len(rows) > 1 and isinstance(point, int):
        # Identical rows below distinct headings need a contiguous owner
        # anchor even if a reader supplies a single long quote without basis.
        repeated = len({line for _, _, line in rows}) != len(rows)
        previous = max((at for at, _, _ in rows if at < point), default=-1)
        block = " ".join(lines)[previous+1:point]
        quote = normal(citations[idx]["quote"])
        ids = re.findall(r"(?<!\d)\d+(?!\d)", labels["owner"])
        for ident in ids if basis or repeated else ():
            marker = rf"(?<![\d,.]){ident}(?!\d|[.,]\d)"
            if any(re.search(marker, line) for line in lines):
                require(re.search(marker, block) and re.search(marker, quote),
                        "owner · קשר את מספר הבעלים לרצף המסתיים בשורת הסכום")
        if repeated and not ids and labels["owner"] in lines:
            require(labels["owner"] in block and labels["owner"] in quote,
                    "owner · צטט ברצף מכותרת הבעלים עד לשורת הסכום")
    for field, label in labels.items():
        if isinstance(point, int):
            matching = {at for at, _, line in rows if label in line}
            require(not matching or point in matching,
                    field + " · צטט את מופע הסכום בשורה המזוהה, כולל הסימן")
        if label not in normal(citations[idx]["quote"]):
            cited = [normal(line) for p in citations if p["page"] == page for line in p["quote"].splitlines()]
            keys = {k for _, k, line in rows if label in line}
            keys.update(k for line in cited if label in line for _, k, _ in tokens(line)
                        if k.lstrip("+-") == literal.lstrip("+-"))
            require(not keys or literal in keys, field + " · סימן הסכום שונה בשורה המזוהה")
    if source and not literal.startswith(("+", "-")):
        # An unsigned excerpt alone cannot establish which side of a
        # mixed-sign table was meant. Require the row label, linked context,
        # or the separately quoted signed counterpart (checked in bindings).
        opposite = "-" + literal
        if any(k == opposite for _, k, _ in rows):
            require(normal(f["stage"]) in normal(citations[idx]["quote"])
                    or basis and any(normal(f["stage"]) in normal(citations[n-1]["quote"])
                                     for n in basis["context"]) or any(
                        p["page"] == page and any(anchored(p, opposite, source)) for p in citations),
                    "סכום זהה בשני סימנים. צטט את השורה עם השלב או קשר לכותרת ב־basis.context.")
    if source:
        evidence = [citations[idx], *(citations[i-1] for i in (basis or {}).get("context", []))]
        explicit = [Decimal(v.replace(",", "")) for v in re.findall(
            r"(?<![\d,.])" + re.escape(literal.lstrip("+-")) + r"\s*[×*]\s*(" + DIGITS + ")",
            citations[idx]["quote"])]
        if isinstance(point, int):
            match = re.match(r"\s*[×*]\s*(" + DIGITS + ")", " ".join(lines)[point+len(literal.lstrip("+-")):])
            if match:
                explicit.append(Decimal(match[1].replace(",", "")))
        for p in evidence[1:]:
            explicit.extend(Decimal(v.replace(",", "")) for v in re.findall(r"[×*] *(" + DIGITS + ")", p["quote"]))
        require(not explicit or set(explicit) == {Decimal(f["scale"])}, "מכפיל שונה מהמקור")
        require(Decimal(f["scale"]) == 1 or any(re.search(r"[א-ת]{2,}|[×*] *\d", p["quote"]) for p in evidence),
                "חסרה ראיית יחידות. צטט את המכפיל בשורה או קשר לכותרת המתאימה ב־basis.context.")
    return idx, (page, point, original_span(citations[idx]["quote"], printed) or printed)


def claim(f):
    """Keep the printed sign, scale and financial meaning together across revisions."""
    try:
        numbers = Decimal(f["number"]), Decimal(f["scale"])
    except InvalidOperation:
        return None
    if all(n.is_finite() for n in numbers):
        return (*numbers, *(normal(f[k]) if f[k] else None
                            for k in ("currency", "owner", "stage", "period", "vat")))


def revision(first, row, source):
    """Check changed attributions against newly cited context, never a matching magnitude alone."""
    prior = [f for f in first["facts"] if f["kind"] == "amount"]
    if not prior:
        return
    for pos, f in enumerate(row["facts"]):
        if f["kind"] != "amount":
            continue
        if pos >= len(first["facts"]):
            require(component(f, row, first), "רכיב כספי נוסף ללא שורה, כותרת ושיוך מתאימים")
            continue
        old = first["facts"][pos]
        if old["kind"] == "amount" and claim(old) == claim(f):
            continue
        index, _ = locate(f, row["proof"], source)
        basis = f.get("basis", {})
        context = [row["proof"][i-1] for i in basis.get("context", [])]
        citations = [row["proof"][index], *context]
        def supported(old):
            # A correction of mis-normalized digits is covered by locate(). A
            # change to a different printed number needs its own source line.
            if old["number"] != f["number"] and old["value"] != f["value"]:
                if row["proof"][index] in first["proof"] and not basis:
                    return False
            if old["scale"] != f["scale"] and not (basis and context and
                    any(p not in first["proof"] for p in citations)):
                return False
            for field in ("owner", "stage", "period", "currency", "vat"):
                if f[field] != old[field] and (not f[field] or not any(
                        normal(f[field]) in normal(p["quote"]) for p in citations)):
                    return False
            return True
        require(old["kind"] == "amount" and supported(old),
                "שינוי כספי ללא ראיה מתאימה. קשר את הסכום לשורה ולכותרות ב־basis ובדוק את השיוך והמכפיל.")


def bindings(rows, citations, source):
    used = set()
    amounts = [f for f in rows if f["kind"] == "amount" and re.search(r"\d", f["value"])]
    for i, f in enumerate(rows):
        if f not in amounts:
            continue
        index, (page, point, _) = locate(f, citations, source)
        quote = normal(citations[index]["quote"])
        # A repeated magnitude cannot borrow another row's amount or attribution.
        peers = [other for other in amounts if other is not f and
                 abs(Decimal(other["number"])) == abs(Decimal(f["number"]))]
        if normal(f["stage"]) not in quote and not any(
                normal(f["stage"]) in normal(citations[n-1]["quote"])
                for n in f.get("basis", {}).get("context", [])):
            signs = {k for p in citations if p["page"] == page for _, k, _ in tokens(normal(p["quote"]))}
            literal = parse(f["value"])
            if "-" + literal in signs:
                require(any(parse(other["value"]) == "-" + literal for other in peers),
                        "חסר שיוך שורה לסכומים מנוגדים. צטט את השלב והכותרת המתאימה ב־basis.")
        for field in ("owner", "stage", "period"):
            if f[field] and normal(f[field]) not in quote:
                require(not any(other[field] and other[field] != f[field] and normal(other[field]) in quote
                                for other in peers), f"{field} · השורה המצוטטת שייכת לסכום אחר")
        key = page, point
        require(key not in used, f"facts/{i} אותו מופע מספרי שויך פעמיים. צטט כל שורה בנפרד. "
                "לסכום משותף יחיד פרט את הרכיבים והשיוך בלי להכפיל את הסכום.")
        used.add(key)


def component(f, row, original):
    """A structured amount can refine an existing component without creating a new owner."""
    basis = f.get("basis")
    if not basis or not basis["context"] or Decimal(f["scale"]) != 1 or f["part"] == "total":
        return False
    line = row["proof"][basis["citation"]-1]
    if line["source"] != "text" or not any(p["page"] == line["page"] and
            original_span(p["quote"], line["quote"]) for p in original["proof"]):
        return False
    if not any(normal(f["stage"]) in normal(row["proof"][j-1]["quote"]) for j in basis["context"]):
        return False
    if f["group"] and not any(t.get("group") == f["group"] and t.get("part") == "total"
            and t["currency"] == f["currency"] and normal(f["stage"]) in normal(t["stage"])
            for t in row["facts"]):
        return False
    stage_value = re.escape(normal(f["stage"])) + r"\s*[:=]?\s*" + re.escape(normal(f["value"])) + r"(?!\d|[.,]\d)"
    return any(part["kind"] == "component" and normal(part["role"]) == normal(f["owner"])
               and f["currency"] in line["quote"] and re.search(stage_value, normal(part["value"]))
               for part in original["facts"])
