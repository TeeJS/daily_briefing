"""Claude usage for the Personal and Work accounts, read from Home Assistant.

A script on each PC (C:\\Scripts\\claude-usage.ps1) reports its account's numbers to
Home Assistant every 5 minutes. The briefing only reads those helpers, so it needs
no Claude sign-in of its own.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime

from briefing.config import HA_TOKEN_FILE, HA_URL, TIMEZONE
from briefing.sources import SectionResult

ACCOUNTS = (("personal", "Personal"), ("work", "Work"))
STALE_SECONDS = 900


def fetch() -> SectionResult:
    token = ""
    if HA_TOKEN_FILE.exists():
        # utf-8-sig: Windows tools may save the file with a BOM.
        token = HA_TOKEN_FILE.read_text(encoding="utf-8-sig").strip()
    if not token:
        raise RuntimeError(
            f"no Home Assistant token. Save one as {HA_TOKEN_FILE.name} in the briefing's secrets folder"
        )
    now = datetime.now(TIMEZONE)
    return {"status": "ready", "accounts": [_account(key, label, token, now) for key, label in ACCOUNTS]}


def _account(key: str, label: str, token: str, now: datetime) -> dict:
    updated = _timestamp(f"input_datetime.claude_{key}_updated", token)
    out = {"label": label, "stale_since": None}
    if updated is None or now.timestamp() - updated > STALE_SECONDS:
        out["stale_since"] = _fmt_time(updated, now) or "never"
    for field, name in (("session", "5h"), ("week", "weekly")):
        pct = _number(f"input_number.claude_{key}_{name}_usage", token)
        resets = _timestamp(f"input_datetime.claude_{key}_{name}_reset", token)
        if resets is not None and resets <= now.timestamp():
            # That window is over; a new one only starts with the next message.
            pct, resets = 0.0, None
        out[f"{field}_pct"] = pct
        out[f"{field}_resets"] = _fmt_time(resets, now)
    return out


def _state(entity_id: str, token: str) -> dict:
    req = urllib.request.Request(
        f"{HA_URL}/api/states/{entity_id}", headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise RuntimeError(
                f"Home Assistant rejected the token in {HA_TOKEN_FILE.name}. Create a new one in Home Assistant"
            ) from exc
        if exc.code == 404:
            raise RuntimeError(f"Home Assistant has no {entity_id}") from exc
        raise


def _number(entity_id: str, token: str) -> float | None:
    try:
        return float(_state(entity_id, token)["state"])
    except ValueError:  # "unknown" / "unavailable"
        return None


def _timestamp(entity_id: str, token: str) -> float | None:
    return _state(entity_id, token)["attributes"].get("timestamp")


def _fmt_time(ts: float | None, now: datetime) -> str | None:
    """Render a Unix time as a short local-time string like 'today 11:00 pm'."""
    if ts is None:
        return None
    dt = datetime.fromtimestamp(ts, TIMEZONE)
    time_str = dt.strftime("%I:%M %p").lstrip("0").lower()
    day = {-1: "yesterday", 0: "today", 1: "tomorrow"}.get((dt.date() - now.date()).days)
    if day:
        return f"{day} {time_str}"
    return dt.strftime("%a %b %d, ").replace(" 0", " ") + time_str
