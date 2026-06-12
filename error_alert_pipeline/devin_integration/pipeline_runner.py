"""
devin_integration/pipeline_runner.py
Orchestrates all 5 agents and 3 Devin AI sessions.

Pipeline flow
─────────────
  Agent 1  →  ctx.email_kv
  Devin S1 →  confirm log path & exception      (fire-and-forget)
  Agent 2  →  ctx.parsed_metadata
  Devin S2 →  inspect source file               (fire-and-forget)
  Agent 3  →  ctx.analysis
  Devin S3 →  implement fix + open PR           (WAITS for completion)
  Agent 4  →  ctx.root_cause_report
  Agent 5  →  ctx.fix_scenarios + email sent
"""
from __future__ import annotations
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from utils.logger import get_logger
from utils.pipeline_context import PipelineContext

from agents.agent1_email_reader          import Agent1EmailReader
from agents.agent2_log_reader            import Agent2LogReader
from agents.agent3_exception_analyser    import Agent3ExceptionAnalyser
from agents.agent4_root_cause_analyser   import Agent4RootCauseAnalyser
from agents.agent5_fix_suggester_mailer  import Agent5FixSuggesterMailer

from devin_integration.devin_client   import DevinClient, DevinAPIError
from devin_integration.prompt_builder import DevinPromptBuilder

logger = get_logger("PipelineRunner")


class PipelineRunner:
    """
    Usage:
        runner = PipelineRunner()
        report = runner.run()
    """

    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self._pb  = DevinPromptBuilder()
        self._a1  = Agent1EmailReader()
        self._a2  = Agent2LogReader()
        self._a3  = Agent3ExceptionAnalyser()
        self._a4  = Agent4RootCauseAnalyser()
        self._a5  = Agent5FixSuggesterMailer()
        # Only instantiate Devin client if not dry-running
        from config.settings import config
        self._devin: Optional[DevinClient] = (
            DevinClient() if (config.DEVIN_API_KEY and not dry_run) else None
        )

    def run(self) -> Dict[str, Any]:
        pid       = str(uuid.uuid4())
        started   = datetime.utcnow().isoformat()
        logger.info("═══ Pipeline START | id=%s ═══", pid)

        ctx    = PipelineContext(pipeline_id=pid)
        report: Dict[str, Any] = {
            "pipeline_id": pid, "started_at": started,
            "sessions": {}, "errors": [],
        }

        # ── Agent 1 ────────────────────────────────────────────────── #
        logger.info("── Agent 1: Email Reader ──")
        ctx = self._a1.run(ctx)
        if ctx.errors.get(1):
            report["errors"].append({"stage": 1, "errors": ctx.errors[1]})
            return self._done(report, ctx, "agent1_failed")

        report["sessions"]["stage1"] = self._session(
            1, self._pb.stage1_email_parse(ctx.email_kv),
            ["pipeline", "stage-1-email", pid], wait=False)

        # ── Agent 2 ────────────────────────────────────────────────── #
        logger.info("── Agent 2: Log Reader ──")
        ctx = self._a2.run(ctx)
        if ctx.errors.get(2):
            report["errors"].append({"stage": 2, "errors": ctx.errors[2]})
            return self._done(report, ctx, "agent2_failed")
        if not ctx.parsed_metadata.get("exception_type"):
            report["note"] = "No exception found in logs"
            return self._done(report, ctx, "no_exception_found")

        report["sessions"]["stage2"] = self._session(
            2, self._pb.stage2_log_inspect(ctx.parsed_metadata),
            ["pipeline", "stage-2-log", pid], wait=False)

        # ── Agent 3 ────────────────────────────────────────────────── #
        logger.info("── Agent 3: Exception Analyser ──")
        ctx = self._a3.run(ctx)
        if ctx.errors.get(3):
            report["errors"].append({"stage": 3, "errors": ctx.errors[3]})
            return self._done(report, ctx, "agent3_failed")

        report["sessions"]["stage3"] = self._session(
            3, self._pb.stage3_implement_fix(ctx.analysis),
            ["pipeline", "stage-3-fix", pid,
             ctx.analysis.get("service", ""), ctx.analysis.get("environment", "")],
            wait=True)   # BLOCKS until Devin opens the PR
        report["analysis"] = ctx.analysis

        # ── Agent 4 ────────────────────────────────────────────────── #
        logger.info("── Agent 4: Root Cause Analyser ──")
        ctx = self._a4.run(ctx)
        if ctx.errors.get(4):
            report["errors"].append({"stage": 4, "errors": ctx.errors[4]})
            logger.warning("Agent 4 errors — continuing to Agent 5")
        report["root_cause_report"] = ctx.root_cause_report

        # ── Agent 5 ────────────────────────────────────────────────── #
        logger.info("── Agent 5: Fix Suggester & Mailer ──")
        ctx = self._a5.run(ctx)
        if ctx.errors.get(5):
            report["errors"].append({"stage": 5, "errors": ctx.errors[5]})
        report["fix_scenarios"]     = ctx.fix_scenarios
        report["email_sent_status"] = ctx.email_sent_status

        return self._done(report, ctx, "success")

    def _session(self, stage: int, prompt: str, tags: List, wait: bool) -> Dict:
        if self.dry_run or not self._devin:
            logger.info("[DRY RUN] Stage %d | prompt preview:\n%s…", stage, prompt[:200])
            return {"session_id": f"dry-run-{stage}", "url": "dry-run",
                    "status": "dry_run", "final_status": "dry_run"}
        try:
            s   = self._devin.create_session(prompt=prompt, tags=tags)
            sid = s["session_id"]
            logger.info("Stage %d | Devin session created: %s", stage, s.get("url"))
            if wait:
                f = self._devin.wait_for_session(sid)
                s["final_status"] = f.get("status")
                logger.info("Stage %d | finished | status=%s", stage, s["final_status"])
            else:
                s["final_status"] = "not_waited"
            return s
        except DevinAPIError as exc:
            logger.error("Stage %d | Devin API error: %s", stage, exc)
            return {"error": str(exc), "stage": stage}
        except Exception as exc:
            logger.error("Stage %d | Unexpected error: %s", stage, exc)
            return {"error": str(exc), "stage": stage}

    @staticmethod
    def _done(report: Dict, ctx: PipelineContext, outcome: str) -> Dict:
        report["outcome"]         = outcome
        report["finished_at"]     = datetime.utcnow().isoformat()
        report["pipeline_errors"] = {k: v for k, v in ctx.errors.items()}
        logger.info("═══ Pipeline END | outcome=%s ═══", outcome)
        return report
