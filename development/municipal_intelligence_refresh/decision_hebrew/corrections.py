"""Bounded edits to checked candidate units. No edits to reader packets or source data."""
from collections import Counter, defaultdict
from copy import deepcopy
import re

from . import contract as C, validation
from .evidence import normal, proofs, require


def units(answer):
    for key, rows in answer.items():
        for i, row in enumerate([rows] if key == "meeting" else rows):
            yield f"{key}/{i}", row


def targets(feedback):
    return list(dict.fromkeys("/".join(k.split("/")[:2]) if k.startswith("resolutions/") else k
                              for k in [*feedback["blocked"], *feedback.get("citation_issues", {})]))


def selected(row, packet):
    if "section" not in row:
        return row
    side = row.get("choose")
    if row.get("items"):
        return row["items"][0]
    if side in ("a", "b") and row[side]:
        return packet["disputes"].get(row["section"], {}).get(side, {}).get(
            str(row[side][0]), {}).get("value", {})
    return row


def dependents(answer, packet, section, position):
    if section not in ("items", "meeting", "agenda"):
        return []
    rows = answer.get("items") or []
    if "resolutions" in answer:
        rows = [selected(g, packet) for g in answer["resolutions"] if g["section"] == "items"]
        if section != "meeting":
            group = answer["resolutions"][position]
            side = group.get("choose")
            if side not in ("a", "b"):
                return []
            positions = group[side]
            items = packet["disputes"].get("items", {}).get(side, {})
            rows = {int(n): entry["value"] for n, entry in items.items()}
    else:
        positions = [position + 1]
        rows = dict(enumerate(rows, 1))
    if section == "meeting":
        return ["all"]
    affected = set(positions if section == "items" else ())
    if section == "agenda":
        affected.update(n for n, item in rows.items() if set(positions).intersection(item["positions"]))
    while more := {n for n, item in rows.items() if affected.intersection(item["depends_on"])} - affected:
        affected.update(more)
    if section == "items":
        affected.difference_update(positions)
    return sorted(affected)


def tasks(answer, packet, feedback, source):
    """Group mechanical problems but keep every address, value and source location."""
    inventory = dict(units(answer))
    groups = defaultdict(list)
    for key in targets(feedback):
        raw = inventory.get(key)
        if raw is None or ("resolutions" in answer and validation.diagnostics(raw, C.RESOLUTION)):
            continue
        section = raw.get("section", key.split("/")[0])
        row = selected(raw, packet)
        problem = feedback["blocked"].get(key, "")
        issues = feedback.get("citation_issues", {}).get(key, [])
        field = next((k for k in ("authority", "issuer", "number", "name", "ref") if k+" · " in problem), None)
        fact = re.search(r"facts/(\d+)", problem)
        if issues:
            kind, field = "citation", "proof"
        elif fact:
            kind, field = "fact", fact[0]
        elif field:
            kind = "numbered_evidence" if section == "agenda" else "identity"
        elif "type · " in problem:
            kind, field = "source_review", "type"
        elif section == "meeting":
            kind, field = "identity", "dates"
        elif section == "items" and any(f.get("group") for f in row.get("facts", [])):
            kind, field = "arithmetic", "facts"
        else:
            kind, field = "source_review", "subject"
        value = row.get(field)
        if fact and kind == "fact" and int(fact[1]) < len(row.get("facts", [])):
            value = row["facts"][int(fact[1])]
            if value["kind"] == "amount":
                kind = "amount"
            elif value["kind"] in ("condition", "exception", "dependency", "statement"):
                kind = "support"
        if field == "facts":
            value = [f for f in row["facts"] if f.get("group")]
        citations = list(proofs(row))
        pages = sorted({p["page"] for p in citations if p["page"] in source.text})
        needle = value.get("value") if isinstance(value, dict) else value
        if isinstance(needle, str) and len(normal(needle)) > 2 and not needle.isdecimal():
            pages = sorted(set(pages) | {p for p, text in source.text.items() if normal(needle) in normal(text)})
        examples = [p for p in citations if isinstance(needle, str) and normal(needle) in normal(p["quote"])]
        sample = examples or citations
        groups[section, kind, field].append(dict(unit=key, value=value, pages=pages[:12],
            evidence=[dict(page=p["page"], excerpt=p["quote"][:120]) for p in sample[:2]],
            affects=dependents(answer, packet, section, int(key.split("/")[1]))))
    repair = dict(numbered_evidence="צטט שורה הכוללת גם את המספור ואת הנושא ללא שינוי זיהוי.",
                  identity="בדוק את כותרות המקור, את הזיהוי ואת התאריך. צטט כל חלק בנפרד.",
                  citation="תקן את כל ההפניות המפורטות ב־citation_issues מול העמודים.",
                  amount="שמור שיוך, סימן ומכפיל. קשר ב־basis לשורה המזהה ולכותרת.",
                  support="צטט את הפרט המודפס. לפירוש צרף support עם מיקומי הראיות והסבר.",
                  fact="בדוק את העובדה מול השורה וההקשר.",
                  arithmetic="צטט כל רכיב והוסף שורות line לסך total בכל קבוצה. אל תסיר קבוצה.",
                  source_review="בדוק את הנימוק ואת הראיות. תקן את הרשומה או נמק חסם מסוים.")
    return [dict(section=s, kind=k, field=f, repair=repair[k], records=groups[s,k,f])
            for s,k,f in sorted(groups, key=lambda g: (g[0] != "meeting", g[0] != "agenda"))]


def protect(section, old, new):
    """Identity and dependent links stay pinned even if a full answer is resubmitted."""
    if section == "items":
        for field in ("positions", "depends_on", "ref", "subject"):
            require(old[field] == new[field], "אין לשנות זהות או קישורים של פעולה קיימת")
        require(old["type"] in ("context", "unresolved") or new["type"] != "context",
                "אין להמיר פעולה לרקע")
        require(len(new["facts"]) >= len(old["facts"]), "אין להסיר עובדה")
        for before, after in zip(old["facts"], new["facts"]):
            require(before["kind"] == after["kind"], "אין להחליף זהות עובדה")
            if before.get("group"):
                require(all(before[k] == after[k] for k in ("group", "part")), "אין לגרוע רכיב חישוב")
            if before["kind"] in ("condition", "exception", "dependency", "component"):
                require(all(before[k] == after[k] for k in ("kind", "role", "value"))
                        and (not before.get("support") or after.get("support")), "אין לשנות או להסיר סייג, תלות או רכיב")
            elif before["kind"] not in ("amount", "vote") and before != after:
                validation.contained(after["value"], new["proof"], field="value")
                require(before["role"] == after["role"], "אין לשנות תפקיד עובדה")
            if before["kind"] == "vote":
                require(all(v is None or after[k] is not None for k,v in before.items()), "אין למחוק קולות")
        for added in new["facts"][len(old["facts"]):]:
            if added["kind"] not in ("amount", "vote"):
                validation.contained(added["value"], new["proof"], field="value")
        require(set(old["gaps"]) <= set(new["gaps"]), "אין להסתיר חוסרים")
    elif section == "meeting":
        require(old["kind"] != "original" or new["kind"] == "original", "אין להסתיר ישיבה")
        require(not old["number"] or new["number"], "אין למחוק מספר ישיבה")
        require(Counter(d["role"] for d in old["dates"]) <= Counter(d["role"] for d in new["dates"]),
                "אין למחוק או להחליף תפקיד תאריך")
    elif section == "participants":
        require(validation.person_key(old["name"]) == validation.person_key(new["name"]), "אין להחליף אדם")
    elif section == "agenda":
        require(old["subject"] == new["subject"] and (not old["ref"] or new["ref"]), "אין להסיר זיהוי נושא")
    elif section == "resolutions":
        require(all(old[k] == new[k] for k in ("section", "a", "b")), "אין להעביר הכרעה למחלוקת אחרת")
        require(old.get("choose") not in ("a", "b") or new["choose"] in ("a", "b"),
                "אין למחוק הכרעה. פרט ממצא ממוקד אם אין הכרעה אפשרית")


def changes(previous, value, feedback, allowed):
    """Permit only flagged records. Splitting a group cannot consume another ruling."""
    before, after = dict(units(previous)), dict(units(value))
    require(before.keys() <= after.keys(), "אין להשמיט רשומות")
    changed = []
    if "resolutions" in value:
        # An ambiguous linked destination can require a split and thus reindex
        # following rulings. Pin every other group by its immutable members.
        split = set()
        for k, error in feedback["blocked"].items():
            if k.startswith("resolutions/") and k.count("/") > 1:
                split.update(re.findall(r"resolutions/\d+", error))
        if split:
            def members(group):
                return [(group["section"], s, n) for s in ("a", "b") for n in group[s]]
            require(Counter(m for g in before.values() for m in members(g)) ==
                    Counter(m for g in after.values() for m in members(g)), "אין לשנות את מלאי המחלוקות")
            for key, group in before.items():
                if key in split:
                    continue
                same = [g for g in after.values() if members(g) == members(group)]
                require(len(same) == 1 and (key in allowed or same[0] == group), "אין לשנות מחלוקת אחרת")
                protect("resolutions", group, same[0])
            return [k for k, g in after.items() if g not in before.values()]
    for key, row in after.items():
        old = before.get(key)
        if old == row:
            continue
        if old is not None:
            if feedback.get("invalid") and row == dict(old, reason=row.get("reason")):
                continue
            require(key in allowed, "אין לשנות רשומה שלא נדרשה")
            protect(key.split("/")[0], old, row)
        else:
            require(key.startswith("resolutions/") and any(k.count("/") == 2 for k in allowed),
                    "אין להוסיף רשומה לא קשורה")
        if any(v != (old or {}).get(k) for k,v in row.items() if k != "reason"):
            changed.append(key)
    return changed


def finding(edit, row, source, seen):
    p, claim, reason = edit["proof"], normal(edit["claim"]), normal(edit["reason"])
    validation.cite(p, source, seen)
    validation.hebrew(reason)
    require(p["source"] == "text" and p["page"] in {q["page"] for q in proofs(row)}
            and len(claim) >= 3 and claim in normal(p["quote"]) and claim in reason
            and len(reason.replace(claim, "").split()) >= 4
            and (any(q["page"] == p["page"] and (claim in normal(q["quote"])
                    or normal(q["quote"]) in normal(p["quote"])) for q in proofs(row))
                    or any(claim in normal(f.get("value", "")) for f in row.get("facts", []))),
            "נדרש נימוק פרטני הכולל קטע רלוונטי מהיחידה ומציטוט טקסט בדוק באותו עמוד")


def revise(value, args, schema, packet, source, seen, revision, allowed):
    validation.structure(args, C.tools(schema)[-1]["parameters"])
    require(args["revision"] == revision, "גרסה ישנה. השתמש בגרסה האחרונה בלבד")
    require(args["edits"], "לא התקבל תיקון")
    updated = deepcopy(value)
    inventory = dict(units(updated))
    touched, findings = set(), {}
    for edit in deepcopy(args["edits"]):
        key = edit["unit"]
        section = key.partition("/")[0]
        if key == f"resolutions/{len(updated.get('resolutions', []))}" and schema == C.RULING:
            group = edit.get("record")
            require(group and any(f"{group['section']}/{side}/{n}" in allowed
                    for side in ("a","b") for n in group[side]), "אין מיקום חסר מתאים להכרעה")
            updated["resolutions"].append(group)
            continue
        require(key in allowed and key in inventory, "התיקון אינו ביחידה שנדרשה")
        row = inventory[key]
        mode = next(k for k in ("record", "outcome", "proof", "fact") if k in edit)
        addr = key, mode, edit.get("index")
        require(addr not in touched and not any(k == key and ({mode,m} & {"record","outcome"})
                                                for k,m,_ in touched), "תיקון כפול או חופף")
        touched.add(addr)
        if mode == "outcome":
            if section == "resolutions":
                validation.structure(row, C.RESOLUTION)
            finding(edit, selected(row, packet), source, seen)
            findings[key] = edit
        elif mode == "record":
            validation.structure(edit["record"], C.RESOLUTION if section == "resolutions" else C.SECTIONS[section])
            row.clear()
            row.update(edit["record"])
        else:
            field = "facts" if mode == "fact" else "proof"
            index = edit["index"]
            require(field in row and index >= 0, "שדה או מיקום לא תקין")
            if isinstance(row[field], list):
                require(index <= len(row[field]), "מיקום מחוץ לרשימה")
                row[field][index:index+1] = [edit[mode]]
            else:
                require(index == 0, "ראיה יחידה במיקום אפס")
                row[field] = edit[mode]
    return updated, findings
