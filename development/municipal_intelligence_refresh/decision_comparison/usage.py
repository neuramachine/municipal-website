"""One receipt per API request. Codex counters are cumulative within a fresh thread."""
import json
from . import fingerprint, require, responses

USD = responses.USD


def codex_usage(events):
    prev = [0] * 5
    standard = credits = updates = 0
    writes_known = True
    for e in events:
        t = e["total"]
        writes_known &= "cacheWriteInputTokens" in t
        values = [t["inputTokens"], t["cachedInputTokens"], t["outputTokens"],
                  t["reasoningOutputTokens"], t.get("cacheWriteInputTokens", 0)]
        require(all(type(x) is int for x in values) and t["totalTokens"] == values[0]+values[2],
                "Bad Codex cumulative usage")
        delta = [x-y for x, y in zip(values, prev)]
        if not any(delta):
            continue
        i, c, o, r, w = delta
        require(min(delta) >= 0 and c+w <= i and r <= o and i > 0, "Nonmonotonic Codex usage")
        last = e["last"]
        require([last[k] for k in ("inputTokens","cachedInputTokens","outputTokens","reasoningOutputTokens")]
                == delta[:4] and last.get("cacheWriteInputTokens", 0) == w, "Missing Codex usage increment")
        ordinary, read, _, _, output = responses.RATES[i > responses.SHORT]
        # Common repricing treats all non-read input as ordinary for BOTH arms.
        standard += (i-c)*ordinary + c*read + o*output
        credits += (i-c)*50 + c*2.5 + o*250
        updates += 1
        prev = values
    require(updates, "Missing Codex usage")
    i, c, o, r, w = prev
    return dict(input=i, cached=c, output=o, reasoning=r, writes=w if writes_known else None,
                usage_increments=updates, standard_nanousd=standard, estimated_credits=credits/1e6,
                subscription_usd=None)


def evidence_counts(tools):
    images = sum(t["images"] for t in tools)
    tools = [t for t in tools if t.get("tool") != "delivery"]
    keys = [fingerprint(dict(sorted(t["arguments"].items()))) for t in tools]
    results = [t["result"] for t in tools if t.get("result")]
    return dict(tool_calls=len(keys), draft_checks=sum(t.get("tool") in ("check_draft", "revise_draft") for t in tools),
                revisions=sum(t.get("revised", t.get("tool") == "check_draft" and t.get("revision", 1) > 1)
                              for t in tools),
                repeated_requests=len(keys)-len(set(keys)),
                repeated_results=len(results)-len(set(results)), images=images)


def api_rows(db):
    rows = []
    for q in db.execute("""SELECT r.*,e.raw FROM requests r LEFT JOIN events e ON r.accepted=e.seq
                           WHERE r.held IS NOT NULL ORDER BY r.rowid"""):
        row = dict(document=q["doc"], role=q["role"], request=q["rid"], remote=q["remote"],
                   reserved_nanousd=q["held"] if q["cost"] is None else 0)
        if q["cost"] is None:
            row.update(state="unknown")
        else:
            raw = json.loads(q["raw"])
            usage = raw["usage"]
            info = responses.receipt(usage)
            require(info["cost"] == q["cost"] and q["remote"] == raw["id"] and
                    raw["metadata"] == {"decision_request": q["rid"]}, "Receipt binding changed")
            i,c,o = info["input"],info["cached"],info["output"]
            a,b,_,_,z = responses.RATES[i > responses.SHORT]
            row.update(state=raw["status"], input=i, cached=c, output=o,
                       reasoning=(usage.get("output_tokens_details") or {}).get("reasoning_tokens"),
                       writes=info["write30"]+info["write12"], write30=info["write30"], write12=info["write12"],
                       receipt_nanousd=info["cost"], standard_nanousd=(i-c)*a+c*b+o*z)
        rows.append(row)
    return rows


def totals(rows, key):
    return sum(row[key] for row in rows) if rows and all(row.get(key) is not None for row in rows) else None


def summarize(rows, documents, pages, usable):
    def price(key, units):
        amount = totals(rows, key)
        if amount is None:
            return None
        amount /= units
        return dict(total=amount, per_document=amount/documents if documents else None,
                    per_page=amount/pages if pages else None,
                    per_correct_usable=amount/usable if usable else None,
                    projections={str(n): amount*n/documents for n in (100,1000,10000,100000)} if documents else {})
    stages = {}
    for role in sorted(set(r["role"] for r in rows)):
        group = [r for r in rows if r["role"] == role]
        stages[role] = dict(attempts=len(group), **{k:totals(group,k) for k in
            ("input","cached","writes","output","reasoning","standard_nanousd","receipt_nanousd","estimated_credits")})
    failed = [r for r in rows if r["state"] != "completed"]
    verification = [r for r in rows if r["role"].split(".")[-1] in ("independent","adjudication")]
    return dict(attempts=len(rows), failed_or_unknown=len(failed), stages=stages,
                verification_and_adjudication={k:totals(verification,k) for k in
                    ("standard_nanousd","receipt_nanousd","estimated_credits")},
                failed_ids=[r["request"] for r in failed],
                failed_known_receipt_nanousd=sum(r.get("receipt_nanousd",0) for r in failed),
                failed_known_standard_nanousd=sum(r.get("standard_nanousd",0) for r in failed),
                partial_failed_credits=sum((r.get("partial_usage") or {}).get("estimated_credits",0) for r in failed),
                reserved_nanousd=sum(r.get("reserved_nanousd",0) for r in rows),
                known_receipts_nanousd=sum(r.get("receipt_nanousd",0) for r in rows),
                standard_usd=price("standard_nanousd",USD), api_receipt_usd=price("receipt_nanousd",USD),
                estimated_plan_credits=price("estimated_credits",1), subscription_usd=None,
                **{k:totals(rows,k) for k in ("input","cached","output","reasoning","writes","write30","write12")})
