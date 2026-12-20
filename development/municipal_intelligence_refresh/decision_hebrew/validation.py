"""Local checks are necessary but cannot establish the meaning of a source."""
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal, localcontext
import re

from . import contract as C, money
from .dates import printed_day
from .evidence import normal, original_span, proof_paths, proofs, require


TYPES = {"integer": int, "boolean": bool, "object": dict, "string": str,
         "null": type(None), "array": list}


def expected(schema):
    if "anyOf" in schema:
        return " | ".join(dict.fromkeys(map(expected, schema["anyOf"])))
    if "enum" in schema:
        return " | ".join(schema["enum"])
    t = schema["type"]
    if t == "array":
        return "[" + expected(schema["items"]) + "]"
    if schema == C.PROOF:
        return "{page:integer,quote:string,source:" + expected(C.PROOF["properties"]["source"]) + "}"
    return " | ".join(t) if isinstance(t, list) else t


def structural_issues(value, schema, path=""):
    """Check every reachable field. Never coerce arguments or echo submitted values."""
    if "anyOf" in schema:
        variants = schema["anyOf"]
        if isinstance(value, dict) and "kind" in value:
            matching = [s for s in variants if value["kind"] in
                        s.get("properties", {}).get("kind", {}).get("enum", [])]
            if matching:
                variants = matching
            elif all("kind" in s.get("properties", {}) for s in variants):
                allowed = dict.fromkeys(k for s in variants for k in s["properties"]["kind"]["enum"])
                yield path + "/kind", "enum", " | ".join(allowed), "string" if isinstance(value["kind"], str) else "invalid"
                return
        # Select the closest alternative for diagnostics only. A union passes only
        # if one entire branch passes, including its required and forbidden fields.
        candidates = []
        for variant in variants:
            problems = list(structural_issues(value, variant, path))
            if not problems:
                return
            candidates.append(problems)
        related = [p for p in candidates if p[0][:2] != (path, "type")]
        if related:
            yield from min(related, key=len)
        else:
            yield path, "type", expected(schema), candidates[0][0][3]
        return
    actual = next((k for k, cls in TYPES.items() if type(value) is cls), "invalid")
    t = schema["type"]
    if actual not in (t if isinstance(t, list) else [t]):
        yield path, "type", expected(schema), actual
    elif actual == "object":
        fields = schema["properties"]
        for k, part in fields.items():
            if k not in value:
                yield f"{path}/{k}", "missing", expected(part), "missing"
            else:
                yield from structural_issues(value[k], part, f"{path}/{k}")
        for k in sorted(value.keys() - fields.keys()):
            field = k if re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,48}", k) else "?"
            yield f"{path}/{field}", "unexpected", "omit", next(
                (n for n, cls in TYPES.items() if type(value[k]) is cls), "invalid")
    elif actual == "array":
        for i, element in enumerate(value):
            yield from structural_issues(element, schema["items"], f"{path}/{i}")
    elif actual == "string" and (not normal(value) or "enum" in schema and value not in schema["enum"]):
        yield path, "enum" if "enum" in schema else "empty", expected(schema), "string"


def compact_paths(paths):
    """Compress identical subtrees only. Never imply a Cartesian product of unrelated errors."""
    tree = {}
    for field in paths:
        node = tree
        for part in field.strip("/").split("/"):
            node = node.setdefault(part, {})

    def visit(node):
        same = defaultdict(list)
        for key, child in node.items():
            same[tuple(visit(child))].append(key)
        for suffixes, labels in same.items():
            label = labels[0]
            if len(labels) > 1:
                if all(k.isdigit() for k in labels) and int(labels[-1]) - int(labels[0]) == len(labels)-1:
                    label = f"[{label}..{labels[-1]}]"
                else:
                    label = "{" + ",".join(labels) + "}"
            for suffix in suffixes or ("",):
                yield "/" + label + suffix
    return list(visit(tree))


def diagnostics(value, schema):
    groups = defaultdict(list)
    for path, code, want, got in structural_issues(value, schema):
        groups[code, want, got].append(path or "/")
    return [dict(code=k, expected=w, received=g, count=len(paths), paths=compact_paths(paths)) for (k, w, g), paths in groups.items()]


def structure(value, schema, path=""):
    first = next(structural_issues(value, schema, path), None)
    if first:
        field, code, want, got = first
        raise ValueError(f"{field} · מבנה שדה אינו תקין ({code}) · נדרש {want} · התקבל {got}")


def hebrew(*values):
    for v in values:
        if v is not None:
            require(isinstance(v, str) and re.search("[א-ת]", v) and not re.search(r"[a-zA-Z]{2,}\s+[a-zA-Z]{2,}", v),
                    "נדרש תוכן בעברית")


def person_key(name):
    # Remove horizontal spacing only around a joining hyphen between Hebrew letters.
    return re.sub(r"(?<=[א-ת]) *[-־‐‑] *(?=[א-ת])", "-", normal(name))


def contained(value, proofs, *, name=False, role=None, field="value"):
    if value is not None:
        # Keep runs of digits intact, even when a Hebrew preposition abuts the value.
        canonical = person_key if name else normal
        s = canonical(value)
        pattern = (r"(?<!\d)(?<!\d[.,/+-])" if s[0].isdigit() else "") + re.escape(s)
        if s[-1].isdigit():
            pattern += r"(?!\d|[.,/-]\d)"
        if name:
            # A hyphen can also separate the complete name from the printed
            # job title. Permit that boundary only for the stated role.
            end = r"(?![א-ת]|-[א-ת])"
            if role:
                end = "(?:" + end + "|(?=-" + re.escape(person_key(role)) + r"(?![א-ת])))"
            pattern = r"(?<![א-ת])(?<![א-ת]-)" + pattern + end
        if not any(re.search(pattern, canonical(p["quote"])) for p in proofs):
            pages = sorted({p["page"] for p in proofs if "page" in p})
            raise ValueError(f"{field} · {value} · הערך אינו מופיע בראיה המצוטטת בעמודים {pages}. "
                             "בדוק את המקור ותקן את הערך או את הציטוט התומך בו.")


def cite(p, source, seen):
    n = p["page"]
    require(n in seen and n in source.text, "לא נבדקה תמונת המקור בעמוד המצוטט")
    # A visual declaration stays visual even if the text index contains the same words.
    if p["source"] == "visual":
        return
    q = original_span(source.text[n], p["quote"])
    require(p["source"] == "text" and q is not None, "הציטוט אינו נמצא בעמוד")
    p["quote"] = q


def citation_issues(value, source, seen, path=""):
    """Report every bad source pointer, even when unit validation stopped at the first."""
    for field, p in proof_paths(value, path):
        try:
            cite(p.copy(), source, seen)
        except ValueError:
            if p["page"] not in source.text:
                code, repair = "page", "בדוק את מיקום הציטוט ותקן למספר עמוד פיזי קיים."
            elif p["page"] not in seen:
                code, repair = "unseen", "פתח תמונה מלאה של העמוד ובדוק את הציטוט לפני הגשה חוזרת."
            else:
                code, repair = "text", "אתר בעמוד רצף מדויק בטקסט. אם רק התמונה תומכת בו, בדוק אותה ותעד תעתיק חזותי."
            yield dict(path=field, page=p["page"], quote=p["quote"], code=code, repair=repair)


def check_date(d, roles, source, seen):
    require(d["role"] in roles, "תפקיד תאריך שגוי")
    cite(d["proof"], source, seen)
    if d["printed"] is None:
        return False  # No verbatim date to score on an image-only observation.
    contained(d["printed"], [d["proof"]], field="printed")
    if d["proof"]["source"] == "visual" and d["value"] and d["value"] in normal(d["printed"]):
        require(not source.text[d["proof"]["page"]].strip() or
                d["value"] in source.text[d["proof"]["page"]], "תאריך מנורמל אינו ציטוט מהמקור")
    return printed_day(d["printed"], d["value"])


def identity(m, field):
    """Return source indices for a composition, never synthesize a quotation."""
    value, proof = m[field], m["proof"]
    if not value:
        return
    label = normal(value)
    def has(p, fragment):
        return re.search(r"(?<![א-ת0-9])" + re.escape(fragment) + r"(?![א-ת0-9])", normal(p["quote"]))
    if any(has(p, label) for p in proof):
        return
    # A whole heading may contribute a name to another heading. For a body
    # in the Hebrew construct state allow only the final he -> tav inflection
    # of the independently printed type, joined to the complete issuer.
    names = [normal(p["quote"]) for p in proof]
    if field == "authority" and m["meeting_type"] and m["issuer"]:
        body, issuer = normal(m["meeting_type"]), normal(m["issuer"])
        forms = [body, body[:-1] + "ת"] if body.endswith("ה") else [body]
        if any(label == form + " " + issuer for form in forms):
            for i, p in enumerate(proof):
                for j, q in enumerate(proof):
                    if i != j and has(p, body) and has(q, issuer):
                        return [i+1, j+1]
            parts = identity(m, "issuer")
            if parts:
                for i, p in enumerate(proof, 1):
                    if i not in parts and has(p, body):
                        return [i, *parts]
    if field == "issuer":
        for i, left in enumerate(names):
            for j, right in enumerate(names):
                if i != j and left + " " + right == label:
                    return [i+1, j+1]
    raise ValueError(f"{field} · {value} · חסר שם מודפס מלא או קשר בין כותרות המקור. צטט את המנפיק ואת סוג הישיבה.")


def meeting(m, source, seen, entry):
    gaps = entry["gaps"]
    hebrew(m["reason"], m["uncertainty"])
    require(m["proof"], "חסרה ראיה לזהות המסמך")
    for p in m["proof"]:
        cite(p, source, seen)
    require(m["kind"] != "uncertain" and not m["uncertainty"], "זהות או כשירות לא מוכרעת")
    context = m["kind"] == "context"
    if not context:
        require(m["matches_target"] and m["issuer"] and m["authority"],
                "מסמך ללא גוף מנפיק וישיבה תואמים")
    hebrew(m["issuer"], m["authority"], m["meeting_type"])
    for k in ("issuer", "authority"):
        if parts := identity(m, k):
            entry.setdefault("interpretations", {})[k] = parts
    contained(m["number"], m["proof"], field="number")
    # A document issue date is never a fallback for an unresolved meeting date.
    dates = m["dates"]
    if context:
        m.update(date=None, date_context=None)
        if not dates:
            return
        require(all(d["role"] == "document" for d in dates), "במסמך הקשר מותר תאריך הפקה בלבד")
    governing = "meeting" if any(d["role"] == "meeting" for d in dates) else "document"
    valid = []
    for d in dates:
        require(d["role"] in ("meeting", "document"), "תפקיד תאריך שגוי")
        try:
            ok = check_date(d, (d["role"],), source, seen)
        except ValueError as error:
            if context:
                entry["date_conflict"] = True
                raise
            gaps.append(dict(date=d, reason=str(error)))
            continue
        if ok:
            valid.append(d)
        else:
            require(not context or d["value"] is None, "תאריך הפקה ללא ראיה מספקת")
            gaps.append(dict(date=d, reason="לא אומת נרמול הביטוי המודפס"))
    choices = [d for d in valid if d["role"] == governing]
    require(choices, "לא נמצא תאריך קובע מלא של הישיבה או המסמך")
    chosen = min(choices, key=lambda d: d["proof"]["source"] != "text")
    if any(d["value"] != chosen["value"] for d in choices):
        entry["date_conflict"] = True
        raise ValueError("סתירה בתאריכים הקובעים")
    for d in dates:
        if d["role"] == governing and d not in choices:
            # A null normalization cannot hide a second, contradictory printed day.
            try:
                printed_day(d["printed"], chosen["value"])
            except ValueError:
                entry["date_conflict"] = True
                raise
    if len({d["value"] for d in valid if d["role"] == "document"}) > 1:
        gaps.extend(dict(date=d, reason="סתירה בתאריכי הפקה משניים") for d in valid if d["role"] == "document")
        valid = choices
    m["dates"] = valid
    m["date_context"] = chosen
    m["date"] = chosen["value"] if governing == "meeting" else None


DECIMAL_PATTERN = r"[+-]?\d{1,24}(?:\.\d{1,12})?"


def decimal(value):
    require(isinstance(value, str) and re.fullmatch(DECIMAL_PATTERN, value), "מספר עשרוני חסר או לא תקין")
    return Decimal(value)


def check_vote(f):
    counts = [f.get(k) for k in ("yes", "no", "abstain")]
    total = f.get("total")
    known = sum(n for n in counts if n is not None)
    require(total is None or (known <= total and (None in counts or known == total)),
            "ספירת הקולות סותרת את הסכום")
    require(not (f.get("unanimous") and (f.get("no") or f.get("abstain") or f.get("yes") == 0)),
            "סתירה בין פה אחד לפירוט ההצבעה")


def amount(f, citations, source=None):
    literal = normal(f["value"])
    number, scale = decimal(f["number"]), decimal(f["scale"])
    require(scale > 0, "מכפיל כספי לא תקין")
    hebrew(f["stage"], f["owner"])
    require(f["owner"] and f["currency"], "חסר שיוך סכום או מטבע")
    if re.search(r"\d", literal):
        money.locate(f, citations, source)
    else:
        hebrew(literal)
        contained(literal, citations)
    require((f["group"] is None and f["part"] is None) or
            (f["group"] and f["part"] in ("line", "total")), "קבוצת סכומים לא ברורה")
    return number, scale


def facts(rows, citations, source=None):
    groups = defaultdict(list)
    for i, f in enumerate(rows):
        try:
            if f["kind"] == "vote":
                values = [f[k] for k in ("yes", "no", "abstain", "total") if f[k] is not None]
                require(all(n >= 0 for n in values) and (values or f["unanimous"] is not None),
                        "ספירת קולות חסרה או שלילית")
                printed = Counter(n for p in citations for n in re.findall(r"\d+", p["quote"]))
                require(not (Counter(map(str, values)) - printed), "מספרי ההצבעה אינם נתמכים")
                check_vote(f)
            elif f["kind"] == "amount":
                number, scale = amount(f, citations, source)
                if f["group"]:
                    groups[f["group"]].append((f["part"], number, scale))
            else:
                hebrew(f["role"])
                if re.search("[a-zA-Zא-ת]", f["value"]):
                    hebrew(f["value"])
                if f["kind"] == "identifier":
                    contained(f["value"], citations)
        except ValueError as exc:
            raise ValueError(f"facts/{i} {exc}") from exc
    if source:
        money.bindings(rows, citations, source)
    with localcontext() as ctx:
        ctx.prec = 90
        for group, parts in groups.items():
            require(len(parts) > 1 and sum(k == "total" for k, _, _ in parts) == 1,
                    f"{group} נדרשים פירוט וסך אחד")
            require(sum(n * scale * (-1 if k == "total" else 1) for k, n, scale in parts) == 0,
                    f"{group} פירוט הסכומים אינו תואם לסך הכל")


def item(row, source, seen):
    hebrew(row["subject"], row["summary"], row["authority"], row["reason"],
           row["uncertainty"], *row["gaps"])
    require(row["proof"], "חסרה ראיה לפעולה")
    for i, p in enumerate(row["proof"]):
        try:
            cite(p, source, seen)
        except ValueError as exc:
            raise ValueError(f"proof/{i} {exc}") from exc
    require(row["positions"] or row["type"] == "context", "חסר קישור לנושא")
    for key in ("positions", "depends_on"):
        links = row[key]
        require(len(links) == len(set(links)) and all(n > 0 for n in links), f"{key} קישור כפול או שגוי")
    if row["action_date"]:
        require(row["date_role"] != "meeting" and
                check_date(row["action_date"], (row["date_role"],), source, seen),
                "תאריך הפעולה הנפרדת אינו מאומת")
    elif row["date_role"] != "meeting":
        require(row["gaps"], "חסר הסבר לתאריך הפעולה הנפרדת")
    facts(row["facts"], row["proof"], source)
    if row["type"] == "ratified":
        require(any(f["kind"] == "reference" and any(normal(f["value"]) in normal(p["quote"])
                    for p in row["proof"]) for f in row["facts"]),
                "type · אשרור מחייב ראיה להחלטה קודמת ועובדת reference. הבחֵן בין ביצוע קודם להחלטה קודמת.")
    for i, f in enumerate(row["facts"]):
        if f.get("support"):
            support = f["support"]
            refs = support["citations"]
            hebrew(support["reason"])
            require(refs and len(set(refs)) == len(refs) and all(1 <= j <= len(row["proof"]) for j in refs),
                    f"facts/{i} · יש לקשר לציטוטים שונים קיימים החל מאחת")
        if f["kind"] in ("statement", "condition", "exception", "dependency"):
            value = normal(f["value"]).rstrip(".")
            if not any(value in normal(p["quote"]) for p in row["proof"]):
                locations = [n for n,t in source.text.items() if value in normal(t)]
                require(not locations, f"facts/{i} · חסר ציטוט ישיר לפרט המופיע בעמודים {locations}")
    require(row["type"] != "unresolved" and not row["uncertainty"], row["uncertainty"] or "הכרעה לא ברורה")


def unit(section, raw, source, seen):
    """One isolated result. Never repair a claim by silently changing its evidence."""
    row = deepcopy(raw)
    entry = dict(value=row, error=None, gaps=[])
    try:
        structure(row, C.SECTIONS[section])
        if section == "meeting":
            meeting(row, source, seen, entry)
            if entry["gaps"]:
                entry["submitted"] = deepcopy(raw)  # includes dates omitted from the projection
        elif section == "items":
            item(row, source, seen)
        else:
            cite(row["proof"], source, seen)
            if section == "agenda":
                hebrew(row["subject"], row["reason"])
                contained(row["ref"], [row["proof"]], field="ref")
            else:
                hebrew(row["name"], row["role"], row["attendance"])
                contained(row["name"], [row["proof"]], name=True, role=row["role"], field="name")
                if normal(row["name"]) not in normal(row["proof"]["quote"]):
                    entry["needs_review"] = True
                    entry["normalized"] = ["name"]
        if section == "items":
            entry["needs_review"] = row["type"] == "ratified" or any(
                f.get("support") or (f["kind"] == "amount" and decimal(f["scale"]) != 1) or
                (f["kind"] in ("condition", "dependency", "exception") and
                 not any(normal(f["value"]).rstrip(".") in normal(p["quote"]) for p in row["proof"]))
                for f in row["facts"])
        entry["check_visual"] = any(p["source"] == "visual" for p in proofs(row))
    except ValueError as exc:
        entry["error"] = str(exc)
    return entry


def units(answer, source, seen, first=None):
    require(seen == set(source.text), "Incomplete original image coverage")
    require(isinstance(answer, dict) and answer.keys() == C.SECTIONS.keys(), "Incomplete reading")
    result = {}
    for section in C.SECTIONS:
        rows = [answer[section]] if section == "meeting" else answer[section]
        require(isinstance(rows, list), "Missing inventory")
        result[section] = {i: unit(section, row, source, seen) for i, row in enumerate(rows, 1)}
    for i, entry in result["items"].items():
        row = entry["value"]
        if not entry["error"] and first and i <= len(first["items"]):
            try:
                money.revision(first["items"][i-1], row, source)
            except ValueError as exc:
                entry["error"] = str(exc)
        if not entry["error"] and row["action_date"]:
            action = row["action_date"]
            dates = result["meeting"][1]["value"].get("dates", [])
            if any(d["proof"] == action["proof"] and d["printed"] == action["printed"] for d in dates):
                entry["check_date_role"] = True
        if not entry["error"] and (not set(row["positions"]) <= result["agenda"].keys()
                or i in row["depends_on"] or not set(row["depends_on"]) <= result["items"].keys()):
            entry["error"] = "הפניה לנושא או לפעולה לא קיימת או לעצמה"
    return result
