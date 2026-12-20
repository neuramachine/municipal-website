"""Source-only action locations and bounded decisions about disputed inventories."""
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import combinations
import re

from . import contract as C, evidence, require, review, validation

MASK = C.array(C.enum("disposition", "action_date", "actors", "finance", "ownership",
                      "voting", "conditions", "dependencies", "background", "citations"))
CHECKS = dict(clause_checks=C.array(review.CLAUSE_CHECK), withhold=MASK, withhold_details=C.array(C.INT))
PART = C.obj(members=C.array(C.STR), select=C.OPT,
             relation=C.enum("one", "joint", "duplicate", "omission", "repair", "unresolved"),
             proof=C.array(C.PROOF), reason=C.STR, uncertainty=C.OPT, **CHECKS)
PICKS = C.obj(resolutions=C.array(dict(anyOf=[
    *review.PICK["anyOf"],
    C.obj(**dict(review.CHOICE, choose=C.enum("a","b","confirm","repair")), **CHECKS),
    C.obj(id=C.STR, choose=C.enum("partition"), parts=C.array(PART))])))

DECIDE = """
בדוק מחדש במקור רק מחלוקות שהועברו אליך. אל תעדיף קורא. לכל מזהה הכרעה אחת.
alignment מציע קשרי מיקום בלבד. אין להסיק זהות מפסקה, הצבעה מסכמת או סכום משותף.
במיפוי a ו־b הם המזהים לפני קישור. השתמש במזהי slots שאחרי הקישור. null מציין היעדר קריאה.
לחלופות בודדות בחר a או b, ול־shared בחר confirm רק אם אומת. ספק מהותי,
חלופות לא תקינות או מחלוקת שאין להפריד בבטחה מחייבים unable_to_judge ונימוק.
אפשר לבחור repair רק כששתי הקריאות מסכימות בליבה ומשלימות פרטים מתחומים שונים.
אין להמציא פרט, למחוק סייג או לחבר טענות סותרות. אמת כל ראיה משתי הקריאות.
במחלוקת עם כמה slots השתמש ב־partition או השאר את כולה לא מוכרעת.
חלק את המזהים של slots בין parts, כל מזהה בדיוק פעם אחת ב־members.
בכל חלק בחר ב־select מזהה קיים אחד שמייצג את הפעולה במלואה. נמק והבא ראיות לכל חלק.
one להתאמה יחידה משני הצדדים, repair להשלמה הדדית של צמד כזה לפי הכלל לעיל,
omission לפעולה שהושמטה מצד אחד, duplicate לכפילות
מוכחת, joint להכרעה משותפת עם כל הרכיבים. לעולם אל תפצל החלטה משותפת או תכפיל
אותה. אם הקשר המוצע שגוי הפרד לפי סעיפים עצמאיים מוכחים. לכל שארית מסופקת רשום
unresolved עם select=null והסבר. אין להכריע במקומה על פי פעולה סמוכה.
לכל בחירה אמת באופן עצמאי את מלוא הסעיף, ציטוטים חזותיים, פרטים שנויים במחלוקת,
רכיבים ותנאים, בתמונות המקור. ב־withhold פרט תחומים מסופקים בלבד והסבר מדוע.
לספק בפרט יחיד ציין ב־withhold_details רק את מיקומו החל מאחת ב־details של
החלופה הנבחרת. שמור את יתר הפרטים המאומתים. בתיקון שתי הרשימות חייבות להיות ריקות.
בכל חיתוך שעולה ב־clause_review או מהקשר רחב יותר יש לציין ב־clause_checks
את operative במלואו ו־proof כאינדקס החל מאפס של ציטוט מסביב לכל החיתוכים בעמוד.
נמק כל גבול. none ללא חיתוך, introduction להקדמה בלבד, separate_action לפעולה
עצמאית נפרדת, list לרכיב ברשימה עם כותרתה. פסיק או סימן רשימה לבדם אינם ראיה.
שלילה, סייג, תנאי, סכום, שיוך, צד, תאריך, הצבעה או המשך מהותי שנותקו מחייבים
material או uncertain ועיכוב הכרעה. בדוק גם עמודי המשך.
"""


def locations(row):
    """An old first citation is a location hint only. Never infer a new operative span."""
    if not row["proof"]:
        return []
    p = row["proof"][0]
    return [(p, row.get("operative", p["quote"]))] + [(c,c["quote"]) for c in row.get("components",[])]


def layout(left, right, source):
    """Connected locations are questions. Only unique pairs can enter the agreement check."""
    rows = {(s,k):v for s,side in (("a",left),("b",right)) for k,v in side.items()}
    align = review.alignment
    pages = {n:align.tokens(t) for n,t in source.text.items()}
    anchors = {}
    for key,row in rows.items():
        anchors[key] = [(p["page"],align.tokens(op),align.tokens(p["quote"])) for p,op in locations(row)
                        if p["page"] in pages and align.tokens(op) and evidence.original_span(p["quote"],op)]
    edges, adjacent = {}, defaultdict(set)
    for u,v in combinations(rows,2):
        for i,a in enumerate(anchors[u]):
            for j,b in enumerate(anchors[v]):
                # An indexed, repeated clause requires the enclosing quotation to locate it.
                if hit := align.common(a,b,pages):
                    adjacent[u].add(v)
                    adjacent[v].add(u)
                    edges[u,v] = dict(left=".".join(u), right=".".join(v), **hit,
                                      left_component=i, right_component=j)
                    break
            if (u,v) in edges:
                break
    groups, mapping, seen = {}, {}, set()
    nxt = max((int(k[1:]) for k in left),default=0)
    for start in rows:
        if start in seen:
            continue
        members, todo = set(), [start]
        while todo:
            node = todo.pop()
            if node not in members:
                members.add(node)
                todo.extend(adjacent[node])
        seen.update(members)
        a,b = [[k for k in side if (s,k) in members] for s,side in (("a",left),("b",right))]
        duplicate = sorted({u[0] for u,v in edges if u in members and u[0]==v[0]
                            and anchors[u][0][:2]==anchors[v][0][:2]
                            and all(review.canonical(rows[u][f])==review.canonical(rows[v][f])
                                    for f in ("subject","scope","authority"))})
        if len(a)==len(b)==1:
            mapping[b[0]] = a[0]
            kind = "one"
        else:
            kind = ("missing" if len(members)==1 else "duplicate" if duplicate else
                    "grouping" if min(len(a),len(b))==1 else "ambiguous")
            for k in b:
                nxt += 1
                mapping[k] = f"r{nxt}"
        slots = list(dict.fromkeys(a+[mapping[k] for k in b]))
        group = dict(kind=kind,a=a,b=b,slots=slots,duplicates=duplicate,
                     evidence=[e for (u,v),e in edges.items() if u in members])
        groups.update({k:group for k in slots})
    return mapping, groups


def localize(row, source, seen):
    """Validate secondary evidence independently. Preserve rejected claims in the private audit."""
    validation.hebrew(row["subject"],row["scope"],row["authority"])
    require(row["proof"] and len(row["components"])!=1, "חסר סעיף או פירוט רכיבים משותפים")
    require(len({(p["page"],evidence.normal(p["quote"])) for p in row["components"]})
            ==len(row["components"]), "רכיב משותף כפול")
    for p in [row["proof"][0],*row["components"]]:
        validation.cite(p,source,seen)
    require(evidence.original_span(row["proof"][0]["quote"],row["operative"]), "אין סעיף בציטוט הראשון")
    gaps = {}
    for i,p in enumerate(row["proof"][1:],1):
        try:
            validation.cite(p,source,seen)
        except ValueError as exc:
            gaps[f"proof/{i}"] = str(exc)
    for i,d in enumerate(row["details"]):
        try:
            validation.hebrew(d["uncertainty"])
            validation.cite(d["proof"],source,seen)
            if d["component"]:
                validation.contained(d["component"], [d["proof"]])
            if d["field"]=="finance":
                if row["components"]:
                    require(d["component"], "חסר שיוך סכום לרכיב בהכרעה משותפת")
                for number in re.findall(r"[+-]?\d+(?:[,.]\d+)*%?",d["value"]):
                    validation.contained(number, [d["proof"]])
                    lines = [line for line in d["proof"]["quote"].splitlines() if number in line]
                    require(len(lines)==1 and lines[0].count(number)==1,
                            "סכום חוזר ללא ראיה ייחודית לרכיב")
                    validation.contained(d["component"],[dict(quote=lines[0])])
            if d["uncertainty"]:
                gaps[f"details/{i}"] = d["uncertainty"]
        except ValueError as exc:
            gaps[f"details/{i}"] = str(exc)
    if gaps:
        row["gaps"] = gaps


def partial(row, extra=(), indices=()):
    """Project supported claims only. No partially supported domain can earn usable credit."""
    data = deepcopy(row)
    require(len(set(indices))==len(indices) and all(1<=i<=len(data["details"]) for i in indices),
            "מיקום פרט מסופק חסר או כפול")
    withheld = set(data["withhold"]) | set(extra)
    mask = set(withheld)
    gaps = data.pop("gaps",{})
    details = []
    for i,detail in enumerate(data["details"]):
        if f"details/{i}" in gaps or i+1 in indices:
            mask.add(detail["field"])
        elif detail["field"] not in withheld:
            details.append(detail)
    data["details"] = details
    data["proof"] = [p for i,p in enumerate(data["proof"]) if f"proof/{i}" not in gaps
                     and (i==0 or "citations" not in withheld)]
    if any(k.startswith("proof/") for k in gaps):
        mask.add("citations")
    data["withhold"] = sorted(mask)
    return data


def check_links(reading):
    for k,row in reading.items():
        if k=="doc":
            continue
        links = row["depends_on"]
        if len(set(links))!=len(links) or any(f"r{n}" not in reading or f"r{n}"==k for n in links):
            row["error"] = "קישור תלות חסר, כפול או עצמי"
        elif links and not any(d["field"]=="dependencies" for d in row["details"]):
            row["error"] = "חסרה ראיית מקור נפרדת לתלות"


def remap(reading, mapping):
    for k,row in reading.items():
        if k!="doc":
            row["depends_on"] = [mapping.get(f"r{n}", f"r{n}") for n in row["depends_on"]]


def corrections(packet, pick):
    """A repair is an evidence-bound union of complementary facts on the identical core."""
    a,b = packet.get("a"),packet.get("b")
    require(a and b and "operative" in a and "operative" in b and not pick["uncertainty"]
            and not pick["withhold"] and not pick["withhold_details"], "תיקון דורש שתי חלופות מלאות בליבה")
    for v in (a,b):
        require(not any(v.get(k) for k in ("error","uncertainty","gaps","withhold")), "אין לתקן חלופה מסופקת")
    core = ("subject","scope","authority","operative","components","disposition","date_role",
            "day","action_date","depends_on")
    require(all(review.canonical(a[k])==review.canonical(b[k]) for k in core)
            and a["proof"][0]["page"]==b["proof"][0]["page"], "סתירה בליבת הפעולה")
    def by_field(row):
        fields = defaultdict(list)
        for d in row["details"]:
            fields[d["field"]].append(d)
        return fields
    x,y = by_field(a),by_field(b)
    require(x.keys()-y.keys() and y.keys()-x.keys() and
            all(review.canonical(x[k])==review.canonical(y[k]) for k in x.keys() & y.keys()),
            "אין השלמה הדדית או שיש סתירה בפרטים")
    combined = deepcopy(a)
    combined["details"].extend(d for d in b["details"] if d["field"] not in x)
    combined["proof"].extend(p for p in b["proof"] if p not in a["proof"])
    require(all(review.corroborated(p,pick["proof"]) for p in evidence.proofs(combined)),
            "חסר אימות עצמאי לכל ראיות התיקון")
    return combined


def overlaps(p, q):
    return p["page"]==q["page"] and any(evidence.original_span(x["quote"],y["quote"])
                                        for x,y in ((p,q),(q,p)))


def passage(row):
    return dict(row["proof"][0],quote=row["operative"])


def parts(rows, packet, pick, source, resolve):
    """Validate the partition before any part. Then a bad witness holds only its own decision."""
    slots = packet["alignment"]["slots"]
    choices = {**(packet["a"] or {}), **(packet["b"] or {})}
    groups = pick["parts"]
    require(Counter(k for g in groups for k in g["members"]) == Counter(slots)
            and all(g["members"] for g in groups), "כל מזהה דרוש פעם אחת בלבד")
    # A partition cannot duplicate a location, or detach an explicitly joint component.
    membership = {k:i for i,g in enumerate(groups) for k in g["members"]}
    inseparable = set()
    for k,l in combinations(slots,2):
        a,b = choices[k],choices[l]
        if membership[k]==membership[l] or not a["proof"] or not b["proof"]:
            continue
        pa,pb = passage(a),passage(b)
        same = pa["page"]==pb["page"] and evidence.passage(pa["quote"])==evidence.passage(pb["quote"])
        linked = any(overlaps(c,pb) for c in a["components"]) or any(overlaps(c,pa) for c in b["components"])
        both_selected = groups[membership[k]]["select"]==k and groups[membership[l]]["select"]==l
        if same or linked or (both_selected and overlaps(pa,pb)):
            inseparable.update((membership[k],membership[l]))
    for i,part in enumerate(groups):
        members, chosen, relation = part["members"],part["select"],part["relation"]
        root = chosen if chosen in members else members[0]
        for k in members:
            rows[k].update(dispute_id=root,adjudication=part)
        try:
            require(i not in inseparable, "אין לפצל אותו סעיף או רכיב בהכרעה משותפת")
            validation.hebrew(part["reason"],part["uncertainty"])
            require(part["proof"], "חסרה ראיה לקשר בין החלופות")
            for p in part["proof"]:
                validation.cite(p,source,set(source.text))
            if relation=="unresolved":
                require(chosen is None, "אין לבחור פעולה לא מוכרעת")
                for k in members:
                    rows[k].update(final=None,result="unable_to_judge",reason=part["reason"],
                                   failure_codes=["unable_to_judge"])
                continue
            require(chosen in members and not part["uncertainty"], "בחירת פעולה חסרה או מסופקת")
            item = choices[chosen]
            peers = [choices[k] for k in members if k!=chosen]
            require(all(r["proof"] for r in [item,*peers]), "חסר מיקום להשוואה")
            left = set(members) & (packet["a"] or {}).keys()
            right = set(members)-left
            if relation=="joint":
                require(item["components"] and peers and
                        all(overlaps(passage(item),passage(r)) or any(
                            overlaps(c,passage(r)) for c in item["components"]) for r in peers),
                        "חסרה הכרעה משותפת הקושרת את כל הרכיבים")
                require(all(review.corroborated(p,part["proof"]) for p in item["components"]),
                        "חסר אישור לכל רכיבי ההכרעה")
            elif relation=="omission":
                require(not peers, "השמטה מחייבת חלופה יחידה")
            else:
                require((relation in ("one","repair") and len(left)==len(right)==1) or
                        (relation=="duplicate" and max(len(left),len(right))>1),
                        "קישור או כפילות אינם תואמים למלאי")
                require(all(overlaps(passage(item),passage(r)) and
                            review.canonical(item["components"])==review.canonical(r["components"])
                            for r in peers), "אין עיגון חופף או שיש מחלוקת על רכיבי קבוצה")
                if relation=="duplicate":
                    require(all(review.canonical(r["subject"])==review.canonical(item["subject"])
                                and r["authority"]==item["authority"] and r["scope"]==item["scope"]
                                for r in peers), "אין זהות מספקת להוכחת כפילות")
            choice = dict(part,choose="repair" if relation=="repair" else "a")
            final = resolve(dict(a=item,b=peers[0] if peers else None),choice,source,peers=peers)
            if final["date_role"]=="meeting" and final["day"] is None and final["disposition"]!="hold":
                require(left and right and all(r["date_role"]=="meeting" for r in peers),
                        "אין הסכמה עצמאית לתאריך הפעולה")
                rows[root]["date_support"] = sorted(members)
            for k in members:
                if k==root:
                    result = "reconstructed" if relation=="repair" else "confirmed" if k in left else "corrected"
                    rows[k].update(final=final, result=result,
                                   reason=part["reason"],failure_codes=[])
                else:
                    rows[k].update(final=None, result="superseded", representative=root,
                                   reason=part["reason"],failure_codes=[])
        except ValueError as exc:
            for k in members:
                rows[k].update(final=None,result="validation_incomplete", reason=str(exc),
                               failure_codes=getattr(exc,"codes",["invalid_resolution"]))


def separate(packet, pick):
    """A complete alternative covering one wider excerpt still needs distinct full decisions."""
    side = pick["choose"]
    if side not in ("a","b") or not packet.get(side):
        return False
    selected = list(packet[side].values())
    other = list((packet.get("b" if side=="a" else "a") or {}).values())
    if len(selected)<2 or len(other)!=1 or not other[0]["proof"] or other[0]["details"]:
        return False
    if any(r["components"] or not r["proof"] or r["depends_on"] or r["withhold"] or r.get("gaps")
           or r["uncertainty"] or r.get("error") or (r["date_role"]=="meeting" and not r["day"])
           for r in [*selected,*other]):
        return False
    return (evidence.normal(" ".join(v["operative"] for v in selected))==evidence.normal(other[0]["operative"])
            and all(v["operative"].endswith((".","!","?")) and
                    v["proof"][0]["page"]==other[0]["proof"][0]["page"] and
                    review.corroborated(v["proof"][0],pick["proof"]) for v in selected)
            and not any(overlaps(passage(a),passage(b)) for a,b in combinations(selected,2)))


def adjudicate(rows, pending, votes, source, resolve):
    """One inventory and one attempt for the entire adjudicator role, including partitions."""
    remaining, plain = dict(pending), []
    counts = Counter(p["id"] for p in votes)
    for pick in votes:
        key = pick["id"]
        packet = pending.get(key)
        if not packet or counts[key]!=1:
            plain.append(pick)
            continue
        slots = packet.get("alignment",{}).get("slots",[key])
        if pick["choose"]=="partition":
            del remaining[key]
            try:
                require(len(slots)>1, "חלוקה מותרת רק במחלוקת מרובת חלופות")
                parts(rows,packet,pick,source,resolve)
            except ValueError as exc:
                for k in slots:
                    rows[k].update(final=None,adjudication=pick,result="validation_incomplete",
                                   reason=str(exc),failure_codes=["invalid_partition"])
        elif len(slots)>1 and pick["choose"]!="unable_to_judge" and not separate(packet,pick):
            del remaining[key]
            for k in slots:
                rows[k].update(final=None,adjudication=pick,result="validation_incomplete",
                               reason="נדרשת חלוקה מפורשת של המחלוקת",failure_codes=["partition_required"])
        else:
            plain.append(pick)
    return review.adjudicate(rows, remaining, plain, lambda key,p,v: resolve(p,v,source))


def dependencies(rows):
    """Follow only declared prerequisites, rebased to the selected action in each dispute."""
    ready = set()
    active = {}
    for key,row in rows.items():
        if key=="doc" or not row["final"]:
            continue
        action = row["final"] = deepcopy(row["final"])
        links = [rows[k].get("representative",k) for k in action.get("depends_on",[])]
        action["depends_on"] = list(dict.fromkeys(links))
        if action["disposition"]!="hold" and not set(action.get("withhold",[])) & {
                "conditions","dependencies","disposition"}:
            active[key] = set(links)
    while added := {k for k,v in active.items() if k not in ready and v<=ready}:
        ready.update(added)
    for key,row in rows.items():
        action = row["final"]
        if key!="doc" and action and set(action["depends_on"])-ready:
            row.update(final=None,result="validation_incomplete",reason="תלות מהותית לא מאומתת או מעגלית",
                       failure_codes=["unresolved_dependency"])
