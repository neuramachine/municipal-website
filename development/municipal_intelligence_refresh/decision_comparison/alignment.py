"""Localize competing readings by source passage. An edge is never a validation vote."""
from collections import defaultdict
from itertools import combinations
import re

from development.municipal_intelligence_refresh.decision_hebrew.evidence import normal, original_span


def tokens(text):
    # For location only. Do not normalize a digit, join numbers or edit a witness.
    text = re.sub(r'(?<=\d):\s+(?=\d)', ':', normal(text)) if isinstance(text,str) else ""
    return tuple(re.findall(r'\w+(?:[.,:/-]\d+)*|[^\w\s]', text.rstrip(".")))


def offsets(needle, text):
    return [i for i, word in enumerate(text) if word == needle[0] and text[i:i+len(needle)] == needle]


def profile(row, pages):
    """Only legacy reference actions use the entire quote as their location."""
    primary = []
    for proof in row.get("proof", []):
        page, quote = proof["page"], proof["quote"]
        if type(page) != int or page < 1 or (pages is not None and page not in pages):
            continue
        if proof.get("source") == "text":
            if pages is not None and not original_span(pages[page], quote):
                continue
        elif proof.get("source") != "visual":
            continue
        part = tokens(quote)
        if part:
            primary.append((page, part, part))
    return primary


def common(x, y, pages):
    page, a, qa = x
    if page != y[0]:
        return None
    b, qb = y[1:]
    short, long = sorted((a, b), key=len)
    if not offsets(short, long):
        # Quoted multi-sentence passages can have an internal transcription
        # dispute. Require the same complete sentences on both ends.
        if "." not in short or "." not in long:
            return None
        first, last = short[:short.index(".")], short[len(short)-short[::-1].index("."):]
        if (len(first) < 4 or len(last) < 4 or long[:len(first)+1] != first+(".",)
                or long[-len(last)-1:] != (".",)+last):
            return None
        short = first
    # If the clause recurs, the enclosing citations must locate the same occurrence.
    indexed = pages.get(page, ()) if pages else ()
    positions = offsets(short, indexed)
    if len(positions) > 1:
        def locations(q):
            return {i+j for i in offsets(q, indexed) for j in offsets(short, q)}
        hits = locations(qa)
        if len(hits) != 1 or hits != locations(qb):
            return None
        positions = list(hits)
    return dict(page=page, passage=" ".join(short), token_offset=positions[0] if positions else None)


def evidence(a, b, primary, other, pages):
    if not primary or not other:
        return None
    topics = [set(tokens(r.get("subject"))) | set(tokens(r.get("scope"))) for r in (a, b)]
    grouped = any(r.get("scope") == "group" for r in (a,b))
    authorities = [tokens(r.get("authority")) for r in (a,b)]
    if (all(authorities) and not set(authorities[0]).intersection(authorities[1])
            and all(any(offsets(name, context) for _,_,context in parts)
                    for name,parts in zip(authorities,(primary,other)))):
        return None
    for u in primary:
        for v in other:
            hit = common(u, v, pages)
            if not hit:
                continue
            words = {t for t in hit["passage"].split() if t.isalpha()}
            grounded = [bool(words.intersection(s)) for s in topics]
            if all(grounded) or (any(grounded) and (grouped or u[1] != v[1])):
                return hit
    return None


def layout(left, right, prefix, source=None):
    """Connected alternatives get one dispute. Only isolated pairs share a slot."""
    rows = {(side, k):v for side, items in (("a",left),("b",right)) for k,v in items.items()}
    text = source.text if source is not None else None
    pages = {n:tokens(t) for n,t in (text or {}).items()}
    profiles = {k:profile(r,text) for k,r in rows.items()}
    graph = defaultdict(set)
    links = {}
    for u, v in combinations(rows, 2):
        if u[0] == v[0]:
            # Extra context in a citation does not create a second action.
            if not profiles[u] or profiles[u] != profiles[v]:
                continue
        witness = evidence(rows[u], rows[v], profiles[u], profiles[v], pages)
        if witness:
            graph[u].add(v)
            graph[v].add(u)
            links[u,v] = witness

    groups, mapping = {}, {}
    next_slot = max((int(k.removeprefix(prefix)) for k in left), default=0) + 1
    seen = set()
    for start in rows:
        if start in seen:
            continue
        todo, members = [start], set()
        while todo:
            node = todo.pop()
            if node not in members:
                members.add(node)
                todo.extend(graph[node])
        seen.update(members)
        a, b = [[k for k in items if (s,k) in members] for s,items in (("a",left),("b",right))]
        duplicates = sorted({u[0] for u,v in links if u in members and u[0] == v[0]})
        if len(a) == len(b) == 1:
            kind = "one"
            mapping[b[0]] = a[0]
        else:
            kind = ("duplicate" if duplicates else "missing" if len(members)==1 else
                    "grouping" if min(len(a),len(b))==1 else "ambiguous")
            for k in b:
                mapping[k] = prefix + str(next_slot)
                next_slot += 1
        slots = list(dict.fromkeys(a + [mapping[k] for k in b]))
        group = dict(kind=kind, a=a, b=b, slots=slots, duplicates=duplicates,
                     evidence=[dict(left=u[0]+"."+u[1],right=v[0]+"."+v[1],**w)
                               for (u,v),w in links.items() if u in members])
        for key in slots:
            groups[key] = group
    return mapping, groups


def bundle(pending, groups):
    """Keep the side inventories intact. Null explicitly denotes a missing reading."""
    for key, group in groups.items():
        if key != group["slots"][0] or key not in pending:
            continue
        if len(group["slots"]) > 1:
            choices = {side:{k:pending[k][side] for k in group["slots"] if pending[k][side]} or None
                       for side in ("a","b")}
            for k in group["slots"][1:]:
                del pending[k]
            pending[key] = dict(**choices, dispute=group["kind"])
        elif group["kind"] == "missing":
            pending[key]["dispute"] = "missing"
        elif "shared" not in pending[key]:
            a, b = [pending[key][s] for s in ("a","b")]
            a, b = a.get("value",a), b.get("value",b)
            fields = ("subject","authority","scope","type","disposition","ref","operative","positions",
                      "depends_on","facts","details","day","date_role","action_date","proof","uncertainty")
            pending[key]["different_fields"] = [k for k in fields if a.get(k) != b.get(k)]
        pending[key]["alignment"] = group
    return pending
