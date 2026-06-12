"""
utils/pipeline_context.py
Shared state object passed through all 5 agents.

Inter-agent data format:  Python dict (in-memory, no serialisation).

Field ownership
───────────────
  Agent 1  →  raw_email, email_kv
  Agent 2  →  parsed_metadata
  Agent 3  →  analysis
  Agent 4  →  root_cause_report
  Agent 5  →  fix_scenarios, email_sent_status
"""
from __future__ import annotations
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class PipelineContext:
    pipeline_id:   str                  = field(default_factory=lambda: str(uuid.uuid4()))
    current_agent: int                  = 0
    errors:        Dict[int, List[str]] = field(default_factory=dict)

    # Agent 1 — full email payload + KV-parsed body
    raw_email: Dict[str, Any] = field(default_factory=dict)
    email_kv:  Dict[str, Any] = field(default_factory=dict)

    # Agent 2 — latest exception extracted from the log file
    parsed_metadata: Dict[str, Any] = field(default_factory=dict)

    # Agent 3 — LLM exception analysis
    analysis: Dict[str, Any] = field(default_factory=dict)

    # Agent 4 — deep root cause analysis
    root_cause_report: Dict[str, Any] = field(default_factory=dict)

    # Agent 5 — fix scenarios + email delivery status
    fix_scenarios:     Dict[str, Any] = field(default_factory=dict)
    email_sent_status: Dict[str, Any] = field(default_factory=dict)

    def add_error(self, agent: int, message: str) -> None:
        self.errors.setdefault(agent, []).append(message)
