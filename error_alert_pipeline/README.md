# Error Alert Pipeline — 5 Agents + Devin AI

Automated production incident response pipeline.
Reads error alert emails → extracts exceptions → analyses root cause → generates fixes → emails the customer.

---

## Pipeline Flow

```
📧 Alert Email (IMAP)
        │
   ┌────▼────┐
   │ Agent 1 │  Reads unread alert email, parses body into key-value pairs
   │  Email  │  Extracts: log_path, exception, service, host, trace_id, …
   │ Reader  │
   └────┬────┘
        │  ctx.email_kv  (Python dict)
        │
   [Devin Session 1]  Confirms log path & exception class  ← fire-and-forget
        │
   ┌────▼────┐
   │ Agent 2 │  Opens log file, scans for latest exception block
   │   Log   │  Extracts: exception_type, stack_trace, source_file, source_line
   │ Reader  │
   └────┬────┘
        │  ctx.parsed_metadata  (Python dict)
        │
   [Devin Session 2]  Inspects source file at exception line  ← fire-and-forget
        │
   ┌────▼────┐
   │ Agent 3 │  Opens source file, reads ±20 lines of context
   │Exception│  LLM → root_cause, affected_component, impact, suggested_fix
   │Analyser │
   └────┬────┘
        │  ctx.analysis  (Python dict)
        │
   [Devin Session 3]  Implements fix, runs tests, opens PR  ← WAITS
        │
   ┌────▼────┐
   │ Agent 4 │  LLM → deep Root Cause Analysis (RCA)
   │ Deep    │  why_it_happened, blast_radius, business_impact,
   │  RCA    │  incident_timeline, monitoring_gaps, immediate_actions
   └────┬────┘
        │  ctx.root_cause_report  (Python dict)
        │
   ┌────▼────┐
   │ Agent 5 │  LLM → 2 fix scenarios (Temporary + Permanent)
   │  Fix +  │  Builds HTML incident report email
   │ Mailer  │  Sends to customer via SMTP
   └─────────┘
        │
   📨 Customer receives incident report email
```

---

## Project Structure

```
error_alert_pipeline/
├── main.py                              ← Entry point
├── requirements.txt
├── .env.example                         ← Copy → .env and fill in values
│
├── agents/
│   ├── agent1_email_reader.py           ← IMAP + body KV parser
│   ├── agent2_log_reader.py             ← Log scanner + exception extractor
│   ├── agent3_exception_analyser.py     ← Source file reader + LLM analysis
│   ├── agent4_root_cause_analyser.py    ← Deep RCA via LLM
│   └── agent5_fix_suggester_mailer.py   ← Fix scenarios + HTML email via SMTP
│
├── config/
│   └── settings.py                      ← All env vars in one place
│
├── utils/
│   ├── pipeline_context.py              ← Shared state dataclass
│   ├── llm_client.py                    ← LLM wrapper (Anthropic default)
│   └── logger.py                        ← Logging setup
│
├── devin_integration/
│   ├── devin_client.py                  ← Devin v3 REST API client
│   ├── prompt_builder.py                ← Builds prompts for each Devin session
│   └── pipeline_runner.py              ← Orchestrates agents + Devin sessions
│
├── logs/                                ← Place log files here for local testing
└── metadata/                            ← Auto-created JSON metadata store
```

---

## Quick Start

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure secrets
In **Devin AI → Settings → Secrets Manager**, add:

| Secret | Description |
|---|---|
| `DEVIN_API_KEY` | Service user key (`cog_…`) from Devin Settings |
| `DEVIN_ORG_ID` | Organization ID from Devin Settings |
| `LLM_API_KEY` | Anthropic API key (`sk-ant-…`) |
| `EMAIL_IMAP_HOST` | e.g. `imap.gmail.com` |
| `EMAIL_IMAP_USER` | Alert inbox address |
| `EMAIL_IMAP_PASSWORD` | App password (not your login password) |
| `LOG_STORAGE_LOCAL_PATH` | e.g. `/var/log/services` |
| `CODE_BASE_PATH` | Root of your source code, e.g. `/app/src` |
| `CUSTOMER_EMAIL` | Who receives the incident report |
| `SMTP_HOST` | e.g. `smtp.gmail.com` |
| `SMTP_USER` | Sender email address |
| `SMTP_PASSWORD` | SMTP app password |
| `SMTP_FROM` | From address shown in email |

### 3. Run
```bash
# Full run
python main.py

# Dry run (no Devin API calls, no emails sent)
python main.py --dry-run

# Full run + print JSON report
python main.py --json
```

---

## Data Transfer Between Agents

All inter-agent data is passed as **Python dicts in memory** via the `PipelineContext` object. No serialisation between agents at runtime.

| From → To | Context field | Contents |
|---|---|---|
| Agent 1 → Agent 2 | `ctx.email_kv` | log_path, exception, service, host, … |
| Agent 2 → Agent 3 | `ctx.parsed_metadata` | exception_type, stack_trace, source_file, … |
| Agent 3 → Agent 4 | `ctx.analysis` | root_cause, suggested_fix, confidence, … |
| Agent 4 → Agent 5 | `ctx.root_cause_report` | RCA with blast_radius, business_impact, … |
| Agent 5 → Customer | SMTP email | HTML incident report with both fix scenarios |

Agent 2 also writes `ctx.parsed_metadata` to a **JSON file on disk** (`METADATA_STORE_PATH`) for audit/replay — this is the only place JSON is used at runtime.

---

## Swapping the LLM

Edit `utils/llm_client.py` → replace the body of `ask_llm()`:

**OpenAI:**
```python
import openai
client = openai.OpenAI(api_key=config.LLM_API_KEY)
resp = client.chat.completions.create(
    model=config.LLM_MODEL,
    messages=[
        {"role": "system", "content": system_prompt},
        {"role": "user",   "content": user_prompt},
    ]
)
text = resp.choices[0].message.content
```

---

## Devin AI Integration Notes

- All secrets go in **Devin Secrets Manager** — never in the prompt.
- Upload the entire project folder to Devin as a new project.
- Devin runs 3 sessions automatically:
  - **Session 1** (fire-and-forget): confirms the log path is valid.
  - **Session 2** (fire-and-forget): inspects the source file.
  - **Session 3** (blocking): implements the fix, runs tests, opens a PR.
- Sessions 1 and 2 run concurrently with the local agents — the pipeline doesn't wait for them.
- Session 3 blocks until Devin finishes or times out (1 hour default).
