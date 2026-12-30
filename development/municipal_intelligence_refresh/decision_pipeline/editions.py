"""Decision-source links. Never rewrite Collection records or transfer permissions."""
from datetime import date
import json
from pathlib import Path
import re
import unicodedata

REVIEWS = Path(__file__).resolve().parents[3] / "runs/municipal_decisions/versions/reviews.json"


def candidate(city, meta):
    dates = meta.get("verified_source_dates")
    title = meta.get("publisher_title")
    if not isinstance(dates, dict) or not isinstance(title, str):
        return None
    day = dates.get("meeting")
    try:
        if date.fromisoformat(day).isoformat() != day:
            return None
    except (TypeError, ValueError):
        return None
    title = "".join(unicodedata.normalize("NFC", title).split())
    return (city, day, title) if title else None


def links():
    """Only independent agreement on the exact files can block an extraction."""
    try:
        records = json.loads(REVIEWS.read_text())
    except FileNotFoundError:
        return {}
    index = {}
    for r in records:
        if r["final"] != "equivalent":
            continue
        left, right = r["originals"]
        ids = [left["item"], right["item"]]
        primary = r["preferred"]
        judgments = [r["initial"], r["independent"]]
        if r["result"] == "corrected":
            judgments.append(r["adjudication"])
        if (r["result"] not in ("confirmed", "corrected") or ids[0] == ids[1]
                or primary not in ids or left["sha256"] == right["sha256"]
                or not all(re.fullmatch("[a-f0-9]{64}", x["sha256"]) for x in (left, right))
                or not all(v["items"] == ids and v["label"] == "equivalent"
                           and v["preferred"] in ids and v["reason"].strip() for v in judgments)
                or judgments[-1]["preferred"] != primary
                or len(judgments) == 2 and judgments[0]["preferred"] != primary):
            raise ValueError("Invalid independent edition review")
        for own, peer in ((left, right), (right, left)):
            key = (r["municipality"], own["sha256"])
            alternate = own["item"] != primary
            link = index.setdefault(key, dict(alternate=alternate, equivalents=[], meeting=r["meeting"]))
            if (link["alternate"] != alternate or link["meeting"] != r["meeting"]
                    or alternate and link["equivalents"]):
                raise ValueError("Conflicting edition reviews")
            link["equivalents"].append(peer["sha256"])
    return index


def require_primary(city, digest):
    link = links().get((city, digest))
    if link and link["alternate"]:
        raise ValueError("Equivalent original. Use the reviewed edition " + link["equivalents"][0])


def candidates(db, groups):
    """Attach leads for inspection only. Never change eligibility from metadata."""
    for members in groups.values():
        if len(members) > 1:
            peers = json.dumps(sorted(members))
            db.executemany("""update incoming set details=json_set(details,'$.editionCandidates',json(?))
                              where doc=?""", ((peers, doc) for docs in members.values() for doc in docs))
