"""
config/settings.py
Configuration — all values read from environment variables.
Set these in Devin AI → Settings → Secrets Manager.
"""
import os


class Config:
    # ── IMAP / Email inbox ────────────────────────────────────────────
    EMAIL_IMAP_HOST      = os.getenv("EMAIL_IMAP_HOST",      "imap.gmail.com")
    EMAIL_IMAP_PORT      = int(os.getenv("EMAIL_IMAP_PORT",  "993"))
    EMAIL_IMAP_USER      = os.getenv("EMAIL_IMAP_USER",      "")
    EMAIL_IMAP_PASSWORD  = os.getenv("EMAIL_IMAP_PASSWORD",  "")
    EMAIL_IMAP_FOLDER    = os.getenv("EMAIL_IMAP_FOLDER",    "INBOX")
    EMAIL_SUBJECT_FILTER = os.getenv("EMAIL_SUBJECT_FILTER", "ERROR ALERT")

    # ── Log storage ───────────────────────────────────────────────────
    LOG_STORAGE_TYPE       = os.getenv("LOG_STORAGE_TYPE",       "local")
    LOG_STORAGE_LOCAL_PATH = os.getenv("LOG_STORAGE_LOCAL_PATH", "/var/log")
    LOG_STORAGE_S3_BUCKET  = os.getenv("LOG_STORAGE_S3_BUCKET",  "")
    LOG_STORAGE_S3_REGION  = os.getenv("LOG_STORAGE_S3_REGION",  "us-east-1")

    # ── Source code base (Agent 3 file lookup) ────────────────────────
    CODE_BASE_PATH = os.getenv("CODE_BASE_PATH", "")

    # ── Metadata persistence ──────────────────────────────────────────
    METADATA_STORE_PATH = os.getenv(
        "METADATA_STORE_PATH", "/tmp/metadata/store.json"
    )

    # ── Devin AI API ──────────────────────────────────────────────────
    DEVIN_API_KEY = os.getenv("DEVIN_API_KEY", "")
    DEVIN_ORG_ID  = os.getenv("DEVIN_ORG_ID",  "")

    # ── LLM (Agents 3, 4, 5) — default: Anthropic Claude ─────────────
    LLM_API_KEY    = os.getenv("LLM_API_KEY", os.getenv("ANTHROPIC_API_KEY", ""))
    LLM_MODEL      = os.getenv("LLM_MODEL",   "claude-sonnet-4-6")
    LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "2048"))

    # ── SMTP / Customer email (Agent 5) ───────────────────────────────
    CUSTOMER_EMAIL = os.getenv("CUSTOMER_EMAIL", "")
    SMTP_HOST      = os.getenv("SMTP_HOST",      "smtp.gmail.com")
    SMTP_PORT      = int(os.getenv("SMTP_PORT",  "587"))
    SMTP_USER      = os.getenv("SMTP_USER",      "")
    SMTP_PASSWORD  = os.getenv("SMTP_PASSWORD",  "")
    SMTP_FROM      = os.getenv("SMTP_FROM",      "alerts@yourcompany.com")
    SMTP_USE_TLS   = os.getenv("SMTP_USE_TLS",   "true").lower() == "true"


config = Config()
