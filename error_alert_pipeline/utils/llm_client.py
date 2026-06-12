"""
utils/llm_client.py
Thin LLM wrapper — default: Anthropic Claude.
Swap ask_llm() body to use OpenAI, Azure, Gemini, etc.
"""
from __future__ import annotations
import json
import re
from typing import Any

from config.settings import config
from utils.logger import get_logger

logger = get_logger("LLMClient")

try:
    import requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False


def ask_llm(
    system_prompt: str,
    user_prompt:   str,
    expect_json:   bool = False,
) -> Any:
    """
    Call the LLM and return the text response (or parsed dict if expect_json=True).

    To switch providers, replace this function body.
    OpenAI example:
        import openai
        client = openai.OpenAI(api_key=config.LLM_API_KEY)
        resp = client.chat.completions.create(
            model=config.LLM_MODEL,
            messages=[{"role":"system","content":system_prompt},
                      {"role":"user","content":user_prompt}]
        )
        text = resp.choices[0].message.content
    """
    if not _HAS_REQUESTS:
        logger.error("requests not installed — run: pip install requests")
        return {} if expect_json else ""

    if not config.LLM_API_KEY:
        logger.warning("LLM_API_KEY not set — returning stub response")
        return {} if expect_json else "[LLM_API_KEY not configured]"

    headers = {
        "x-api-key":         config.LLM_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type":      "application/json",
    }
    payload = {
        "model":      config.LLM_MODEL,
        "max_tokens": config.LLM_MAX_TOKENS,
        "system":     system_prompt,
        "messages":   [{"role": "user", "content": user_prompt}],
    }

    try:
        resp = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers=headers,
            json=payload,
            timeout=120,
        )
        resp.raise_for_status()
        text = resp.json()["content"][0]["text"].strip()

        if expect_json:
            clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
            return json.loads(clean)

        return text

    except Exception as exc:
        logger.error("LLM call failed: %s", exc)
        return {} if expect_json else f"[LLM error: {exc}]"
