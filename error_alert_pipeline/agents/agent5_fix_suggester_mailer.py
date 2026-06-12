"""
agents/agent5_fix_suggester_mailer.py
════════════════════════════════════════════════════════════════
AGENT 5 — Fix Suggester & Customer Mailer (LLM + SMTP)
════════════════════════════════════════════════════════════════
Reads    : ctx.root_cause_report  (from Agent 4)
           ctx.analysis            (from Agent 3)
Produces : ctx.fix_scenarios      — two fix scenarios dict
           ctx.email_sent_status  — SMTP delivery result dict

Scenario 1 — TEMPORARY FIX (hotfix / mitigation)
  Feature flag toggle, rollback, config change, circuit breaker
  Includes: steps, code snippets, rollback, estimated time, risk

Scenario 2 — PERMANENT FIX (proper code change)
  Correct long-term code fix with before/after diff
  Includes: files to change, tests to write, deployment steps,
  estimated effort, risk, prevents-recurrence explanation

Email: HTML + plain-text multipart via SMTP (STARTTLS)
  Recipient : CUSTOMER_EMAIL env var
  Includes  : executive summary, blast radius, business impact,
              both fix scenarios with code blocks, action plan
════════════════════════════════════════════════════════════════
"""
from __future__ import annotations
import os
import smtplib
import textwrap
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, List

from config.settings import config
from utils.logger import get_logger
from utils.llm_client import ask_llm
from utils.pipeline_context import PipelineContext

logger = get_logger("Agent5.FixSuggesterMailer")

FIX_SYSTEM_PROMPT = """
You are a senior software engineer and incident responder.
Generate TWO fix scenarios from the RCA provided.
Respond ONLY with a valid JSON object — no markdown, no preamble:
{
  "temporary_fix": {
    "title": string, "description": string, "approach": string,
    "steps": [string],
    "code_changes": [ { "file": string, "action": string, "before": string, "after": string } ],
    "estimated_time": string, "risk": string, "risk_explanation": string,
    "rollback_steps": [string], "monitoring_after": [string]
  },
  "permanent_fix": {
    "title": string, "description": string, "approach": string,
    "files_to_change": [string],
    "code_changes": [ { "file": string, "action": string, "before": string, "after": string } ],
    "tests_to_write": [ { "test_file": string, "test_description": string, "test_code": string } ],
    "deployment_steps": [string],
    "estimated_effort": string, "risk": string, "risk_explanation": string,
    "prevents_recurrence": string
  },
  "recommendation": string,
  "combined_action_plan": [string]
}
""".strip()


class Agent5FixSuggesterMailer:
    NAME = "Agent5.FixSuggesterMailer"

    def run(self, ctx: PipelineContext) -> PipelineContext:
        logger.info("▶ Agent 5 started — generating fix scenarios & sending email")
        ctx.current_agent = 5

        if not ctx.root_cause_report:
            ctx.add_error(5, "root_cause_report is empty — Agent 4 may have failed.")
            return ctx

        try:
            scenarios          = self._generate_fixes(ctx.root_cause_report, ctx.analysis)
            ctx.fix_scenarios  = scenarios
            logger.info("✔ Fix scenarios generated | temp_risk=%s | perm_risk=%s",
                        scenarios.get("temporary_fix", {}).get("risk"),
                        scenarios.get("permanent_fix", {}).get("risk"))

            result                = self._send_email(ctx.root_cause_report, scenarios, ctx.analysis)
            ctx.email_sent_status = result
            logger.info("✔ Agent 5 done | email_sent=%s | recipient=%s",
                        result.get("sent"), result.get("recipient"))
        except Exception as exc:
            ctx.add_error(5, str(exc))
            logger.exception("Agent 5 failed: %s", exc)
        return ctx

    # ── Fix generation ─────────────────────────────────────────────────
    def _generate_fixes(self, rca: Dict, analysis: Dict) -> Dict:
        blast = rca.get("blast_radius", {})
        biz   = rca.get("business_impact", {})
        prompt = f"""
RCA TITLE:            {rca.get('rca_title','')}
EXCEPTION TYPE:       {rca.get('_exception_type','')}
SOURCE FILE:          {rca.get('_source_file','')}
SOURCE LINE:          {rca.get('_source_line','')}
SERVICE:              {rca.get('_service','')}
ENVIRONMENT:          {rca.get('_environment','')}
RISK LEVEL:           {rca.get('risk_level','')}
RECURRENCE RISK:      {rca.get('recurrence_risk','')}

WHY IT HAPPENED:
{rca.get('why_it_happened','')}

CONTRIBUTING FACTORS:
{chr(10).join('  - ' + f for f in rca.get('contributing_factors',[])) or '  none'}

BLAST RADIUS:
  Affected services : {blast.get('affected_services',[])}
  Affected users    : {blast.get('affected_users','')}
  SLA breach        : {blast.get('sla_breach',False)}
  SLA details       : {blast.get('sla_details','')}

IMMEDIATE ACTIONS:
{chr(10).join('  - ' + a for a in rca.get('immediate_actions_required',[])) or '  none'}

AGENT 3 SUGGESTED FIX:
{analysis.get('suggested_fix','')}

BUSINESS IMPACT:
  Revenue    : {biz.get('revenue_impact','')}
  UX         : {biz.get('ux_impact','')}
  Compliance : {biz.get('compliance_risk','')}

RECURRENCE REASON:
{rca.get('recurrence_reason','')}

Generate BOTH fix scenarios and return ONLY the JSON.
""".strip()

        result = ask_llm(FIX_SYSTEM_PROMPT, prompt, expect_json=True)
        result.setdefault("temporary_fix",       {})
        result.setdefault("permanent_fix",        {})
        result.setdefault("recommendation",       "")
        result.setdefault("combined_action_plan", [])
        result["_generated_at"] = datetime.utcnow().isoformat()
        return result

    # ── Email ─────────────────────────────────────────────────────────
    def _send_email(self, rca: Dict, fixes: Dict, analysis: Dict) -> Dict:
        recipient = config.CUSTOMER_EMAIL
        if not recipient:
            logger.warning("CUSTOMER_EMAIL not configured — skipping send")
            return {"sent": False, "reason": "CUSTOMER_EMAIL not configured"}

        subject = (
            f"[Incident Report] {rca.get('rca_title','Production Exception')}"
            f" — {rca.get('risk_level','UNKNOWN')} Severity"
        )
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = config.SMTP_FROM
        msg["To"]      = recipient
        msg.attach(MIMEText(self._plain(rca, fixes), "plain", "utf-8"))
        msg.attach(MIMEText(self._html(rca, fixes),  "html",  "utf-8"))

        try:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT) as srv:
                srv.ehlo()
                if config.SMTP_USE_TLS:
                    srv.starttls()
                    srv.ehlo()
                if config.SMTP_USER and config.SMTP_PASSWORD:
                    srv.login(config.SMTP_USER, config.SMTP_PASSWORD)
                srv.sendmail(config.SMTP_FROM, [recipient], msg.as_string())
            return {"sent": True, "recipient": recipient, "subject": subject,
                    "sent_at": datetime.utcnow().isoformat()}
        except Exception as exc:
            logger.error("Email send failed: %s", exc)
            return {"sent": False, "recipient": recipient, "reason": str(exc)}

    # ── HTML email ─────────────────────────────────────────────────────
    @staticmethod
    def _html(rca: Dict, fixes: Dict) -> str:
        rc = {"CRITICAL": "#c0392b", "HIGH": "#e67e22",
              "MEDIUM": "#f39c12", "LOW": "#27ae60"}.get(rca.get("risk_level",""), "#7f8c8d")

        def li(items: List) -> str:
            return "".join(f"<li>{i}</li>" for i in items) if items else "<li><em>None</em></li>"

        def code(s: str) -> str:
            if not s:
                return "<em>N/A</em>"
            e = s.replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
            return (f"<pre style='background:#1e1e1e;color:#d4d4d4;padding:12px;"
                    f"border-radius:6px;overflow-x:auto;font-size:13px;'>{e}</pre>")

        def changes(lst: List[Dict]) -> str:
            if not lst:
                return "<p><em>No code changes specified.</em></p>"
            out = []
            for c in lst:
                before_html = (f"<p><strong>Before:</strong></p>{code(c.get('before',''))}"
                               if c.get("before") else "")
                out.append(
                    f"<div style='margin-bottom:16px;'>"
                    f"<strong>File:</strong> <code>{c.get('file','')}</code>"
                    f" <span style='background:#2c3e50;color:#ecf0f1;padding:2px 8px;"
                    f"border-radius:3px;font-size:12px;'>{c.get('action','')}</span>"
                    f"{before_html}"
                    f"<p><strong>After:</strong></p>{code(c.get('after',''))}"
                    f"</div>"
                )
            return "".join(out)

        tmp   = fixes.get("temporary_fix", {})
        perm  = fixes.get("permanent_fix", {})
        blast = rca.get("blast_radius", {})
        biz   = rca.get("business_impact", {})

        return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Incident Report</title></head>
<body style="margin:0;padding:0;background:#f4f6f9;font-family:Arial,sans-serif;color:#2c3e50;">
<table width="100%" cellpadding="0" cellspacing="0" style="padding:32px 0;">
<tr><td align="center">
<table width="680" cellpadding="0" cellspacing="0"
  style="background:#fff;border-radius:8px;box-shadow:0 2px 12px rgba(0,0,0,.08);">

  <!-- Header -->
  <tr><td style="background:{rc};padding:28px 36px;">
    <p style="margin:0;color:#fff;font-size:12px;letter-spacing:1px;text-transform:uppercase;">
      Production Incident Report</p>
    <h1 style="margin:8px 0 0;color:#fff;font-size:22px;">{rca.get('rca_title','Incident')}</h1>
    <p style="margin:8px 0 0;color:rgba(255,255,255,.8);font-size:13px;">
      {rca.get('_generated_at','')[:19]} UTC &nbsp;|&nbsp;
      Service: <strong>{rca.get('_service','—')}</strong> &nbsp;|&nbsp;
      Env: <strong>{rca.get('_environment','—')}</strong></p>
  </td></tr>

  <!-- Badges -->
  <tr><td style="padding:20px 36px;background:#fafbfc;border-bottom:1px solid #e8ecf0;">
    <span style="display:inline-block;background:{rc};color:#fff;padding:4px 14px;
      border-radius:20px;font-size:13px;font-weight:bold;margin-right:8px;">
      Risk: {rca.get('risk_level','—')}</span>
    <span style="display:inline-block;background:#8e44ad;color:#fff;padding:4px 14px;
      border-radius:20px;font-size:13px;font-weight:bold;margin-right:8px;">
      Recurrence: {rca.get('recurrence_risk','—')}</span>
    <span style="display:inline-block;background:#2980b9;color:#fff;padding:4px 14px;
      border-radius:20px;font-size:13px;font-weight:bold;">
      SLA Breach: {'YES' if blast.get('sla_breach') else 'NO'}</span>
  </td></tr>

  <tr><td style="padding:28px 36px;">

    <h2 style="margin:0 0 10px;font-size:16px;border-left:4px solid {rc};padding-left:12px;">
      Executive Summary</h2>
    <p style="margin:0 0 24px;line-height:1.7;color:#555;">{rca.get('executive_summary','')}</p>

    <h2 style="margin:0 0 10px;font-size:16px;border-left:4px solid {rc};padding-left:12px;">
      Root Cause</h2>
    <p style="margin:0 0 24px;line-height:1.7;color:#555;">{rca.get('why_it_happened','')}</p>

    <h2 style="margin:0 0 10px;font-size:16px;border-left:4px solid {rc};padding-left:12px;">
      Contributing Factors</h2>
    <ul style="margin:0 0 24px;padding-left:20px;color:#555;line-height:1.8;">
      {li(rca.get('contributing_factors',[]))}</ul>

    <h2 style="margin:0 0 10px;font-size:16px;border-left:4px solid {rc};padding-left:12px;">
      Blast Radius</h2>
    <table width="100%" cellpadding="8" cellspacing="0"
      style="border-collapse:collapse;margin-bottom:24px;font-size:14px;">
      <tr style="background:#f0f4f8;">
        <td style="border:1px solid #dde3ea;"><strong>Affected Users</strong></td>
        <td style="border:1px solid #dde3ea;">{blast.get('affected_users','—')}</td></tr>
      <tr><td style="border:1px solid #dde3ea;"><strong>Affected Services</strong></td>
        <td style="border:1px solid #dde3ea;">{', '.join(blast.get('affected_services',[])) or '—'}</td></tr>
      <tr style="background:#f0f4f8;">
        <td style="border:1px solid #dde3ea;"><strong>Data Integrity</strong></td>
        <td style="border:1px solid #dde3ea;">{blast.get('data_integrity','—')}</td></tr>
      <tr><td style="border:1px solid #dde3ea;"><strong>SLA Details</strong></td>
        <td style="border:1px solid #dde3ea;">{blast.get('sla_details','—')}</td></tr>
    </table>

    <h2 style="margin:0 0 10px;font-size:16px;border-left:4px solid {rc};padding-left:12px;">
      Business Impact</h2>
    <table width="100%" cellpadding="8" cellspacing="0"
      style="border-collapse:collapse;margin-bottom:24px;font-size:14px;">
      <tr style="background:#f0f4f8;">
        <td style="border:1px solid #dde3ea;"><strong>Revenue</strong></td>
        <td style="border:1px solid #dde3ea;">{biz.get('revenue_impact','—')}</td></tr>
      <tr><td style="border:1px solid #dde3ea;"><strong>UX</strong></td>
        <td style="border:1px solid #dde3ea;">{biz.get('ux_impact','—')}</td></tr>
      <tr style="background:#f0f4f8;">
        <td style="border:1px solid #dde3ea;"><strong>Compliance</strong></td>
        <td style="border:1px solid #dde3ea;">{biz.get('compliance_risk','—')}</td></tr>
      <tr><td style="border:1px solid #dde3ea;"><strong>Reputation</strong></td>
        <td style="border:1px solid #dde3ea;">{biz.get('reputation_risk','—')}</td></tr>
    </table>

    <div style="background:#fff8e1;border:1px solid #f39c12;border-radius:6px;
      padding:16px 20px;margin-bottom:24px;">
      <h3 style="margin:0 0 8px;color:#e67e22;font-size:15px;">⚡ Immediate Actions Required</h3>
      <ul style="margin:0;padding-left:20px;color:#555;line-height:1.8;">
        {li(rca.get('immediate_actions_required',[]))}</ul>
    </div>

    <!-- SCENARIO 1 -->
    <div style="background:#e8f5e9;border:1px solid #2ecc71;border-radius:8px;
      padding:24px;margin-bottom:28px;">
      <h2 style="margin:0 0 6px;color:#27ae60;font-size:18px;">
        🔧 Scenario 1 — Temporary Fix (Hotfix)</h2>
      <p style="margin:0 0 16px;color:#555;"><strong>{tmp.get('title','')}</strong></p>
      <p style="margin:0 0 12px;color:#555;line-height:1.7;">{tmp.get('description','')}</p>
      <table width="100%" cellpadding="6" cellspacing="0"
        style="border-collapse:collapse;margin-bottom:16px;font-size:13px;">
        <tr><td style="border:1px solid #c8e6c9;background:#f1f8e9;width:160px;">
          <strong>Approach</strong></td>
          <td style="border:1px solid #c8e6c9;">{tmp.get('approach','')}</td></tr>
        <tr><td style="border:1px solid #c8e6c9;background:#f1f8e9;"><strong>Est. Time</strong></td>
          <td style="border:1px solid #c8e6c9;">{tmp.get('estimated_time','')}</td></tr>
        <tr><td style="border:1px solid #c8e6c9;background:#f1f8e9;"><strong>Risk</strong></td>
          <td style="border:1px solid #c8e6c9;">{tmp.get('risk','')} — {tmp.get('risk_explanation','')}</td></tr>
      </table>
      <h4 style="margin:0 0 8px;color:#27ae60;">Implementation Steps</h4>
      <ol style="margin:0 0 16px;padding-left:20px;color:#555;line-height:1.8;">
        {"".join(f"<li>{s}</li>" for s in tmp.get('steps',[])) or "<li><em>None</em></li>"}</ol>
      <h4 style="margin:0 0 8px;color:#27ae60;">Code Changes</h4>
      {changes(tmp.get('code_changes',[]))}
      <h4 style="margin:0 0 8px;color:#27ae60;">Rollback Steps</h4>
      <ol style="margin:0 0 16px;padding-left:20px;color:#555;line-height:1.8;">
        {"".join(f"<li>{s}</li>" for s in tmp.get('rollback_steps',[])) or "<li><em>None</em></li>"}</ol>
      <h4 style="margin:0 0 8px;color:#27ae60;">Monitor After Applying</h4>
      <ul style="margin:0;padding-left:20px;color:#555;line-height:1.8;">
        {li(tmp.get('monitoring_after',[]))}</ul>
    </div>

    <!-- SCENARIO 2 -->
    <div style="background:#e3f2fd;border:1px solid #2980b9;border-radius:8px;
      padding:24px;margin-bottom:28px;">
      <h2 style="margin:0 0 6px;color:#2980b9;font-size:18px;">
        🏗️ Scenario 2 — Permanent Fix (Code Change)</h2>
      <p style="margin:0 0 16px;color:#555;"><strong>{perm.get('title','')}</strong></p>
      <p style="margin:0 0 12px;color:#555;line-height:1.7;">{perm.get('description','')}</p>
      <table width="100%" cellpadding="6" cellspacing="0"
        style="border-collapse:collapse;margin-bottom:16px;font-size:13px;">
        <tr><td style="border:1px solid #bbdefb;background:#e3f2fd;width:160px;">
          <strong>Approach</strong></td>
          <td style="border:1px solid #bbdefb;">{perm.get('approach','')}</td></tr>
        <tr><td style="border:1px solid #bbdefb;background:#e3f2fd;"><strong>Effort</strong></td>
          <td style="border:1px solid #bbdefb;">{perm.get('estimated_effort','')}</td></tr>
        <tr><td style="border:1px solid #bbdefb;background:#e3f2fd;"><strong>Risk</strong></td>
          <td style="border:1px solid #bbdefb;">{perm.get('risk','')} — {perm.get('risk_explanation','')}</td></tr>
      </table>
      <h4 style="margin:0 0 8px;color:#2980b9;">Files to Change</h4>
      <ul style="margin:0 0 16px;padding-left:20px;color:#555;line-height:1.8;">
        {"".join(f"<li><code>{f}</code></li>" for f in perm.get('files_to_change',[])) or "<li><em>None</em></li>"}</ul>
      <h4 style="margin:0 0 8px;color:#2980b9;">Code Changes</h4>
      {changes(perm.get('code_changes',[]))}
      <h4 style="margin:0 0 8px;color:#2980b9;">Tests to Write</h4>
      {"".join(f"<div style='margin-bottom:12px;'><strong><code>{t.get('test_file','')}</code></strong>"
               f"<p style='margin:4px 0;color:#555;'>{t.get('test_description','')}</p>"
               f"{code(t.get('test_code',''))}</div>"
               for t in perm.get('tests_to_write',[])) or "<p><em>None specified.</em></p>"}
      <h4 style="margin:0 0 8px;color:#2980b9;">Deployment Steps</h4>
      <ol style="margin:0 0 16px;padding-left:20px;color:#555;line-height:1.8;">
        {"".join(f"<li>{s}</li>" for s in perm.get('deployment_steps',[])) or "<li><em>None</em></li>"}</ol>
      <p style="margin:0;color:#555;"><strong>Prevents Recurrence:</strong>
        {perm.get('prevents_recurrence','')}</p>
    </div>

    <div style="background:#fafafa;border:1px solid #dde3ea;border-radius:6px;
      padding:16px 20px;margin-bottom:24px;">
      <h3 style="margin:0 0 8px;font-size:15px;">💡 Recommendation</h3>
      <p style="margin:0;color:#555;line-height:1.7;">{fixes.get('recommendation','')}</p>
    </div>

    <h2 style="margin:0 0 10px;font-size:16px;border-left:4px solid {rc};padding-left:12px;">
      Combined Action Plan</h2>
    <ol style="margin:0 0 24px;padding-left:20px;color:#555;line-height:1.8;">
      {"".join(f"<li>{s}</li>" for s in fixes.get('combined_action_plan',[])) or "<li><em>None</em></li>"}</ol>

    <h2 style="margin:0 0 10px;font-size:16px;border-left:4px solid {rc};padding-left:12px;">
      Monitoring Gaps</h2>
    <ul style="margin:0 0 24px;padding-left:20px;color:#555;line-height:1.8;">
      {li(rca.get('monitoring_gaps',[]))}</ul>

  </td></tr>
  <!-- Footer -->
  <tr><td style="background:#2c3e50;padding:20px 36px;text-align:center;">
    <p style="margin:0;color:#95a5a6;font-size:12px;">
      Auto-generated by Error Alert Pipeline &nbsp;|&nbsp;
      RCA Confidence: <strong style="color:#ecf0f1;">{rca.get('rca_confidence','—')}</strong>
      &nbsp;|&nbsp; {rca.get('_generated_at','')[:19]} UTC
    </p>
  </td></tr>
</table></td></tr></table></body></html>"""

    # ── Plain-text email ────────────────────────────────────────────────
    @staticmethod
    def _plain(rca: Dict, fixes: Dict) -> str:
        S  = "=" * 64
        s2 = "-" * 64
        tmp   = fixes.get("temporary_fix", {})
        perm  = fixes.get("permanent_fix", {})
        blast = rca.get("blast_radius", {})
        biz   = rca.get("business_impact", {})

        def num(items: List) -> str:
            return "\n".join(f"  {i+1}. {v}" for i, v in enumerate(items)) or "  None"

        def bul(items: List) -> str:
            return "\n".join(f"  • {v}" for v in items) or "  None"

        def chg(lst: List[Dict]) -> str:
            return "\n\n".join(
                f"  File: {c.get('file','')}\n  Action: {c.get('action','')}\n"
                f"  After:\n{textwrap.indent(c.get('after',''), '    ')}"
                for c in lst
            ) or "  None"

        return f"""\
{S}
PRODUCTION INCIDENT REPORT
{S}
Title      : {rca.get('rca_title','')}
Service    : {rca.get('_service','')}
Environment: {rca.get('_environment','')}
Risk Level : {rca.get('risk_level','')}
Generated  : {rca.get('_generated_at','')[:19]} UTC
{S}

{s2}
EXECUTIVE SUMMARY
{s2}
{rca.get('executive_summary','')}

{s2}
ROOT CAUSE
{s2}
{rca.get('why_it_happened','')}

{s2}
CONTRIBUTING FACTORS
{s2}
{bul(rca.get('contributing_factors',[]))}

{s2}
BLAST RADIUS
{s2}
  Affected Users    : {blast.get('affected_users','—')}
  Affected Services : {', '.join(blast.get('affected_services',[])) or '—'}
  Data Integrity    : {blast.get('data_integrity','—')}
  SLA Breach        : {'YES' if blast.get('sla_breach') else 'NO'}
  SLA Details       : {blast.get('sla_details','—')}

{s2}
BUSINESS IMPACT
{s2}
  Revenue    : {biz.get('revenue_impact','—')}
  UX         : {biz.get('ux_impact','—')}
  Compliance : {biz.get('compliance_risk','—')}
  Reputation : {biz.get('reputation_risk','—')}

{s2}
IMMEDIATE ACTIONS REQUIRED
{s2}
{num(rca.get('immediate_actions_required',[]))}

{S}
SCENARIO 1 — TEMPORARY FIX (HOTFIX)
{S}
Title     : {tmp.get('title','')}
Approach  : {tmp.get('approach','')}
Est. Time : {tmp.get('estimated_time','')}
Risk      : {tmp.get('risk','')} — {tmp.get('risk_explanation','')}

{tmp.get('description','')}

Steps:
{num(tmp.get('steps',[]))}

Code Changes:
{chg(tmp.get('code_changes',[]))}

Rollback Steps:
{num(tmp.get('rollback_steps',[]))}

Monitor After:
{bul(tmp.get('monitoring_after',[]))}

{S}
SCENARIO 2 — PERMANENT FIX (CODE CHANGE)
{S}
Title   : {perm.get('title','')}
Approach: {perm.get('approach','')}
Effort  : {perm.get('estimated_effort','')}
Risk    : {perm.get('risk','')} — {perm.get('risk_explanation','')}

{perm.get('description','')}

Files to Change:
{bul(perm.get('files_to_change',[]))}

Code Changes:
{chg(perm.get('code_changes',[]))}

Deployment Steps:
{num(perm.get('deployment_steps',[]))}

Prevents Recurrence: {perm.get('prevents_recurrence','')}

{S}
RECOMMENDATION
{S}
{fixes.get('recommendation','')}

{s2}
COMBINED ACTION PLAN
{s2}
{num(fixes.get('combined_action_plan',[]))}

{s2}
MONITORING GAPS
{s2}
{bul(rca.get('monitoring_gaps',[]))}

RCA Confidence: {rca.get('rca_confidence','—')}
{S}
Auto-generated by Error Alert Pipeline.
"""
