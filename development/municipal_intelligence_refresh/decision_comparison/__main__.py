"""Offline preview by default. Paid commands require an explicit digest and separate consents."""
import argparse
from . import encode, plan, runner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation",required=True)
    sub.add_parser("preview",help="Verify the six originals and write or check the local proposal")
    for name in ("start","resume"):
        job = sub.add_parser(name, help="Live comparison including paid API requests and signed-in evaluation")
        job.add_argument("--approve-plan",required=True)
        job.add_argument("--send-evidence","--send-and-store",action="store_true",required=True)
        job.add_argument("--signed-in-and-evaluation",action="store_true",required=True)
        job.add_argument("--api-usd",type=int,choices=[plan.BUDGET],required=True)
    recover = sub.add_parser("reconcile",help="Retrieve a known API response. No new inference.")
    recover.add_argument("--approve-plan",required=True)
    recover.add_argument("rid")
    recover.add_argument("remote")
    args = parser.parse_args()
    if args.operation=="preview":
        print(encode(plan.preview()))
    elif args.operation=="reconcile":
        print(encode(runner.reconcile(args.approve_plan,args.rid,args.remote)))
    else:
        print(runner.run(args.approve_plan,args.operation=="start"))


if __name__=="__main__":
    main()
