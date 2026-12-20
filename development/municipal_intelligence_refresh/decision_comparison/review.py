"""Reference and blinded grading only. No candidate admission code."""
from collections import defaultdict

from development.municipal_intelligence_refresh.decision_hebrew.contract import INT, OPT, PROOF, STR, array, enum, obj
from development.municipal_intelligence_refresh.decision_hebrew.evidence import encode, normal, passage, proofs, require
from . import alignment, clauses

CLAUSE_CHECK = obj(operative=STR, proof=INT,
                   before=enum("none","introduction","separate_action","list","material","uncertain"),
                   after=enum("none","separate_action","list","material","uncertain"), reason=STR)
CHOICE = dict(id=STR, choose=enum("a", "b", "confirm", "unable_to_judge"), proof=array(PROOF),
              reason=STR, uncertainty=OPT)
PICK = dict(anyOf=[obj(**CHOICE),obj(**CHOICE,clause_checks=array(CLAUSE_CHECK))])
VERIFY = """
במחלוקת על גבולות סעיף (clause_review), או כשהציטוט שלך מוסיף הקשר לאותו משפט,
נדרש clause_checks. בחן במקור בנפרד כל סעיף שנבחר כולל ההקדמה, הסעיפים הסמוכים,
כותרת הרשימה והמשך בעמודים הבאים. לכל סעיף כזה ציין operative כלשונו, proof הוא
אינדקס החל מאפס בציטוטי ההכרעה שלך לציטוט רצוף אחד המכיל את הסעיף וההקשר במלואם.
בייחוס המקור הסעיף הוא הציטוט הראשון של הפעולה. נמק בעברית מדוע הסעיף שלם.
סווג כל צד בנפרד: none ללא חיתוך, introduction לרקע בלבד לפני הפעולה, list לכותרת
או לרכיב נפרד ברשימה, separate_action רק להכרעה נפרדת מפורשת. פסיק, מעבר שורה
או סימן רשימה אינם הוכחה. אם הושמטו שלילה, מגבלה, תנאי, תלות, סכום, בעלים, תאריך,
צד או הצבעה מהותיים, או אם נותר ספק, סווג material או uncertain והחזר unable_to_judge.
אין לאשר סעיף רק משום שנמצא בתוך ציטוט. אין להשתמש באימות הגבול להכשרת עובדה אחרת.

alignment מזהה קטעים להשוואה בלבד, אינו ראיה או אישור. a ו־b במיפוי מציינים
מזהים מקוריים בכל קריאה. slots הם מזהים לאחר קישור. null הוא היעדר קריאה, לא חלופה.
כשיש כמה slots המחלוקת היא על גבולות הפעולה, כפילות או שיוך רכיבים. בדוק אם הייתה
הכרעה משותפת או פעולות נפרדות. השווה גם את השיוכים והראיות בעמודי ההמשך.
החזר הכרעה אחת למזהה המחלוקת בלבד. בחר צד שלם רק אם כל יחידותיו מבוססות
ונפרדות ללא כפילות, וצטט ראיות לכל אחת. אין לפצל, למזג או להשלים מקריאה אחרת.
אם אין הוכחה לגבולות, חסר רכיב או נותר ספק, החזר unable_to_judge ונמק.
ביחידה עם shared שתי הקריאות מסכימות. בדוק את הקביעה המשותפת ישירות בתמונת המקור
בלי לבחור בין קוראים. החזר confirm רק אם הקביעה וכל הראיות החזותיות שלה אומתו.
אחרת החזר unable_to_judge ונמק מה חסר. ביחידה עם חלופות שונות בחר רק a או b
לפי המקור או unable_to_judge. לכל מזהה צרף ציטוטים מלאים ומיקום מדויק.
הבדלי רווחים, סימני כיוון, צורת מרכאות ונקודת סיום חסרת משמעות אינם מחלוקת בתוכן.
"""


def canonical(value):
    if isinstance(value, str):
        return normal(value)
    if isinstance(value, list):
        return sorted((canonical(v) for v in value), key=encode)
    if isinstance(value, dict):
        if value.keys() == {"page", "quote", "source"}:
            return dict(page=value["page"], source=value["source"], quote=passage(value["quote"]))
        return {k: canonical(value[k]) for k in sorted(value)}
    return value


def alternatives_for(packet):
    return [packet["shared"]] if "shared" in packet else [packet["a"], packet["b"]]


def chosen(packet, vote):
    require((vote == "confirm") == ("shared" in packet), "סוג הכרעה אינו תואם ליחידה")
    return packet["shared" if vote == "confirm" else vote]


def corroborated(quote, witnesses):
    """One complete independent transcription in the same physical context.

    Never join fragments or accept the reverse containment. Extra context must
    be outside the quoted clause, not a prefix negating it or a trailing proviso.
    """
    needle = passage(quote["quote"])
    if not needle:
        return False
    for witness in witnesses:
        if witness["page"] != quote["page"]:
            continue
        text = passage(witness["quote"])
        if text.count(needle) != 1:
            continue
        before, _, after = text.partition(needle)
        if before and not (before.endswith((" ", ":")) and before.rstrip().endswith((".", "!", "?", ";", ":"))):
            continue
        if after and not (needle.endswith((".", "!", "?", ";")) and after.startswith(" ")
                          or after.startswith(". ") and passage(needle + ".") == needle):
            continue
        return True
    return False


class EvidenceError(ValueError):
    def __init__(self, code, message):
        self.codes = code if isinstance(code,list) else [code]
        self.code = self.codes[0]
        super().__init__(message)


def verify_clause(selected, others, pick, source):
    """Only the primary action citation can use an explicit context check."""
    primary = selected["proof"][0]
    operative = selected.get("operative",primary["quote"])
    competing = [p for row in others if isinstance(row,dict) and isinstance(row.get("proof"),list)
                 for p in row["proof"]
                 if isinstance(p,dict) and type(p.get("page")) is int and isinstance(p.get("quote"),str)]
    competing.extend(selected["proof"][1:])
    try:
        witness = clauses.confirm(operative, primary, competing, pick, source)
    except ValueError as exc:
        raise EvidenceError("scope_unconfirmed", str(exc)) from exc
    if not witness:
        return False
    # A scope vote cannot discard a qualification located in the same passage
    # by either reader. A separate continuation needs its own physical proof.
    for row in [selected, *others]:
        for value, proof in qualifications(row):
            literal = normal(value)
            if (proof["page"] == primary["page"] and literal in normal(proof["quote"])
                    and literal in normal(witness["quote"]) and literal not in normal(operative)):
                raise EvidenceError("material_cut", "סייג מהותי נשאר מחוץ לסעיף")
            if row is selected and proof != primary and not corroborated(proof, pick["proof"]):
                raise EvidenceError("continuation_unconfirmed", "חסר אישור לראיית המשך")
    return True


def qualifications(row):
    for detail in row.get("details", []):
        if detail["field"] in ("conditions","dependencies"):
            yield detail["value"], detail["proof"]


def adjudicate(rows, pending, resolutions, decide):
    """One pick per dispute. Validate every selected member before releasing any of them."""
    picks = defaultdict(list)
    invalid = []
    for pick in resolutions:
        if isinstance(pick, dict) and isinstance(pick.get("id"), str) and pick["id"] in pending:
            picks[pick["id"]].append(pick)
        else:
            invalid.append("מזהה שאינו ברשימת המחלוקות")
    for key, packet in pending.items():
        group = packet.get("alignment", {})
        slots = group.get("slots", [key])
        if len(picks[key]) != 1:
            invalid.append("הכרעה חסרה או כפולה")
            for k in slots:
                reason = ("חסר אימות בלתי תלוי לגבולות הסעיף" if packet.get("dispute")=="clause_review"
                          else "הכרעה חסרה או כפולה")
                rows[k].update(reason=reason, failure_codes=["missing_or_duplicate_resolution"])
            continue
        pick = picks[key][0]
        for k in slots:
            rows[k]["adjudication"] = pick
        try:
            if len(slots) == 1:
                selected = {key:decide(key, packet, pick)}
            else:
                vote = pick.get("choose")
                if vote in group["duplicates"]:
                    raise EvidenceError("duplicate_action", "החלופה כוללת פעולה כפולה")
                if vote != "unable_to_judge" and (vote not in ("a","b") or not packet[vote]):
                    raise EvidenceError("missing_alternative", "חלופה חסרה")
                selected = {}
                for k in slots:
                    alternatives = {side:(packet[side] or {}).get(k) for side in ("a","b")}
                    if vote == "unable_to_judge" or alternatives[vote]:
                        selected[k] = decide(key, alternatives, pick)
        except ValueError as exc:
            for k in slots:
                rows[k].update(reason=str(exc), failure_codes=getattr(exc,"codes",["invalid_resolution"]))
                if hasattr(exc,"findings"):
                    rows[k]["findings"] = exc.findings
            continue
        for k in slots:
            final = selected.get(k)
            result = ("superseded" if k not in selected else "unable_to_judge" if final is None else
                      "corrected" if pick["choose"] == "b" else "confirmed")
            if pick["choose"] == "repair":
                result = "reconstructed"
            rows[k].update(final=final, reason=pick["reason"], result=result,
                           failure_codes=["unable_to_judge"] if result=="unable_to_judge" else [])
    return invalid


def resolution_feedback(answer, pending, decide):
    rows = {slot:dict(final=None,result="validation_incomplete") for k,v in pending.items()
            for slot in v.get("alignment",{}).get("slots",[k])}
    issues = adjudicate(rows,pending,answer["resolutions"],decide)
    blocked = {k:v.get("reason") for k,v in rows.items()
               if v["final"] is None and v["result"]!="superseded"}
    if issues:
        blocked["resolutions"] = "נדרשת הכרעה אחת בדיוק לכל מזהה מחלוקת"
    return dict(blocked=blocked)
