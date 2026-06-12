"""
agents/agent2_log_reader.py
════════════════════════════════════════════════════════════════
AGENT 2 — Log Path Reader & Exception Extractor
════════════════════════════════════════════════════════════════
Reads    : ctx.email_kv  (from Agent 1)
Produces : ctx.parsed_metadata  — exception details dict

Log scanning strategy:
  1. log_path is a file   → scan that file directly
  2. log_path is a dir    → scan *.log / *.txt / *.out,
                            newest-modified first
  3. log_path not found   → fall back to LOG_STORAGE_LOCAL_PATH
  4. "Latest" exception   → LAST occurrence in the file
     (keeps overwriting so we always have the most recent one)

Sends to : Agent 3  via  ctx.parsed_metadata  (Python dict, in-memory)
════════════════════════════════════════════════════════════════
"""
from __future__ import annotations
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from config.settings import config
from utils.logger import get_logger
from utils.pipeline_context import PipelineContext

logger = get_logger("Agent2.LogReader")

_TS_RE    = re.compile(
    r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)
_EXC_RE   = re.compile(
    r"([A-Za-z_][A-Za-z0-9_.]*(?:Exception|Error|Fault|Panic|Failure))"
)
_TRACE_RE = re.compile(
    r"^\s+(?:at\s+\S+\s+\(([^:)]+\.(?:py|java|js|ts|go|rb|cs|cpp|kt)):(\d+)\)"
    r"|File\s+\"([^\"]+\.py)\",\s+line\s+(\d+))",
    re.IGNORECASE,
)
_LEVEL_RE = re.compile(
    r"\b(CRITICAL|ERROR|WARN(?:ING)?|INFO|DEBUG|FATAL|TRACE)\b", re.IGNORECASE
)
_MAX_TRACE_LINES = 30


class Agent2LogReader:
    NAME = "Agent2.LogReader"

    def run(self, ctx: PipelineContext) -> PipelineContext:
        logger.info("▶ Agent 2 started — reading logs and extracting latest exception")
        ctx.current_agent = 2

        if not ctx.email_kv:
            ctx.add_error(2, "email_kv is empty — Agent 1 may have failed.")
            return ctx

        kv       = ctx.email_kv
        log_path = kv.get("log_path", "").strip()
        hint_exc = kv.get("exception", "").strip()
        logger.info("Log path: %r | Exception hint: %r", log_path, hint_exc)

        try:
            exc_details         = self._extract_latest_exception(log_path, hint_exc)
            metadata            = self._build_metadata(kv, exc_details)
            ctx.parsed_metadata = metadata
            self._persist(ctx.pipeline_id, metadata)
            logger.info(
                "✔ Agent 2 done | exception_type=%s | source_file=%s | line=%s",
                metadata.get("exception_type"),
                metadata.get("source_file"),
                metadata.get("source_line"),
            )
        except Exception as exc:
            ctx.add_error(2, str(exc))
            logger.exception("Agent 2 failed: %s", exc)
        return ctx

    # ── File resolution ────────────────────────────────────────────────
    def _resolve_files(self, log_path: str) -> List[str]:
        if not log_path:
            log_path = config.LOG_STORAGE_LOCAL_PATH
            logger.debug("No log_path — falling back to: %s", log_path)
        if os.path.isfile(log_path):
            return [log_path]
        if os.path.isdir(log_path):
            files = [
                os.path.join(log_path, f)
                for f in os.listdir(log_path)
                if f.endswith((".log", ".txt", ".out"))
            ]
            files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            return files
        logger.warning("log_path %r not found — using config fallback", log_path)
        base = config.LOG_STORAGE_LOCAL_PATH
        if os.path.isdir(base):
            files = [
                os.path.join(base, f)
                for f in os.listdir(base)
                if f.endswith((".log", ".txt", ".out"))
            ]
            files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            return files
        return []

    # ── Exception extraction ───────────────────────────────────────────
    def _extract_latest_exception(self, log_path: str, hint: str) -> Dict[str, Any]:
        files = self._resolve_files(log_path)
        if not files:
            logger.warning("No log files found — returning empty exception details")
            return self._empty()
        for fpath in files:
            details = self._scan_file(fpath, hint)
            if details["exception_type"]:
                logger.info("Exception found in: %s", fpath)
                return details
        logger.warning("No exception found in any log file")
        return self._empty()

    def _scan_file(self, fpath: str, hint: str) -> Dict[str, Any]:
        last = self._empty()
        try:
            with open(fpath, "r", errors="replace") as f:
                lines = f.readlines()
        except OSError as e:
            logger.error("Cannot read %s: %s", fpath, e)
            return last

        i = 0
        while i < len(lines):
            line  = lines[i].rstrip()
            exc_m = _EXC_RE.search(line)
            if exc_m:
                exc_class = exc_m.group(1)
                if hint and hint.lower() not in exc_class.lower():
                    i += 1
                    continue

                exc_message  = line[exc_m.end():].strip().lstrip(":").strip() or "<no message>"
                trace_lines  = [line]
                source_file: Optional[str] = None
                source_line: Optional[str] = None

                j = i + 1
                while j < len(lines) and (j - i) <= _MAX_TRACE_LINES:
                    tl = lines[j].rstrip()
                    tm = _TRACE_RE.match(tl)
                    if tm:
                        if source_file is None:
                            sf = tm.group(1) or tm.group(3)
                            sl = tm.group(2) or tm.group(4)
                            if sf:
                                source_file, source_line = sf, sl
                        trace_lines.append(tl)
                        j += 1
                    elif tl.strip() == "" or _EXC_RE.search(tl):
                        trace_lines.append(tl)
                        break
                    else:
                        trace_lines.append(tl)
                        j += 1

                last = {
                    "exception_type":    exc_class,
                    "exception_message": exc_message,
                    "stack_trace":       "\n".join(trace_lines),
                    "source_file":       source_file or os.path.basename(fpath),
                    "source_line":       source_line or "",
                    "log_file":          fpath,
                    "timestamp":         self._ts(line),
                    "level":             self._level(line),
                }
                i = j
            else:
                i += 1
        return last

    # ── Metadata builder ───────────────────────────────────────────────
    @staticmethod
    def _build_metadata(kv: Dict, exc: Dict) -> Dict:
        return {
            "exception_type":    exc.get("exception_type", ""),
            "exception_message": exc.get("exception_message", ""),
            "stack_trace":       exc.get("stack_trace", ""),
            "source_file":       exc.get("source_file", ""),
            "source_line":       exc.get("source_line", ""),
            "log_file":          exc.get("log_file", kv.get("log_path", "")),
            "exception_ts":      exc.get("timestamp", ""),
            "level":             exc.get("level", ""),
            "service":           kv.get("service", ""),
            "environment":       kv.get("environment", ""),
            "host":              kv.get("host", ""),
            "region":            kv.get("region", ""),
            "trace_id":          kv.get("trace_id", ""),
            "severity":          kv.get("severity", ""),
            "email_subject":     kv.get("_email_subject", ""),
            "email_received_at": kv.get("_email_received_at", ""),
            "_parsed_at":        datetime.utcnow().isoformat(),
        }

    # ── Persistence ────────────────────────────────────────────────────
    def _persist(self, pipeline_id: str, metadata: Dict) -> None:
        path = config.METADATA_STORE_PATH
        os.makedirs(os.path.dirname(path), exist_ok=True)
        store: Dict = {}
        if os.path.exists(path):
            try:
                with open(path) as f:
                    store = json.load(f)
            except Exception:
                store = {}
        store[pipeline_id] = metadata
        with open(path, "w") as f:
            json.dump(store, f, indent=2, default=str)
        logger.debug("Metadata persisted | pipeline_id=%s", pipeline_id)

    # ── Utilities ──────────────────────────────────────────────────────
    @staticmethod
    def _empty() -> Dict[str, Any]:
        return {k: "" for k in (
            "exception_type", "exception_message", "stack_trace",
            "source_file", "source_line", "log_file", "timestamp", "level"
        )}

    @staticmethod
    def _ts(line: str) -> str:
        m = _TS_RE.search(line)
        return m.group(1) if m else datetime.utcnow().isoformat()

    @staticmethod
    def _level(line: str) -> str:
        m = _LEVEL_RE.search(line)
        return m.group(1).upper() if m else "ERROR"
