"""
agents/agent4_root_cause_analyser.py
════════════════════════════════════════════════════════════════
AGENT 4 — Deep Root Cause Analyser (LLM)
════════════════════════════════════════════════════════════════
Reads    : ctx.analysis        (from Agent 3)
           ctx.parsed_metadata (from Agent 2, for extra context)
Produces : ctx.root_cause_report  — structured RCA dict

RCA fields produced:
  rca_title, executive_summary, why_it_happened,
  contributing_factors, blast_radius (affected_services,
  affected_users, data_integrity, sla_breach, sla_details),
  incident_timeline, risk_level, recurrence_risk,
  recurrence_reason, business_impact (revenue, ux, compliance,
  reputation), evidence, immediate_actions_required,
  monitoring_gaps, rca_confidence

Sends to : Agent 5  via  ctx.root_cause_report  (Python dict, in-memory)
════════════════════════════════════════════════════════════════
"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Dict

from utils.logger import get_logger
from utils.llm_client import ask_llm
from utils.pipeline_context import PipelineContext

logger = get_logger("Agent4.RootCauseAnalyser")

SYSTEM_PROMPT = """
You are a senior Site Reliability Engineer performing a formal Root Cause Analysis (RCA).
Respond ONLY with a valid JSON object — no markdown, no preamble:
{
  "rca_title":             string,
  "executive_summary":     string,
  "why_it_happened":       string,
  "contributing_factors":  [string],
  "blast_radius": {
    "affected_services":   [string],
    "affected_users":      string,
    "data_integrity":      string,
    "sla_breach":          boolean,
    "sla_details":         string
  },
  "incident_timeline": [ { "time": string, "event": string } ],
  "risk_level":            string,
  "recurrence_risk":       string,
  "recurrence_reason":     string,
  "business_impact": {
    "revenue_impact":      string,
    "ux_impact":           string,
    "compliance_risk":     string,
    "reputation_risk":     string
  },
  "evidence": [ { "type": string, "detail": string } ],
  "immediate_actions_required": [string],
  "monitoring_gaps":       [string],
  "rca_confidence":        string
}
""".strip()


class Agent4RootCauseAnalyser:
    NAME = "Agent4.RootCauseAnalyser"

    def run(self, ctx: PipelineContext) -> PipelineContext:
        logger.info("▶ Agent 4 started — deep root cause analysis")
        ctx.current_agent = 4

        if not ctx.analysis:
            ctx.add_error(4, "ctx.analysis is empty — Agent 3 may have failed.")
            return ctx
        if not ctx.analysis.get("exception_type"):
            ctx.add_error(4, "No exception_type in ctx.analysis — nothing to RCA.")
            return ctx

        try:
            rca                   = self._build_rca(ctx.analysis, ctx.parsed_metadata)
            ctx.root_cause_report = rca
            logger.info(
                "✔ Agent 4 done | risk_level=%s | recurrence=%s | sla_breach=%s | confidence=%s",
                rca.get("risk_level"),
                rca.get("recurrence_risk"),
                rca.get("blast_radius", {}).get("sla_breach"),
                rca.get("rca_confidence"),
            )
        except Exception as exc:
            ctx.add_error(4, str(exc))
            logger.exception("Agent 4 failed: %s", exc)
        return ctx

    def _build_rca(self, analysis: Dict, metadata: Dict) -> Dict[str, Any]:
        patterns_text = (
            "\n".join(f"  - {p}" for p in analysis.get("related_patterns", []))
            or "  none identified"
        )
        prompt = f"""
EXCEPTION TYPE:       {analysis.get('exception_type','')}
EXCEPTION MESSAGE:    {analysis.get('exception_message','')}
AFFECTED COMPONENT:   {analysis.get('affected_component','')}
SOURCE FILE:          {analysis.get('source_file','')}
SOURCE LINE:          {analysis.get('source_line','')}
SERVICE:              {analysis.get('service','')}
ENVIRONMENT:          {analysis.get('environment','')}
SEVERITY:             {analysis.get('severity','')}
ANALYSIS CONFIDENCE:  {analysis.get('confidence','')}

STACK TRACE:
{metadata.get('stack_trace','<not available>')}

AGENT 3 ROOT CAUSE HYPOTHESIS:
{analysis.get('root_cause','')}

AGENT 3 IMPACT ASSESSMENT:
{analysis.get('impact_assessment','')}

AGENT 3 SUGGESTED FIX:
{analysis.get('suggested_fix','')}

RELATED PATTERNS:
{patterns_text}

ADDITIONAL CONTEXT:
{analysis.get('additional_context','')}

HOST: {metadata.get('host','')}  |  TRACE ID: {metadata.get('trace_id','')}
EMAIL SUBJECT: {metadata.get('email_subject','')}
EMAIL RECEIVED AT: {metadata.get('email_received_at','')}

Perform a deep RCA and return ONLY the JSON object.
""".strip()

        rca = ask_llm(SYSTEM_PROMPT, prompt, expect_json=True)

        # Safe defaults for all keys
        rca.setdefault("rca_title",
            f"{analysis.get('exception_type','Error')} in {analysis.get('affected_component','unknown')}")
        for key in ("executive_summary", "why_it_happened", "recurrence_reason", "rca_confidence"):
            rca.setdefault(key, "")
        for key in ("contributing_factors", "incident_timeline",
                    "immediate_actions_required", "monitoring_gaps"):
            rca.setdefault(key, [])
        rca.setdefault("blast_radius",    {})
        rca.setdefault("business_impact", {})
        rca.setdefault("evidence",        [])
        rca.setdefault("risk_level",      "MEDIUM")
        rca.setdefault("recurrence_risk", "MEDIUM")

        # Bookkeeping
        rca["_generated_at"]   = datetime.utcnow().isoformat()
        rca["_exception_type"] = analysis.get("exception_type", "")
        rca["_source_file"]    = analysis.get("source_file", "")
        rca["_source_line"]    = analysis.get("source_line", "")
        rca["_service"]        = analysis.get("service", "")
        rca["_environment"]    = analysis.get("environment", "")
        rca["_severity"]       = analysis.get("severity", "")
        return rca
