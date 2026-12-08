"""Claude usage read from Home Assistant: both accounts, sleeping PCs, bad tokens."""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import date, datetime

import pytest

from briefing.config import TIMEZONE
from briefing.render import render
from briefing.sources import claude_usage


@pytest.fixture
def ha(monkeypatch, tmp_path):
    """Fake Home Assistant: entity_id -> number (input_number) or Unix time (input_datetime)."""
    now = datetime.now(TIMEZONE).timestamp()
    states = {}
    for key, five, week in (("personal", 12.0, 34.0), ("work", 56.0, 81.0)):
        states[f"input_number.claude_{key}_5h_usage"] = five
        states[f"input_number.claude_{key}_weekly_usage"] = week
        states[f"input_datetime.claude_{key}_5h_reset"] = now + 3600
        states[f"input_datetime.claude_{key}_weekly_reset"] = now + 4 * 86400
        states[f"input_datetime.claude_{key}_updated"] = now - 60

    def urlopen(req, timeout):
        assert req.get_header("Authorization") == "Bearer good"
        entity = req.full_url.rsplit("/", 1)[1]
        value = states[entity]
        if isinstance(value, int):
            raise urllib.error.HTTPError(req.full_url, value, "", {}, None)
        return io.BytesIO(json.dumps({"state": str(value), "attributes": {"timestamp": value}}).encode())

    token = tmp_path / "ha_token.txt"
    token.write_text("good\r\n", encoding="utf-8-sig")
    monkeypatch.setattr(claude_usage, "HA_TOKEN_FILE", token)
    monkeypatch.setattr(claude_usage.urllib.request, "urlopen", urlopen)
    return states


def test_both_accounts_render(ha):
    result = claude_usage.fetch()
    assert [(a["label"], a["session_pct"], a["week_pct"], a["stale_since"]) for a in result["accounts"]] == [
        ("Personal", 12.0, 34.0, None),
        ("Work", 56.0, 81.0, None),
    ]
    _, html = render({"claude_usage": result}, date(2026, 12, 8))
    for text in ("Personal", "Work", "12%", "34%", "56%", "81%"):
        assert text in html


def test_sleeping_pc_is_marked_and_finished_window_is_zero(ha):
    now = datetime.now(TIMEZONE).timestamp()
    ha["input_datetime.claude_work_updated"] = now - 8 * 3600
    ha["input_datetime.claude_work_5h_reset"] = now - 3600
    work = claude_usage.fetch()["accounts"][1]
    assert work["stale_since"]
    assert (work["session_pct"], work["session_resets"], work["week_pct"]) == (0.0, None, 81.0)


def test_unknown_number_is_blank(ha):
    ha["input_number.claude_work_5h_usage"] = "unknown"
    assert claude_usage.fetch()["accounts"][1]["session_pct"] is None


def test_rejected_token_says_so(ha):
    ha["input_datetime.claude_personal_updated"] = 401
    with pytest.raises(RuntimeError, match="rejected the token"):
        claude_usage.fetch()


def test_missing_token_says_so(ha, monkeypatch, tmp_path):
    monkeypatch.setattr(claude_usage, "HA_TOKEN_FILE", tmp_path / "nope.txt")
    with pytest.raises(RuntimeError, match="no Home Assistant token"):
        claude_usage.fetch()
