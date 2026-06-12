"""
devin_integration/devin_client.py
Devin AI v3 REST API client.
"""
from __future__ import annotations
import time
from typing import Any, Dict, List, Optional

from config.settings import config
from utils.logger import get_logger

logger = get_logger("DevinClient")

try:
    import requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False

_BASE     = "https://api.devin.ai/v3"
_TERMINAL = {"exit", "error", "suspended", "terminated"}


class DevinAPIError(Exception):
    def __init__(self, status: int, body: str):
        self.status = status
        super().__init__(f"Devin API {status}: {body}")


class DevinClient:
    def __init__(self) -> None:
        self._org  = config.DEVIN_ORG_ID
        self._hdrs = {
            "Authorization": f"Bearer {config.DEVIN_API_KEY}",
            "Content-Type":  "application/json",
        }

    def _req(self, method: str, path: str, *, body: Optional[Dict] = None) -> Any:
        if not _HAS_REQUESTS:
            raise RuntimeError("pip install requests")
        resp = requests.request(method, f"{_BASE}{path}", headers=self._hdrs, json=body)
        try:
            resp.raise_for_status()
        except requests.exceptions.HTTPError:
            raise DevinAPIError(resp.status_code, resp.text)
        return {} if resp.status_code == 204 or not resp.text.strip() else resp.json()

    def create_session(self, prompt: str, tags: Optional[List[str]] = None) -> Dict:
        b: Dict = {"prompt": prompt}
        if tags:
            b["tags"] = [t for t in tags if t]
        return self._req("POST", f"/organizations/{self._org}/sessions", body=b)

    def get_session(self, sid: str) -> Dict:
        return self._req("GET", f"/organizations/{self._org}/sessions/{sid}")

    def send_message(self, sid: str, message: str) -> Dict:
        return self._req("POST", f"/organizations/{self._org}/sessions/{sid}/messages",
                         body={"message": message})

    def wait_for_session(self, sid: str, poll: int = 10, timeout: int = 3600) -> Dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = self.get_session(sid)
            if s.get("status") in _TERMINAL:
                return s
            time.sleep(poll)
        raise TimeoutError(f"Session {sid} did not finish within {timeout}s")

    def create_knowledge_note(self, name: str, trigger: str, body: str) -> Dict:
        return self._req("POST", f"/organizations/{self._org}/knowledge/notes",
                         body={"name": name, "trigger": trigger, "body": body})

    def create_secret(self, key: str, value: str) -> Dict:
        return self._req("POST", f"/organizations/{self._org}/secrets",
                         body={"key": key, "value": value})
