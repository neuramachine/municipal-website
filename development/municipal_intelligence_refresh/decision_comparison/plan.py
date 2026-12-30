"""No provider import or network access. Only reviewed source characteristics enter the proposal."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3

from . import (PILOT, COLLECTION, MODEL, EFFORT, Source, digest, fingerprint, require,
               evidence, pipeline, responses)

CASES = [
    ("doc-6f99dd46a1be18aef24a", "Short council proceeding with attendance, one agenda line and a signed closing."),
    ("doc-6d5fbc454472f643790e", "Numbered agenda with multiple decisions, reports and discussion spanning pages."),
    ("doc-df80bcda0cad122cbc5c", "Committee record with financial components, distinct signatories and dated sections."),
    ("doc-8472f323c5813f77ce9e", "Grouped vote wording, financial tables after the closing and conflicting printed identifiers."),
    ("doc-65474eb4ff62fc156a15", "Procurement committee form with blank table rows, alternative wording and timing conditions."),
    ("doc-1326ef9fa98acce37379", "Supporting tender notice with several dates and a signature block."),
]
BUDGET = 12
PER_REQUEST = 1
CREDIT_STOPS = {"direct": 180, "evaluation": 600}
CHECKS = {
    "runs/municipal_decisions/desk.sqlite3": "docs",
    "runs/decision-cycle/desk.sqlite3": "docs",
    "municipal_data/collection/state/collection.sqlite3": "items",
    "development/municipal_intelligence_refresh/protocol_research/revision-29/research.sqlite3": "snapshot",
    "runs/decision-hebrew/ledger.sqlite3": "documents",
}


def version():
    files = [f for f in sorted(Path(__file__).parent.glob("*.py")) if not f.name.startswith("test_")]
    files += [COLLECTION / f for f in ("codex_plan.py", "ledger.py")]
    return fingerprint([pipeline.version(), [(p.name, digest(p.read_bytes())) for p in files]])


def check_fresh(info):
    for file, table in CHECKS.items():
        column = "json_extract(provenance,'$.sha256')" if table == "documents" else "sha"
        with closing(sqlite3.connect((evidence.ROOT / file).as_uri()+"?mode=ro", uri=True)) as db:
            hit = db.execute(f"SELECT 1 FROM {table} WHERE {column}=? LIMIT 1", (info["sha256"],)).fetchone()
            require(not hit, f"Sample overlap in {file}. Stop without substituting.")


def proposal():
    cases = []
    windows = 0
    for number, (doc, why) in enumerate(CASES, 1):
        with closing(Source(doc)) as src:
            check_fresh(src.info)
            windows += len(evidence.batches(src))
            require((src.info["url"] or "").startswith("https://"), "Missing public provenance")
            images = [digest(src.render(n, [])) for n in range(1, src.pages + 1)]
            cases.append(dict(order=number, source=src.info, images=images, reason=why,
                              availability="local_original_verified_public_url_recorded",
                              arms=["direct", "api"] if number % 2 else ["api", "direct"]))
    require(len({c["source"]["sha256"] for c in cases}) == len(CASES) == 6 and
            len({c["source"]["municipality"] for c in cases}) >= 3, "Invalid panel")
    n = len(cases)
    # Stress allowance, not an assertion about the tokenization of these PDFs.
    calls = 3 * windows
    estimate = calls * responses.reserve(20000, 8000) / responses.USD
    return dict(status="proposed", approved=False, version=version(), model=MODEL, effort=EFFORT,
                processing="Standard", store_api_responses=False, retries=0,
                documents=cases, pages=sum(c["source"]["pages"] for c in cases),
                freshness=dict(no_hash_match=list(CHECKS),
                    scope="Checked local development, test, research and comparison artifacts for IDs and hash prefixes. "
                          "Inventory-only references are allowed. Unknown external runs cannot be ruled out."),
                tariff=dict(as_of="2026-12-17", threshold=responses.SHORT,
                            nanousd_per_token_ordinary_read_30m_12h_output=responses.RATES,
                            credits_per_million_ordinary_cached_output=[50, 2.5, 250],
                            api="https://developers.openai.com/api/docs/pricing.md",
                            plan="https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business"),
                offline_preview=dict(api_requests=calls, inputs_per_request=20000, outputs_per_request=8000,
                    all_input_longest_write=True, api_scenario_usd=estimate,
                    max_api_creates=2*calls, api_ceiling_usd=BUDGET, per_request_usd=PER_REQUEST,
                    signed_in_scenario="100k uncached input plus 12k output per role, all disputes exercised",
                    signed_in_turns=dict(direct=calls, evaluation=n*9),
                    estimated_credits=dict(direct=calls*8, evaluation=n*9*8), credit_stop_after_update=CREDIT_STOPS,
                    limits="Scenarios are allowances, not measured usage or guarantees. Credits can overshoot before an update."),
                order="Independent references first. Alternate arm order by document. Evaluate each blinded stage separately.",
                stop=["Missing source, changed binding, access failure or new overlap", "Missing receipt, unknown charge, reroute or timeout",
                      "Duplicate or interrupted signed-in attempt", "Invalid coverage, unvalidated score or incomplete provider response",
                      "Budget, observed credit or tool limit reached. No replacements or automatic retries."])


def preview():
    if PILOT.exists():
        require(json.loads(PILOT.read_bytes())["version"] == version(),
                "Historical pilot is read-only. Use a fresh comparison workspace.")
    plan = proposal()
    data = (json.dumps(plan, ensure_ascii=False, indent=2)+"\n").encode()
    if PILOT.exists():
        require(PILOT.read_bytes() == data, "Existing proposal differs. No overwrite.")
    else:
        with PILOT.open("xb") as f:
            f.write(data)
    return dict(path=str(PILOT), sha256=digest(data), pages=plan["pages"], **plan["offline_preview"])
