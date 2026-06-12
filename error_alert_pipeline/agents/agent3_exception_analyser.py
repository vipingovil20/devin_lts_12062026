"""
agents/agent3_exception_analyser.py
════════════════════════════════════════════════════════════════
AGENT 3 — Exception Source Analyser (LLM)
════════════════════════════════════════════════════════════════
Reads    : ctx.parsed_metadata  (from Agent 2)
Produces : ctx.analysis  — LLM exception analysis dict

Source file strategy (4 fallbacks):
  1. Use source_file path directly if it exists on disk
  2. Search CODE_BASE_PATH recursively for the filename
  3. Use the log file itself as context
  4. Synthesise context from stack trace alone

LLM output keys:
  root_cause, affected_component, impact_assessment,
  suggested_fix, related_patterns, confidence, additional_context

Sends to : Agent 4  via  ctx.analysis  (Python dict, in-memory)
════════════════════════════════════════════════════════════════
"""
from __future__ import annotations
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from config.settings import config
from utils.logger import get_logger
from utils.llm_client import ask_llm
from utils.pipeline_context import PipelineContext

logger = get_logger("Agent3.ExceptionAnalyser")

CONTEXT_LINES = 20
_READABLE_EXTS = {
    ".py", ".java", ".js", ".ts", ".go", ".rb", ".cs", ".cpp", ".c",
    ".kt", ".rs", ".php", ".scala", ".log", ".txt", ".out",
}
_EXC_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_.]*(?:Exception|Error|Fault|Panic|Failure))"
)

SYSTEM_PROMPT = """
You are a senior software engineer performing post-mortem root-cause analysis.
Given: exception_type, exception_message, stack_trace, source_context, and metadata.
Respond ONLY with a valid JSON object — no markdown, no preamble:
{
  "root_cause":          string,
  "affected_component":  string,
  "impact_assessment":   string,
  "suggested_fix":       string,
  "related_patterns":    [string],
  "confidence":          string,
  "additional_context":  string
}
""".strip()


class Agent3ExceptionAnalyser:
    NAME = "Agent3.ExceptionAnalyser"

    def run(self, ctx: PipelineContext) -> PipelineContext:
        logger.info("▶ Agent 3 started — analysing exception in source file")
        ctx.current_agent = 3

        if not ctx.parsed_metadata:
            ctx.add_error(3, "parsed_metadata is empty — Agent 2 may have failed.")
            return ctx
        if not ctx.parsed_metadata.get("exception_type"):
            ctx.add_error(3, "No exception_type in metadata — nothing to analyse.")
            return ctx

        try:
            meta           = ctx.parsed_metadata
            src_ctx, path  = self._get_source_context(meta)
            analysis       = self._analyse(meta, src_ctx, path)
            analysis.update({
                "exception_type":    meta.get("exception_type", ""),
                "exception_message": meta.get("exception_message", ""),
                "source_file":       path or meta.get("source_file", ""),
                "source_line":       meta.get("source_line", ""),
                "service":           meta.get("service", ""),
                "environment":       meta.get("environment", ""),
                "severity":          meta.get("severity") or meta.get("level", ""),
                "analysed_at":       datetime.utcnow().isoformat(),
            })
            ctx.analysis = analysis
            logger.info("✔ Agent 3 done | confidence=%s | component=%s",
                        analysis.get("confidence"), analysis.get("affected_component"))
        except Exception as exc:
            ctx.add_error(3, str(exc))
            logger.exception("Agent 3 failed: %s", exc)
        return ctx

    # ── Source context resolution ──────────────────────────────────────
    def _get_source_context(self, meta: Dict) -> Tuple[str, Optional[str]]:
        src  = meta.get("source_file", "").strip()
        line = meta.get("source_line", "")
        lno: Optional[int] = None
        try:
            lno = int(line) if line else None
        except ValueError:
            pass

        if src and os.path.isfile(src):
            return self._read_ctx(src, lno), src

        if src:
            found = self._find_file(os.path.basename(src))
            if found:
                return self._read_ctx(found, lno), found

        logf = meta.get("log_file", "").strip()
        if logf and os.path.isfile(logf):
            return self._log_ctx(logf), logf

        return self._synthetic(meta), None

    def _read_ctx(self, fpath: str, lno: Optional[int]) -> str:
        if os.path.splitext(fpath)[1].lower() not in _READABLE_EXTS:
            return f"[Binary/unreadable: {fpath}]"
        try:
            with open(fpath, errors="replace") as f:
                all_lines = f.readlines()
        except OSError as e:
            return f"[Cannot read file: {e}]"
        if lno:
            start, end = max(0, lno - CONTEXT_LINES - 1), min(len(all_lines), lno + CONTEXT_LINES)
            snippet, base = all_lines[start:end], start + 1
        else:
            snippet, base = all_lines[:60], 1
        out = []
        for idx, l in enumerate(snippet, base):
            marker = ">>>" if (lno and idx == lno) else "   "
            out.append(f"{marker} {idx:5d} | {l.rstrip()}")
        return "\n".join(out)

    def _log_ctx(self, fpath: str) -> str:
        try:
            with open(fpath, errors="replace") as f:
                all_lines = f.readlines()
        except OSError as e:
            return f"[Cannot read log: {e}]"
        target: Optional[int] = None
        for idx, line in enumerate(all_lines):
            if _EXC_RE.search(line):
                target = idx
        if target is None:
            snippet, base = all_lines[-40:], max(1, len(all_lines) - 39)
        else:
            start = max(0, target - CONTEXT_LINES)
            end   = min(len(all_lines), target + CONTEXT_LINES + 1)
            snippet, base = all_lines[start:end], start + 1
        return "\n".join(f"   {i:5d} | {l.rstrip()}" for i, l in enumerate(snippet, base))

    def _find_file(self, basename: str) -> Optional[str]:
        base = config.CODE_BASE_PATH
        if not base or not os.path.isdir(base):
            return None
        for root, _, files in os.walk(base):
            if basename in files:
                return os.path.join(root, basename)
        return None

    @staticmethod
    def _synthetic(meta: Dict) -> str:
        parts = ["[Source file not found — synthesised from metadata]\n"]
        if meta.get("stack_trace"):
            parts.append("STACK TRACE:\n" + meta["stack_trace"])
        if meta.get("exception_message"):
            parts.append("\nEXCEPTION MESSAGE:\n" + meta["exception_message"])
        return "\n".join(parts)

    # ── LLM call ──────────────────────────────────────────────────────
    def _analyse(self, meta: Dict, src_ctx: str, path: Optional[str]) -> Dict:
        prompt = f"""
EXCEPTION TYPE:    {meta.get('exception_type','')}
EXCEPTION MESSAGE: {meta.get('exception_message','')}
SERVICE:           {meta.get('service','unknown')}
ENVIRONMENT:       {meta.get('environment','unknown')}
HOST:              {meta.get('host','unknown')}
SEVERITY:          {meta.get('severity') or meta.get('level','unknown')}
SOURCE FILE:       {path or meta.get('source_file','unknown')}
SOURCE LINE:       {meta.get('source_line','unknown')}

STACK TRACE:
{meta.get('stack_trace','<not available>')}

SOURCE / LOG CONTEXT:
{src_ctx[:3000]}

Analyse the exception and return ONLY the JSON object.
""".strip()
        result = ask_llm(SYSTEM_PROMPT, prompt, expect_json=True)
        for key in ("root_cause", "affected_component", "impact_assessment",
                    "suggested_fix", "additional_context"):
            result.setdefault(key, "")
        result.setdefault("related_patterns", [])
        result.setdefault("confidence", "MEDIUM")
        return result
