"""Compare two recorded source readings. Only a source reviewer resolves differences."""
from collections import Counter, defaultdict
from copy import deepcopy
import json

from . import contract as C, money, validation
from .evidence import TAXONOMY, normal, original_span, proof_paths, proofs, require


def signature(row):
    # A shortcut for identical claims AND evidence, never a test for semantic equivalence.
    return json.dumps({k: v for k, v in row.items() if k != "reason"}, sort_keys=True, ensure_ascii=False)


LINKS = (("positions", "agenda"), ("depends_on", "items"))


def compare(a, b):
    """Leave all unmatched positions, including omissions on either side, for one adjudication."""
    def targets(reading, item):
        # The same ordinal can refer to different subjects in two inventories.
        return [signature(reading[section][n]["value"]) for field, section in LINKS
                for n in item[field]]

    agreed, pending = [], {}
    for section in C.SECTIONS:
        sides = {"a": a[section], "b": b[section]}
        indexes = {}
        for side, entries in sides.items():
            by_claim = indexes[side] = defaultdict(list)
            for n, entry in entries.items():
                if (not entry["error"] and not entry["check_visual"] and not entry.get("check_date_role")
                        and not entry.get("interpretations") and not entry.get("needs_review")):
                    by_claim[signature(entry["value"])].append(n)
        used = {"a": set(), "b": set()}
        for claim, left in indexes["a"].items():
            right = indexes["b"].get(claim, [])
            if len(left) == len(right) == 1:
                if section == "agenda" and not any(
                        n in (e["value"].get("positions") or []) for reading, n in ((a, left[0]), (b, right[0]))
                        for e in reading["items"].values()):
                    continue  # A shared omission needs a source ruling on coverage.
                if section == "items":
                    item = a[section][left[0]]["value"]
                    if targets(a, item) != targets(b, item):
                        continue
                used["a"].update(left)
                used["b"].update(right)
                agreed.append(dict(section=section, a=left, b=right, choose="a"))
        packet = {side: {str(n): {k: u[k] for k in ("value", "error", "submitted", "interpretations") if k in u}
                         for n, u in rows.items() if n not in used[side]} for side, rows in sides.items()}
        if any(packet.values()):
            if section == "items":
                for side, reading in (("a", a), ("b", b)):
                    for entry in packet[side].values():
                        entry["links"] = {field: {str(n): reading[target][n]["value"]["subject"]
                                                 for n in entry["value"][field] if n in reading[target]}
                                          for field, target in LINKS if entry["value"][field]}
            pending[section] = packet
    return agreed, pending


def members(group):
    return [(group["section"], side, n) for side in ("a", "b") for n in group[side]]


def visual_issues(value, path, source, seen, witnesses, attestations, rewritten):
    """Check every transcription against the same rule used for final admission."""
    for field, p in proof_paths(value, path):
        if p["source"] != "visual" or "/date_context/" in field:
            continue  # date_context is a derived copy of an already checked date.
        page, quote = p["page"], p["quote"]
        if page not in source.text or page not in seen:
            continue  # citation_issues already reports invalid and unseen pages.
        corroborated = original_span(source.text[page], quote) or any(
            q["page"] == page and original_span(q["quote"], quote) for q in witnesses)
        if rewritten:
            if corroborated:
                continue
            code = "rewrite"
            repair = "בדוק בתמונה והשתמש בציטוט הנתמך במלואו בטקסט העמוד או בתעתיק של אחד הקוראים באותה הכרעה."
        else:
            if any(q["page"] == page and (original_span(q["quote"], quote)
                    or (corroborated and original_span(quote, q["quote"]))) for q in attestations):
                continue
            code = "attestation"
            repair = "בדוק בתמונה את הקטע כולו. רק אם אומת, צרף לראיות ההכרעה ציטוט מלא מאותו עמוד."
        yield dict(path=field, page=page, quote=quote, code=code, repair=repair)


def corrected(section, entry, edits, witnesses, source, seen):
    # Only citation objects are addressable. All other fields, including links,
    # identifiers and the claim itself, are copied from the same reader.
    raw = entry.get("submitted", entry["value"])
    row = {k: deepcopy(raw[k]) for k in C.SECTIONS[section]["properties"]}
    targets = {path.lstrip("/"): p for path, p in proof_paths(row)}
    for edit in edits:
        field, new, anchor = edit["replace"], edit["evidence"], edit["anchor"]
        old = targets.pop(field, None)
        require(old and new["page"] == old["page"], "נתיב ראיה חסר, כפול או בעמוד שונה")
        validation.cite(new, source, seen)
        require(any(c.isalpha() for c in anchor) or normal(anchor) == normal(old["quote"]),
                "נדרש עוגן מזהה מהראיה הקודמת")
        require(original_span(old["quote"], anchor) and original_span(new["quote"], anchor),
                "אין עוגן זהות משותף לראיה הישנה ולתיקון")
        require(original_span(source.text[new["page"]], new["quote"]) or any(
            p["page"] == new["page"] and original_span(p["quote"], new["quote"])
            for p in witnesses), "אין תמיכה עצמאית בתיקון הציטוט")
        if section == "items":
            require(original_span(new["quote"], old["quote"]) or any(
                p["page"] == new["page"] and original_span(p["quote"], new["quote"])
                for p in witnesses), "אין לקצר ראיית פעולה בלי תמיכת הקורא האחר")
        old.update(new)
    return validation.unit(section, row, source, seen)


def check_rewrite(group, inputs, selected):
    """A replacement cannot move an action or invent a new financial assignment."""
    chosen = [e["value"] for side, _, e in inputs if side == group["choose"]]
    output = [entry["value"] for _, entry in selected]
    for field, _ in LINKS:
        require({n for row in chosen for n in row[field]} == {n for row in output for n in row[field]},
                f"{field} · אין לשנות שיוך או תלות בתיקון")
    for row in output:
        originals = [r for r in chosen if set(row["positions"]).intersection(r["positions"])]
        require(originals and (len(output) == 1 or any(
            set(r["positions"]) == set(row["positions"]) and r["ref"] == row["ref"]
            and set(r["depends_on"]) == set(row["depends_on"]) for r in originals)),
            "זהות הפעולה או הקישורים אינם תואמים לקריאה")
        if len(chosen) == len(output) == 1:
            require(row["ref"] == chosen[0]["ref"], "הפניית הפעולה השתנתה")
    def restrictions(rows):
        return {(f["kind"], normal(f["value"])) for row in rows for f in row["facts"]
                if f["kind"] in ("condition", "exception", "dependency")}
    originals = [e["value"] for _, _, e in inputs]
    require(restrictions(chosen) <= restrictions(output) <= restrictions(originals),
            "חסר תנאי, חריג או תלות מהפעולה שנבחרה או נוסף סייג ללא תמיכה")
    if len(chosen) == len(output) == 1:
        before, row = chosen[0], output[0]
        require(row["type"] != "context" or before["type"] == "context", "אין להמיר הכרעה ברקע")
        for field in ("subject", "authority", "type", "action_date", "date_role"):
            require(any(row[field] == r[field] for r in originals), f"{field} · אין תמיכה מקריאה עצמאית")
        if not any(row["summary"] == r["summary"] for r in originals):
            validation.contained(row["summary"], row["proof"], field="summary")
        def protected(r):
            # A ruling may link an existing interpretation to its quotations.
            # Attestation of those citations is checked in check_material.
            return Counter(signature({k: v for k, v in f.items() if k != "support"})
                           for f in r["facts"] if f["kind"] != "amount")
        require(protected(before) <= protected(row) <= sum(map(protected, originals), Counter()),
                "אין להוסיף או לגרוע עובדות ללא בסיס בקריאה שנבחרה")
        for fact in before["facts"]:
            if fact.get("support"):
                require(any(other.get("support") and all(fact[k] == other.get(k) for k in ("kind","role","value"))
                            for other in row["facts"]), "אין להשמיט את בסיס הפירוש")
        require(set(before["gaps"]) <= set(row["gaps"]), "אין להסתיר חוסרים")

    def claims(rows):
        return Counter(key for row in rows for f in row["facts"]
                       if f["kind"] == "amount" and (key := money.claim(f)) is not None)
    sides = [claims([e["value"] for s, _, e in inputs if s == side]) for side in ("a", "b")]
    actual = claims(output)
    # A reader may have captured components as text. The adjudicator may
    # structure those very same amounts if both readers and the original
    # row independently support them. No new total or party is inferred.
    extra = actual - (sides[0] | sides[1])
    if extra and len(output) == 1 and len(inputs) == 2 and all(sides):
        for f in output[0]["facts"]:
            if (f["kind"] == "amount" and extra[money.claim(f)] and
                    all(money.component(f, output[0], r) for r in originals)):
                extra[money.claim(f)] -= 1
    for r in chosen:
        for f in r["facts"]:
            if f.get("group"):
                require(any(t.get("group") == f["group"] and t.get("part") == f["part"]
                            and money.claim(t) and money.claim(f) and money.claim(t)[:3] == money.claim(f)[:3]
                            for row in output for t in row["facts"]),
                        "אין להסיר או להחליף שורת חישוב")
    require(not +extra and sides[0] & sides[1] <= actual and actual.total() >= claims(chosen).total(),
            "שיוך כספי חסר או ללא תמיכת קורא. שמור יחד סימן, סכום, מכפיל, מטבע, בעלים, תקופה ושלב.")


def corroborate_meeting(entry, inputs, choice, attested, replacement):
    row = entry["value"]
    prior = next(e["value"] for side, _, e in inputs if side == choice)
    other = next(e for side, _, e in inputs if side != choice)
    if replacement:
        require(not entry["error"], entry["error"])
        require(not prior.get("uncertainty") and prior["matches_target"] and prior["kind"] == row["kind"],
                "אין לעקוף ספק בזיהוי המסמך")
        require(prior["dates"] == row["dates"] or
                (other["value"]["dates"] == row["dates"] and not other["error"]
                 and len(prior["dates"]) <= len(row["dates"]) and not prior.get("date")),
                "אין לגרוע תאריך או לשנות מועד קובע מאומת")
        for k in ("issuer", "authority", "meeting_type", "number"):
            if prior[k] != row[k]:
                require(row[k] and other["value"][k] == row[k] and not other["error"],
                        f"{k} · תיקון ללא תמיכת הקריאה האחרת")
    for field, indices in entry.get("interpretations", {}).items():
        require(not other["error"] and row[field] == other["value"][field]
                and row["issuer"] == other["value"]["issuer"]
                and row["meeting_type"] == other["value"]["meeting_type"],
                f"{field} · אין אימות עצמאי לאותו צירוף כותרות")
        for i in indices:
            p = row["proof"][i-1]
            for witnesses in (other["value"]["proof"], attested):
                require(any(w["page"] == p["page"] and original_span(w["quote"], p["quote"])
                            for w in witnesses), f"{field} · יש לאמת ולצטט את כל חלקי הכותרת")
        row.setdefault("interpretations", {})[field] = dict(citations=indices, method="composite")


def check_material(inputs, selected, attested, source):
    rows = [e["value"] for _, _, e in inputs]
    output = [e["value"] for _, e in selected]
    if len(output) == 1 and all(sum(s == side for s,_,_ in inputs) <= 1 for side in ("a","b")):
        for kind in ("condition", "exception", "dependency"):
            require(max(sum(f["kind"] == kind for f in r["facts"]) for r in rows)
                    <= sum(f["kind"] == kind for f in output[0]["facts"]),
                    "חסר תנאי, חריג או תלות מאחת הקריאות")
    for row in output:
        for i, f in enumerate(row["facts"]):
            if f.get("support"):
                for n in f["support"]["citations"]:
                    p = row["proof"][n-1]
                    require(any(q["page"] == p["page"] and original_span(q["quote"], p["quote"])
                                for q in attested), f"facts/{i} · נדרש אישור לכל קטע בבסיס הפירוש")
            elif f["kind"] in ("condition", "exception", "dependency"):
                # A different condition in the other reading cannot stand in
                # for a source link supporting the selected interpretation.
                parts = normal(f["value"]).rstrip(".").split(";")
                require(all(part.strip() and any(part.strip() in normal(p["quote"]) for p in row["proof"])
                            for part in parts),
                        f"facts/{i} · חסרה ראיה לסייג. קשר ב־support לציטוטים התומכים ואמת בהכרעה")
            if f["kind"] == "amount" and validation.decimal(f["scale"]) != 1:
                if not any(c.isdecimal() for c in f["value"]):
                    validation.contained(f["value"], attested)
                    continue
                index, _ = money.locate(f, row["proof"], source)
                p = row["proof"][index]
                require(any(q["page"] == p["page"] and original_span(q["quote"], p["quote"])
                            for q in attested), "scale · נדרשת הכרעה המצטטת את שורת המספר והמכפיל")
                for n in f.get("basis", {}).get("context", []):
                    context = row["proof"][n-1]
                    require(any(q["page"] == context["page"] and original_span(q["quote"], context["quote"])
                                for q in attested), "scale · צטט גם את הכותרות שבבסיס הפירוש")
            if row["type"] == "ratified" and f["kind"] == "reference":
                validation.contained(f["value"], attested, field="reference")


def verify(group, entries, source, seen, path, issues):
    """Check the ruling's references, transcriptions and selected output, never its wording."""
    section, choice = group["section"], group["choose"]
    inputs = [(side, n, entry) for (_, side, n), entry in zip(members(group), entries)]
    pages = {p["page"] for p in proofs([e["value"] for e in entries]) if p["page"] in source.text}
    issues.extend(validation.citation_issues(group, source, seen, path))
    # Invalid text cannot serve as a witness for another quotation.
    bad = {issue["path"] for issue in issues}
    edits = [p for p in group["proof"] if "replace" in p]
    meetings = [p["meeting"] for p in group["proof"] if "meeting" in p]
    if meetings:
        require(section == "meeting" and choice in ("a","b") and len(meetings) == 1 and not edits,
                "תיקון יחיד אפשרי רק להכרעת הישיבה")
    if edits:
        require(choice in ("a", "b") and len(group[choice]) == 1 and not group["items"],
                "תיקון ראיה מחייב בחירת רשומה יחידה ללא החלפת פעולה")
    attested = [p.get("evidence", p) for i, p in enumerate(group["proof"])
                if "meeting" not in p and f"{path}/proof/{i}" not in bad and f"{path}/proof/{i}/evidence" not in bad]
    for p in attested:
        validation.cite(p, source, seen)
    selected = []
    if choice in ("a", "b"):
        if group["items"]:
            selected = [(f"{path}/items/{i}", validation.unit("items", row, source, seen))
                        for i, row in enumerate(group["items"])]
        else:
            selected = [(f"disputes/{section}/{side}/{n}/value", e)
                        for side, n, e in inputs if side == choice]
        witnesses = list(proofs([e["value"] for side, _, e in inputs if group["items"] or side != choice]))
        if meetings:
            selected = [(path + "/meeting", validation.unit("meeting", meetings[0], source, seen))]
        if edits and not issues:
            field, entry = selected[0]
            selected = [(field, corrected(section, entry, edits, witnesses, source, seen))]
        for field, entry in selected:
            if not group["items"] and (entry["error"] or pages - seen):
                issues.extend(validation.citation_issues(entry["value"], source, seen, field))
            issues.extend(visual_issues(entry["value"], field, source, seen, witnesses, attested, group["items"]))
    validation.hebrew(group["reason"])
    require(pages <= seen, f"חסרות תמונות מקור {sorted(pages - seen)}")
    if issues:
        affected = ", ".join(map(str, sorted({i["page"] for i in issues})))
        raise ValueError(f"ציטוטים לאימות · {len(issues)} · עמודים {affected}")
    if choice == "unable_to_judge":
        require(not group["items"] and attested, "נדרש ציטוט לאי הוודאות, ללא הגשת פעולה")
        return []
    require(group["proof"] or group["items"], "חסרה ראיה להכרעה")
    if choice == "unsupported":
        require(not group["items"], "אין להגיש פעולה שאינה מבוססת")
        return []
    require(group[choice], "הצד שנבחר חסר")
    require(not group["items"] or section == "items", "תיקון פעולות שייך לפעולות בלבד")
    for field, entry in selected:
        require(not entry["error"], f"{field} · {entry['error']}")
    if section == "meeting":
        # Preserve the immutable disputes even when recording a derived field.
        entry = deepcopy(selected[0][1])
        corroborate_meeting(entry, inputs, choice, attested, meetings)
        return [entry]
    if group["items"]:
        check_rewrite(group, inputs, selected)
    if section == "items":
        check_material(inputs, selected, attested, source)
    return [entry for _, entry in selected]


def link_offset(group, side, n, count):
    """A joint outcome has one target. Separate outcomes keep only known identities."""
    if count == 1:
        return 0
    if side == group.get("choose") and not group.get("items") and count == len(group[side]):
        return group[side].index(n)
    return None


def ambiguous_links(groups, inventory):
    """Flag ambiguous destinations even when the referring answer still needs proof."""
    ambiguous = {}
    for path, group in groups:
        count = len(group["items"] or group[group["choose"]])
        if count > 1:
            for section, side, n in members(group):
                if link_offset(group, side, n, count) is None:
                    ambiguous[section, side, n] = path
    for path, group in groups:
        if group["section"] != "items":
            continue
        side = group["choose"]
        rows = group["items"] or [inventory["items", side, n]["value"] for n in group[side]]
        for i, row in enumerate(rows):
            item = f"items/{i}" if group["items"] else f"{side}/{group[side][i]}"
            for field, section in LINKS:
                for j, n in enumerate(row[field]):
                    target = ambiguous.get((section, side, n))
                    if target:
                        yield (f"{path}/{item}/{field}/{j}",
                               f"היעד {section}/{side}/{n} אינו חד משמעי בקבוצה {target}. "
                               "בדוק את הקשר במקור. התאם נושאים נפרדים בהכרעות נפרדות עם ראיות "
                               "לכל התאמה. אל תפצל הצבעה משותפת ואל תנחש לפי סדר.")


def resolve(pending, answer, source, seen):
    """Each local reference is consumed once. Invalid rulings hold only affected rows."""
    inventory = {(section, side, int(n)): entry for section, packet in pending.items()
                 for side, rows in packet.items() for n, entry in rows.items()}
    groups = deepcopy(answer["resolutions"])
    counts = Counter(ref for g in groups for ref in members(g))
    handled, resolved, errors, proposed, details = set(), [], {}, [], {}
    for index, group in enumerate(groups):
        refs = members(group)
        try:
            validation.structure(group, C.RESOLUTION)
            require(refs and all(counts[r] == 1 and r in inventory for r in refs),
                    "מיקום כפול, חסר או לא מוכר במחלוקת")
            if group["section"] == "meeting":
                require(len(refs) == 2, "הכרע בזהות המסמך בשתי הקריאות יחד")
        except ValueError as exc:
            errors[f"resolutions/{index}"] = str(exc)
            continue
        handled.update(refs)
        path = f"resolutions/{index}"
        if group["choose"] in ("a", "b") and group[group["choose"]]:
            proposed.append((path, group))
        issues = []
        try:
            selected = verify(group, [inventory[r] for r in refs], source, seen, path, issues)
        except ValueError as exc:
            # Preserve both readings and the attempted ruling together for Desk review.
            group["error"] = errors[path] = str(exc)
            if issues:
                group["citation_issues"] = details[path] = issues
            selected = []
        resolved.append((group, [e["value"] for e in selected]))
    errors.update(ambiguous_links(proposed, inventory))
    for section, side, n in inventory.keys() - handled:
        errors[f"{section}/{side}/{n}"] = "חסרה הכרעה תקינה"
    return resolved, dict(sorted(errors.items())), details


def project(row, source=None):
    """Derive display fields. Only proof contains source wording, never promote a summary to a quote."""
    if "facts" not in row:
        return row
    facts = []
    for f in row["facts"]:
        if f["kind"] == "amount":
            f = dict(f, role=f["stage"])
            if source and "at" not in f and any(c.isdecimal() for c in f["value"]):
                index, (_, _, printed) = money.locate(f, row["proof"], source)
                if printed != f["value"] or "basis" in f:
                    f.update(printed=printed, citation=index + 1)
        elif f["kind"] == "vote":
            f = dict(f, role="הצבעה", value=f.get("outcome", "פירוט הקולות"))
        facts.append(f)
    # Only legacy records lack the source reader's explicit scope.
    scope = row.get("scope")
    if scope is None:
        scope = "group" if any(f["kind"] == "component" for f in facts) else "single"
    return dict(row, facts=facts, scope=scope,
                operative=None, title=row["subject"] if "presence" in row else
                TAXONOMY.get(row["type"], {}).get("he", "הקשר") + " · " + row["subject"],
                topics=[row["subject"]], question=None, background=[])


def reading(answer, images, audit):
    return dict(answer, pages_seen=images, complete=True, coverage=audit,
                items=[dict(project(it), title=None, topics=[]) for it in answer["items"]])


def key(section, n):
    return "meeting" if section == "meeting" else f"{section}:{n}"


def bound_readings(group, inputs, offset):
    """Only a selected, unmodified inventory defines the order within a group."""
    outputs = group.get("items") or group.get(group.get("choose"), [])

    def member(side, rows):
        if len(rows) == 1 and len(outputs) <= 1:
            return rows[0]
        if (group.get("choose") == side and not group.get("items") and not group.get("error")
                and offset is not None and offset < len(group[side])):
            position = group[side][offset]
            return next((r for r in rows if r["position"] == position), None)
        return None

    return dict(initial=member("a", inputs["initial"]), independent=member("b", inputs["independent"]))


def assemble(source, a, b, agreed, pending, stage=None):
    """Bind reviewed groups back to reader positions. Rebase links only to identifiable outputs."""
    resolved, errors, _ = resolve(pending, stage["answer"] if stage else {"resolutions": []},
                                  source, set(stage["images"]) if stage else set())
    log, links, origins, blocked = {}, {}, {}, {}
    next_id = {s: len(a[s]) + 1 for s in C.SECTIONS}
    used = set()
    groups = [(g, [a[g["section"]][g["a"][0]]["value"]]) for g in agreed] + resolved
    for group, values in groups:
        used.update(members(group))
    # Keep every disputed input visible on a missing, interrupted or malformed ruling.
    for section, packet in pending.items():
        for side, rows in packet.items():
            for n in rows:
                if (section, side, int(n)) not in used:
                    if section == "meeting" and side == "b":
                        continue
                    group = dict(section=section, a=[], b=[])
                    group[side] = [int(n)]
                    if section == "meeting":
                        group["b"] = [1]
                    groups.append((group, []))

    for group, values in groups:
        section = group["section"]
        choice = group.get("choose")
        ruling = group if "reason" in group else None
        positions = group["a"][:]
        output_ids = []
        inputs = {role: [dict(rows[section][n], position=n) for n in group[side]]
                  for side, role, rows in (("a", "initial", a), ("b", "independent", b))}
        for offset, value in enumerate(values or [None]):
            if not positions:
                positions.append(next_id[section])
                next_id[section] += 1
            n = positions.pop(0)
            slot = key(section, n)
            output_ids.append(n)
            result = "confirmed"
            if not choice or group.get("error"):
                result = "validation_incomplete"
            elif choice == "unable_to_judge":
                result = choice
            elif (choice != "a" or group.get("items") or len(group["a"]) != len(values)
                  or any("replace" in p or "meeting" in p for p in group.get("proof", []))):
                result = "corrected"
            reason = group.get("error") or group.get("reason") or (value or {}).get("reason") or (
                "שתי קריאות מקור תואמות" if value else "חסרה הכרעת מקור תקינה")
            entry = log[slot] = dict(**bound_readings(group, inputs, offset), adjudication=ruling,
                                     final=deepcopy(value), result=result, reason=reason)
            if any(len(rows) > 1 for rows in inputs.values()):
                entry["members"] = inputs
            if choice == "unsupported" and not group.get("error"):
                entry["unsupported"] = True
            if value is None:
                blocked[slot] = reason
            else:
                origins[slot] = group
        if values:
            for section, side, n in members(group):
                offset = link_offset(group, side, n, len(values))
                if offset is not None:
                    links[section, side, n] = output_ids[offset]
    return materialize(source, log, origins, links, blocked, [f"{k} · {v}" for k, v in errors.items()])


def relationships(log):
    """Trace immutable reader positions, including shared and transitive blockers."""
    targets = defaultdict(set)
    for slot, record in log.items():
        section = slot.partition(":")[0]
        for role in ("initial", "independent"):
            entry = record.get(role)
            if entry and entry.get("position"):
                targets[role, section, entry["position"]].add(slot)
    links = defaultdict(set)
    for slot, record in log.items():
        if not slot.startswith("items:"):
            continue
        group = record.get("adjudication") or {}
        for side, role in (("a", "initial"), ("b", "independent")):
            if group.get("choose") in ("a", "b") and group["choose"] != side:
                continue
            entry = record.get(role) or {}
            row = group["items"][0] if len(group.get("items", [])) == 1 else entry.get("value") or {}
            for field, section in LINKS:
                for n in row.get(field, []):
                    links[slot].update(targets.get((role, section, n), ()))
        if "meeting" in log:
            links[slot].add("meeting")
    for slot, refs in links.items():
        queue = list(refs)
        while queue:
            new = links.get(queue.pop(), set()) - refs
            refs.update(new)
            queue.extend(new)
        refs.discard(slot)
    return links


def compatible_without_resolution(kind, vote):
    """The source reader distinguishes a nonbinding request from a missing vote."""
    return kind in {"reported", "discussed", "proposed"} or (
        kind == "recommended" and vote == "inapplicable")


def no_resolution_link(kind, vote, disposition):
    """Both agents identify what was decided. A recorded vote needs explicit scope."""
    if disposition is None:
        return compatible_without_resolution(kind, vote)  # historical proposals
    return disposition == "separate_scope" or (disposition == "nonbinding" and not isinstance(vote,dict))


def materialize(source, log, origins, links, blocked, issues):
    meeting = log["meeting"]["final"]
    agenda = {k: e["final"] for k, e in log.items() if k.startswith("agenda:") and not e.get("redundant")}
    dependencies, duplicates, covered = {}, defaultdict(list), set()
    for slot, group in origins.items():
        if not slot.startswith("items:"):
            continue
        row = log[slot]["final"]
        for field, section in LINKS:
            sides = [group["choose"]] if "reason" in group else ["a", "b"]
            targets = [[links.get((section, side, n)) for n in row[field]] for side in sides]
            if None in targets[0] or targets[0] != targets[-1]:
                blocked[slot] = "קישור חסר או לא מוכרע"
            else:
                row[field] = list(dict.fromkeys(targets[0]))
        if slot in blocked:
            continue
        # The source reviewer independently verifies the type and vote against
        # the selected reading. A missing vote alone cannot establish intent.
        material = group.get("material") or {}
        if not no_resolution_link(row["type"], material.get("vote"), material.get("disposition")) and any(
                (agenda.get(key("agenda", n)) or {}).get("outcome") == "no_decision"
                for n in row["positions"]):
            blocked[slot] = "Conflicting agenda coverage"
            continue
        covered.update(key("agenda", n) for n in row["positions"])
        dependencies[slot] = {key("items", n) for n in row["depends_on"]}
        if row["type"] in TAXONOMY:
            duplicates[signature(row)].append(slot)
    for slots in duplicates.values():
        if len(slots) > 1:
            blocked.update(dict.fromkeys(slots, "פעולה כפולה"))
    # Trace coverage before applying document and transitive holds. An agenda
    # entry can be cited by an action with its own independent local problem.
    refs = relationships(log)
    mentioned = covered | {k for targets in refs.values() for k in targets}
    no_decision = sorted(agenda.keys() - mentioned - blocked.keys())
    for slot in no_decision:
        if (agenda[slot] or {}).get("outcome") == "action":
            blocked[slot] = "Missing decision for agenda entry"
            continue
        log[slot]["no_recorded_decision"] = True
        if not log[slot].get("adjudication"):
            blocked[slot] = "נושא ללא הכרעה מתועדת או בירור כיסוי"
    ready = set()
    while new := {k for k, deps in dependencies.items()
                  if k not in blocked and k not in ready and deps <= ready
                  and log[k]["final"]["type"] in TAXONOMY}:
        ready.update(new)
    for slot in dependencies.keys() - ready:
        if log[slot]["final"]["type"] != "context":
            blocked.setdefault(slot, "תלות לא פתורה או מעגלית")
    if not meeting or meeting["kind"] != "original":
        for slot in sorted(ready):
            log[slot]["document_hold"] = True
            blocked[slot] = "אין פרוטוקול מקורי מאומת"
        ready.clear()
    for slot, targets in refs.items():
        for ref in sorted(targets):
            target = log[ref]
            if ref in blocked or target["result"] == "corrected":
                target.setdefault("affects", []).append(slot)
    for slot, reason in blocked.items():
        if slot in refs:
            log[slot]["blocked_by"] = sorted(refs[slot] & blocked.keys())
        if log[slot]["final"] is not None:
            log[slot].update(candidate=log[slot]["final"], final=None, reason=reason, result="validation_incomplete")
    records = []
    for slot in sorted(ready, key=lambda k: int(k.split(":")[1])):
        row = project(log[slot]["final"], source)
        action = row["action_date"]
        day = meeting["date"] if row["date_role"] == "meeting" else action and action["value"]
        records.append(dict(row, id=source.info["document"] + "/" + slot, day=day,
                            action_date=action and action["value"], action_date_evidence=action))
    if blocked or issues:
        status = "partial" if records else "needs_review"
    else:
        status = "context" if meeting["kind"] == "context" else "complete"
    return dict(status=status, meeting=meeting, no_decision=no_decision, agenda={k: log[k]["final"] for k in agenda},
                review=log, records=records, blocked=blocked, issues=issues, human_review=False)
