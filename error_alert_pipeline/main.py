"""
main.py — Entry point for the 5-agent Error Alert Pipeline.

Usage:
    python main.py               # full run
    python main.py --dry-run     # no Devin API calls, no emails
    python main.py --json        # print full JSON report to stdout
"""
from __future__ import annotations
import argparse
import json
import sys

from devin_integration.pipeline_runner import PipelineRunner
from utils.logger import get_logger

logger = get_logger("Main")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="5-agent Error Alert Pipeline with Devin AI")
    p.add_argument("--dry-run", action="store_true",
                   help="Build prompts but skip Devin API calls and email sends.")
    p.add_argument("--json", action="store_true", dest="print_json",
                   help="Print full pipeline report as JSON.")
    return p.parse_args()


def print_report(report: dict) -> None:
    W  = "═" * 68
    w  = "─" * 68
    print(f"\n{W}")
    print(f"  Pipeline  : {report['pipeline_id']}")
    print(f"  Outcome   : {report['outcome']}")
    print(f"  Started   : {report['started_at']}")
    print(f"  Finished  : {report.get('finished_at', '—')}")

    # Devin sessions
    if report.get("sessions"):
        print(w)
        print("  Devin Sessions:")
        for stage, sess in report["sessions"].items():
            sid    = sess.get("session_id", "—")
            status = sess.get("final_status", sess.get("status", "—"))
            url    = sess.get("url", "")
            print(f"    {stage:<12} id={sid}  status={status}")
            if url and "dry-run" not in url:
                print(f"               {url}")

    # Errors
    if report.get("errors"):
        print(w)
        print("  Errors:")
        for e in report["errors"]:
            print(f"    Stage {e['stage']}: {e['errors']}")

    # Agent 3 analysis
    if report.get("analysis"):
        a = report["analysis"]
        print(w)
        print(f"  Exception  : {a.get('exception_type', '—')}")
        print(f"  Confidence : {a.get('confidence', '—')}")
        print(f"  Root cause : {str(a.get('root_cause', ''))[:100]}…")

    # Agent 4 RCA
    if report.get("root_cause_report"):
        rca = report["root_cause_report"]
        print(w)
        print(f"  RCA Title  : {rca.get('rca_title', '—')}")
        print(f"  Risk Level : {rca.get('risk_level', '—')}")
        print(f"  Recurrence : {rca.get('recurrence_risk', '—')}")
        print(f"  SLA Breach : {'YES' if rca.get('blast_radius', {}).get('sla_breach') else 'NO'}")
        print(f"  Confidence : {rca.get('rca_confidence', '—')}")

    # Agent 5 fix scenarios
    if report.get("fix_scenarios"):
        fx   = report["fix_scenarios"]
        tmp  = fx.get("temporary_fix", {})
        perm = fx.get("permanent_fix", {})
        print(w)
        print(f"  Temp fix   : [{tmp.get('risk', '—')} risk] {tmp.get('title', '—')}")
        print(f"  Perm fix   : [{perm.get('risk', '—')} risk] {perm.get('title', '—')}")

    # Email status
    em = report.get("email_sent_status", {})
    print(w)
    if em.get("sent"):
        print(f"  Email      : ✔ sent to {em.get('recipient', '—')}")
        print(f"  Subject    : {em.get('subject', '—')}")
    else:
        print(f"  Email      : ✘ {em.get('reason', 'not attempted')}")

    print(f"{W}\n")


def main() -> None:
    args   = parse_args()
    runner = PipelineRunner(dry_run=args.dry_run)

    try:
        report = runner.run()
    except Exception as exc:
        logger.exception("Fatal pipeline error: %s", exc)
        sys.exit(1)

    if args.print_json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print_report(report)


if __name__ == "__main__":
    main()
