"""External scheduler entry point; run every minute. No actual email by default."""
from inventory import clock, create_db, generate_report, RuleError
from dispatcher import dispatch
import argparse
import os

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Run one scheduled check and exit.")
    parser.add_argument("--send", action="store_true", help="Allow SMTP only with ENABLE_SMTP=1 and configured recipient.")
    args=parser.parse_args()
    factory=create_db()
    now=clock()
    with factory.begin() as s:
        try:
            report,created=generate_report(s,now.date(),now)
            rid=report.id
            print("Created email digest" if created else "Report already exists",report.subject)
        except RuleError as exc:
            print("No report generated:",exc)
            return
    if args.send and os.environ.get("ENABLE_SMTP")=="1":
        if any(not os.environ.get(k) for k in ("SMTP_HOST","SMTP_FROM","SMTP_TO")):
            print("SMTP configuration missing; report remains in preview outbox.")
            return
        print("Mail state:",dispatch(factory,rid,enabled=True))

if __name__=="__main__": main()
