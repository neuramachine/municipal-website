"""Offline inspect and status. Only explicit run or reconcile can contact OpenAI."""
import argparse
from contextlib import closing
import re
from decimal import Decimal

from .evidence import Source, encode
from .pipeline import run
from .responses import API, Ledger, USD, reconcile, spending, workspace


def dollars(value):
    if not re.fullmatch(r"\d{1,6}(\.\d{1,2})?", value) or Decimal(value) <= 0:
        raise argparse.ArgumentTypeError("Use positive USD with at most two decimal places")
    return int(Decimal(value) * USD)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inspect", help="Offline catalogue and original check").add_argument("document")
    sub.add_parser("status", help="Offline workspace totals and unknown reservations")
    job = sub.add_parser("run", help="Start or resume. Sends evidence. Stores receipts locally.")
    job.add_argument("documents", nargs="+")
    job.add_argument("--send-evidence", "--send-and-store", action="store_true", required=True)
    job.add_argument("--request-usd", type=dollars, required=True)
    job.add_argument("--budget-usd", type=dollars, required=True)
    recover = sub.add_parser("reconcile", help="Retrieve a known provider response, never resubmit")
    recover.add_argument("rid")
    recover.add_argument("response_id")
    args = parser.parse_args()
    if args.command == "inspect":
        with closing(Source(args.document)) as src:
            print(encode(dict(source=src.info, overview=src.overview())))
        return 0
    incomplete = False
    with workspace() as db:
        if args.command == "reconcile":
            reconcile(db, API(), args.rid, args.response_id)
        if args.command == "run":
            ledger = Ledger(db, API(), args.request_usd, args.budget_usd)
            for row in run(args.documents, ledger):
                print(encode(row), flush=True)
                incomplete |= row["status"] not in ("complete", "context")
        print(encode(spending(db)))
    return int(incomplete)


if __name__ == "__main__":
    raise SystemExit(main())
