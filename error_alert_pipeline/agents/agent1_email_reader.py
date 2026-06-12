"""
agents/agent1_email_reader.py
════════════════════════════════════════════════════════════════
AGENT 1 — Email Alert Reader & Body Key-Value Parser
════════════════════════════════════════════════════════════════
Reads    : IMAP mailbox (unread alert emails)
Produces : ctx.raw_email  — full email payload dict
           ctx.email_kv   — structured KV dict parsed from body

Key-value extraction (3 passes):
  1. Line-by-line  "Key: Value" / "Key = Value" matching
  2. Regex fallbacks for 12 common DevOps fields
     (log_path, exception, service, host, trace_id, …)
  3. Unmatched lines → ctx.email_kv["extra_lines"]

Guaranteed keys in email_kv:
  log_path    — file or directory path (empty string if absent)
  exception   — exception class name   (empty string if absent)

Sends to : Agent 2  via  ctx.email_kv  (Python dict, in-memory)
════════════════════════════════════════════════════════════════
"""
from __future__ import annotations
import imaplib
import email
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from config.settings import config
from utils.logger import get_logger
from utils.pipeline_context import PipelineContext

logger = get_logger("Agent1.EmailReader")

# ---------------------------------------------------------------------------
# Regex patterns for mining the email body
# ---------------------------------------------------------------------------
_BODY_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("log_path", re.compile(
        r"(?:log[_ ]?(?:file|path|location|group|dir(?:ectory)?)|file)[:\s=]+([^\s,;\"']+)",
        re.IGNORECASE)),
    ("exception", re.compile(
        r"(?:exception|error[_ ]?(?:type|class|name)?)[:\s=]+"
        r"([A-Za-z_][A-Za-z0-9_.]*(?:Exception|Error|Fault|Panic|Failure))",
        re.IGNORECASE)),
    ("exception", re.compile(
        r"\b([A-Za-z_][A-Za-z0-9_.]*(?:Exception|Error|Fault|Panic|Failure))\b")),
    ("exception_file", re.compile(
        r"(?:at\s+\S+\s+\(([^:)]+\.(?:py|java|js|ts|go|rb|cs|cpp)):(\d+)\))")),
    ("service", re.compile(
        r"(?:service|app(?:lication)?|component)[:\s=]+([^\s,;\"'\n]+)",
        re.IGNORECASE)),
    ("environment", re.compile(
        r"(?:env(?:ironment)?|stage)[:\s=]+"
        r"(production|staging|dev(?:elopment)?|qa|uat|prod)",
        re.IGNORECASE)),
    ("host", re.compile(
        r"(?:host(?:name)?|pod|instance|node)[:\s=]+([^\s,;\"'\n]+)",
        re.IGNORECASE)),
    ("region", re.compile(
        r"(?:region|zone|datacenter|dc)[:\s=]+([^\s,;\"'\n]+)",
        re.IGNORECASE)),
    ("trace_id", re.compile(
        r"(?:trace[_\-]?id|traceId)[:\s=]+([a-f0-9\-]{8,})",
        re.IGNORECASE)),
    ("error_code", re.compile(
        r"(?:(?:error|status|http)[_\- ]?code)[:\s=]+([A-Za-z0-9_\-]+)",
        re.IGNORECASE)),
    ("severity", re.compile(
        r"(?:severity|level|priority)[:\s=]+"
        r"(CRITICAL|HIGH|MEDIUM|LOW|FATAL|ERROR|WARN(?:ING)?)",
        re.IGNORECASE)),
    ("timestamp", re.compile(
        r"(?:timestamp|occurred[_ ]?at|error[_ ]?time)[:\s=]+"
        r"([\d\-T:\.Z+ ]{10,30})",
        re.IGNORECASE)),
]

_KEY_ALIASES: Dict[str, str] = {
    "log_file": "log_path", "log_location": "log_path",
    "log_dir": "log_path", "log_directory": "log_path",
    "log_group": "log_path", "file": "log_path",
    "error_type": "exception", "error_class": "exception",
    "error_name": "exception", "exception_type": "exception",
    "application": "service", "app": "service", "component": "service",
    "env": "environment", "stage": "environment",
    "hostname": "host", "pod": "host", "instance": "host", "node": "host",
}


class Agent1EmailReader:
    NAME = "Agent1.EmailReader"

    def run(self, ctx: PipelineContext) -> PipelineContext:
        logger.info("▶ Agent 1 started — reading error email alerts")
        ctx.current_agent = 1
        try:
            mail_data = self._fetch_latest_alert_email()
            if not mail_data:
                ctx.add_error(1, "No unread error-alert email found in mailbox.")
                logger.warning("No matching emails found.")
                return ctx

            ctx.raw_email = mail_data
            ctx.email_kv  = self._parse_body_to_kv(
                subject=mail_data.get("subject", ""),
                body=mail_data.get("body", ""),
                received_at=mail_data.get("received_at", ""),
            )
            logger.info(
                "✔ Agent 1 done | subject=%s | log_path=%s | exception=%s",
                mail_data.get("subject"),
                ctx.email_kv.get("log_path", "<not found>"),
                ctx.email_kv.get("exception", "<not found>"),
            )
        except Exception as exc:
            ctx.add_error(1, str(exc))
            logger.exception("Agent 1 failed: %s", exc)
        return ctx

    # ── Body KV parser ─────────────────────────────────────────────────
    def _parse_body_to_kv(self, subject: str, body: str, received_at: str) -> Dict[str, Any]:
        full_text = f"{subject}\n{body}"
        kv: Dict[str, Any] = {}
        kv_line_re = re.compile(
            r"^(?P<key>[A-Za-z][A-Za-z0-9 _\-]{0,40}?)\s*[:=]\s*(?P<value>.+)$"
        )
        extra_lines: List[str] = []

        for raw_line in body.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            m = kv_line_re.match(line)
            if m:
                key   = m.group("key").strip().lower().replace(" ", "_").replace("-", "_")
                key   = _KEY_ALIASES.get(key, key)
                if key not in kv:
                    kv[key] = m.group("value").strip()
            else:
                extra_lines.append(line)

        if extra_lines:
            kv["extra_lines"] = extra_lines

        for field_name, pattern in _BODY_PATTERNS:
            if kv.get(field_name):
                continue
            hit = pattern.search(full_text)
            if hit:
                kv[field_name] = hit.group(1).strip()

        kv.setdefault("log_path", "")
        kv.setdefault("exception", "")
        kv["_email_subject"]     = subject
        kv["_email_received_at"] = received_at
        logger.debug("Body KV parsed — %d keys extracted", len(kv))
        return kv

    # ── IMAP helpers ───────────────────────────────────────────────────
    def _fetch_latest_alert_email(self) -> Optional[Dict]:
        logger.debug("Connecting to IMAP %s:%s as %s",
                     config.EMAIL_IMAP_HOST, config.EMAIL_IMAP_PORT, config.EMAIL_IMAP_USER)
        with imaplib.IMAP4_SSL(config.EMAIL_IMAP_HOST, config.EMAIL_IMAP_PORT) as imap:
            imap.login(config.EMAIL_IMAP_USER, config.EMAIL_IMAP_PASSWORD)
            imap.select(config.EMAIL_IMAP_FOLDER)
            status, data = imap.search(
                None, f'(UNSEEN SUBJECT "{config.EMAIL_SUBJECT_FILTER}")'
            )
            if status != "OK" or not data[0]:
                return None
            uid_list   = data[0].split()
            target_uid = uid_list[-1]
            logger.debug("Found %d emails, processing UID=%s",
                         len(uid_list), target_uid.decode())
            status, msg_data = imap.fetch(target_uid, "(RFC822)")
            if status != "OK":
                logger.error("Failed to fetch email UID %s", target_uid)
                return None
            parsed = email.message_from_bytes(msg_data[0][1])
            imap.store(target_uid, "+FLAGS", "\\Seen")
            return self._extract_fields(parsed, target_uid.decode())

    def _extract_fields(self, msg: email.message.Message, uid: str) -> Dict:
        subject    = self._decode_hdr(msg.get("Subject", ""))
        sender     = self._decode_hdr(msg.get("From", ""))
        date_str   = msg.get("Date", "")
        message_id = msg.get("Message-ID", "")
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    cs   = part.get_content_charset() or "utf-8"
                    body = part.get_payload(decode=True).decode(cs, errors="replace")
                    break
        else:
            cs   = msg.get_content_charset() or "utf-8"
            body = msg.get_payload(decode=True).decode(cs, errors="replace")
        try:
            from email.utils import parsedate_to_datetime
            received_at = parsedate_to_datetime(date_str).isoformat()
        except Exception:
            received_at = datetime.utcnow().isoformat()
        return {
            "uid": uid, "message_id": message_id,
            "subject": subject, "sender": sender,
            "body": body.strip(), "received_at": received_at,
            "raw_headers": dict(msg.items()),
        }

    @staticmethod
    def _decode_hdr(value: str) -> str:
        from email.header import decode_header
        parts = []
        for encoded, cs in decode_header(value):
            if isinstance(encoded, bytes):
                parts.append(encoded.decode(cs or "utf-8", errors="replace"))
            else:
                parts.append(encoded)
        return " ".join(parts)
