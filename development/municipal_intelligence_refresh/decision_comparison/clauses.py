"""Locate literal clauses. Only the independent reader of a full context can judge its meaning."""
import re

from development.municipal_intelligence_refresh.decision_hebrew.evidence import normal, original_span, percentage_context, require


# These are layout marks, not evidence that the list was voted on as one action.
MARKER = r"(?:[✓✔•▪◦‣*–—-]|\(?\d{1,3}[.)])"
LIST_START = re.compile(r"(?:^|[\n:])\s*" + MARKER + r"\s*$")
LIST_NEXT = re.compile(r"^\s*"+MARKER+r"\s+")
COMMAS = (",", "،", "，")


def unique(text, fragment):
    pos = text.find(fragment)
    return bool(fragment) and pos >= 0 and text.find(fragment, pos+1) < 0


def enclosing(proof, source):
    """Do not let a shortened text quotation manufacture its own start or end."""
    quote = proof["quote"]
    page = source.text[proof["page"]]
    if not page or normal(quote) not in normal(page):
        return quote  # Image-only text remains subject to full visual verification.
    require(unique(normal(page),normal(quote)), "ציטוט חוזר ללא מיקום ייחודי בעמוד")
    span = original_span(page,quote)
    require(span, "מיקום הציטוט אינו חד משמעי")
    start = page.index(span)
    end = start + len(span)
    lo = page.rfind("\n",0,start) + 1
    hi = page.find("\n",end)
    hi = len(page) if hi < 0 else hi
    # A wrapped comma and a list introduction can be on the preceding line.
    if lo and page[:lo].rstrip().endswith(COMMAS):
        lo = page.rfind("\n",0,lo-1) + 1
    elif lo and LIST_NEXT.match(page[lo:hi]):
        # Extend through earlier list entries only as far as their heading.
        while lo:
            prev = page.rfind("\n",0,lo-1) + 1
            line = page[prev:lo].strip()
            if line and not LIST_NEXT.match(line) and not line.endswith(":"):
                break
            lo = prev
            if line.endswith(":"):
                break
    if hi < len(page) and (page[lo:hi].rstrip().endswith(COMMAS)
                           or page[hi:].lstrip().startswith(COMMAS)):
        hi = page.find("\n",len(page)-len(page[hi:].lstrip()))
        hi = len(page) if hi < 0 else hi
    return page[lo:hi].strip()


def inspect(operative, proof, source):
    """Return a pending scope question, never a semantic approval."""
    quote = proof["quote"]
    op = original_span(quote,operative)
    require(op and unique(normal(quote),normal(op)), "לא ניתן לזהות סעיף אופרטיבי יחיד")
    context = enclosing(proof,source)
    # The enclosing line may contain repeated clauses. Locate via the supplied
    # citation, never via the first occurrence of the clause on the page.
    anchor = original_span(context,quote)
    require(anchor, "חסר מיקום לציטוט ההקשר")
    clause = original_span(anchor,op)
    require(clause, "חסר סעיף אופרטיבי בהקשר")
    offset = context.index(anchor) + anchor.index(clause)
    left, right = context[:offset], context[offset+len(clause):]
    before, after = "none", "none"
    if LIST_START.search(left):
        before = "list"
    elif left.rstrip().endswith(COMMAS):
        before = "comma"
    elif left.strip() and not left.rstrip().endswith((".",":",";","!","?")):
        require("\n" in left[len(left.rstrip()):], "חסר תחילת הסעיף האופרטיבי")
        before = "continuation"
    tail = right.lstrip()
    require(not clause.rstrip().endswith(COMMAS)
            and not (re.search(r"\d\.$",clause) and re.match(r"\d",right)), "סעיף אופרטיבי קטוע")
    if LIST_NEXT.match(right):
        after = "list"
    elif tail.startswith(COMMAS):
        require(tail[1:].strip() and not re.match(r"^\d[,،，]\d",clause[-1:]+tail),
                "סעיף אופרטיבי קטוע")
        after = "comma"
    elif tail and not clause.rstrip().endswith((".", "!", "?")) and not re.match(r"^(?:[.;](?:\s|$))",tail):
        require("\n" in right[:len(right)-len(tail)], "חסר סוף הסעיף האופרטיבי")
        after = "continuation"
    if before != "none" or after != "none":
        return dict(page=proof["page"], operative=operative, context=context, before=before, after=after)
    return None


def questions(operative, primary, others, source):
    """A short selected excerpt cannot suppress broader evidence of a possible cut."""
    result = []
    require(normal(operative) in normal(primary["quote"]), "חסר סעיף אופרטיבי בציטוט הראשון")
    for p in [primary, *others]:
        if p["page"] != primary["page"] or normal(operative) not in normal(p["quote"]):
            continue
        question = inspect(operative, p, source)
        if question and question not in result:
            result.append(question)
    return result


def context_covered(witness, expected, page):
    # Only a unique surrounding passage can use a display-gap equivalence.
    # Operative wording, primary proof, page and scope are checked separately.
    if unique(normal(witness),normal(expected)):
        return True
    key = percentage_context(expected)
    return unique(percentage_context(witness),key) and unique(percentage_context(page),key)


def confirm(operative, primary, others, pick, source):
    """An explicit, clause-specific judgment must cover every disputed margin in one citation."""
    witnesses = pick["proof"]
    pending = questions(operative, primary, [*others,*witnesses], source)
    checks = [c for c in pick.get("clause_checks",[]) if normal(c["operative"]) == normal(operative)]
    if not pending and not checks:
        return None
    require(len(checks)==1, "נדרש אימות עצמאי יחיד של גבולות הסעיף")
    check = checks[0]
    require(0 <= check["proof"] < len(witnesses), "הפניה שגויה לראיית ההקשר")
    witness = witnesses[check["proof"]]
    context = normal(witness["quote"])
    require(witness["page"] == primary["page"] and unique(context,normal(operative))
            and unique(context,normal(primary["quote"])), "אין אישור רצוף לסעיף ולציטוט באותו עמוד")
    require(all(context_covered(witness["quote"], q["context"], source.text[q["page"]]) for q in pending),
            "חסרה ראיית ההקשר המלא משני צדי הסעיף")
    require(re.search("[א-ת]",check["reason"]), "חסר נימוק לגבולות הסעיף")
    for side in ("before","after"):
        cuts = {q[side] for q in pending} - {"none"}
        allowed = {"none"}
        if cuts == {"list"}:
            allowed = {"list"}
            if side == "before":
                left = witness["quote"].partition(original_span(witness["quote"],operative) or operative)[0]
                marker = LIST_START.search(left)
                require(marker and left[:marker.start()].strip(), "חסרה כותרת הרשימה בהקשר")
        elif cuts and "list" not in cuts:
            allowed = {"separate_action"}
            if side == "before":
                allowed.add("introduction")
        require(check[side] in allowed, "חסר אישור שההקשר אינו משנה את ההכרעה")
    return witness if pending else None
