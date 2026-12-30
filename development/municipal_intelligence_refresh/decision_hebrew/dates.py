"""Verify a proposed day against the printed expression. Never infer a day from metadata."""
from datetime import date
from functools import lru_cache
import json
import re
import subprocess

from .evidence import normal, require

MONTHS = "ינואר פברואר מרץ אפריל מאי יוני יולי אוגוסט ספטמבר אוקטובר נובמבר דצמבר".split()
GREGORIAN = re.compile(
    r"(?<![\d./-])(?:(?P<iso>\d{4}-\d\d-\d\d)|(?P<day>\d{1,2})"
    r"(?:\s*([./-])\s*(?P<month>\d{1,2})\s*\3\s*|\s+ב?(?P<name>" +
    "|".join(MONTHS) + r")\s*)(?P<year>\d{4}|\d\d))(?!\d|[./-]\d)")
HEBREW = re.compile(
    r"""(?<![א-ת\d])([א-ת"'׳״]{1,5}|\d{1,2})\s+ב?(תשרי|(?:מר)?חשו[ו]?ן|כסלו|טבת|שבט|"""
    r"""אדר(?:\s+[אב]'?)?|ניסן|אייר|סיו[ו]?ן|תמוז|אב|אלול)(?![א-ת])"""
    r"""(?:\s+([ה]?'?[תש][א-ת"']{2,6}|5\d{3})(?![א-ת\d]))?""")


@lru_cache(maxsize=128)
def hebrew_parts(iso):
    # ICU supplies leap months and year boundaries. Pass only a validated ISO day.
    # No document, provider, external package or network access is involved.
    try:
        output = subprocess.check_output(["node", "-e", """
const f = new Intl.DateTimeFormat('he-IL-u-ca-hebrew', {
  timeZone:'UTC', year:'numeric', month:'long', day:'numeric'
})
if (f.resolvedOptions().calendar !== 'hebrew') process.exit(1)
console.log(JSON.stringify(Object.fromEntries(f.formatToParts(new Date(process.argv[1]))
  .map(p => [p.type,p.value]))))
""", iso], timeout=3, stderr=subprocess.DEVNULL)
        return json.loads(output)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def numeral(n):
    # Canonical spellings only. Do not accept permutations with the same sum.
    letters = ""
    for step, chars in ((100, "קרשת"), (10, "יכלמנסעפצ"), (1, "אבגדהוזחט")):
        while n >= step:
            if n in (15, 16):
                return letters + ("טו" if n == 15 else "טז")
            pos = min(n // step, len(chars))
            letters += chars[pos - 1]
            n -= step * pos
    return letters


def printed_day(printed, iso):
    """True if bound, False if uninterpretable. An established disagreement is an error."""
    raw = normal(printed)
    numbers = list(GREGORIAN.finditer(raw))
    calendar = list(HEBREW.finditer(raw))
    if iso is None:
        return False
    value = date.fromisoformat(iso)
    require(value.isoformat() == iso, "נדרש תאריך מלא")
    for token in numbers:
        if token["iso"]:
            ok = token["iso"] == iso
        else:
            month = MONTHS.index(token["name"]) + 1 if token["name"] else int(token["month"])
            ok = (value.day == int(token["day"]) and value.month == month
                  and str(value.year).endswith(token["year"]))
        require(ok, "התאריך המנורמל אינו תואם לביטוי המודפס")
    for token in calendar:
        parts = hebrew_parts(iso)
        if not parts:
            return False
        day, month, year = (re.sub("""['"]""", "", v or "") for v in token.groups())
        mon = normal(parts["month"]).replace("'", "")
        year_number = int(parts["year"])
        short = numeral(year_number % 1000)
        require(day in (parts["day"], numeral(int(parts["day"]))) and
                month.replace("מרחש", "חש").replace("וו", "ו") == mon.replace("וו", "ו") and
                (not year or year in (str(year_number), short, numeral(year_number // 1000) + short)),
                "סתירה בין התאריך העברי לתאריך המנורמל")
    return bool(numbers or any(t[3] for t in calendar))
