import sys
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from support import ROOT, FIXTURE_HOME
sys.path.insert(0, str(ROOT / "scripts"))
import collect_agent_logs as logs
from activity import ActivityItem, iter_activity
from sync_seedo import to_events, sanitize_title
import json
import os
import tempfile
from pathlib import Path

class ActivityTests(unittest.TestCase):
    def test_stream_keeps_full_session_cwd_and_prompt_semantics(self):
        with patch.object(logs, "HOME", str(FIXTURE_HOME)), patch.dict(os.environ, {"AGENT_WORKLOG_HOME": str(FIXTURE_HOME)}):
            claude = list(iter_activity("claude"))
            self.assertEqual([item.kind for item in claude], ["prompt", "activity", "activity", "prompt"])
            self.assertEqual(claude[0].session_id, "claude-full-session-123456")
            self.assertEqual(claude[0].cwd, "D:/Projects/Seedo")
            self.assertTrue(all(item.text is None for item in claude if item.kind == "activity"))
            codex = list(iter_activity("codex"))
            self.assertTrue(any(item.cwd == "D:/Projects/Seedo" for item in codex))
            self.assertTrue(any(item.cwd == "D:/Projects/Blog" for item in codex))
            grok = list(iter_activity("grok"))
            self.assertEqual(len(grok), 1)
            self.assertEqual(grok[0].kind, "session_start")

    def test_codex_home_override_and_synthetic_home_priority(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "sessions/rollout-custom.jsonl"
            source.parent.mkdir()
            source.write_text(json.dumps({"timestamp": "2026-11-07T12:00:00Z", "type": "response_item", "payload": {"cwd": "D:/Custom", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>synthetic</environment_context>"}, {"type": "input_text", "text": "Check custom Codex home"}]}}), encoding="utf-8")
            with patch.dict(os.environ, {"CODEX_HOME": str(root), "AGENT_WORKLOG_HOME": ""}):
                items = list(iter_activity("codex"))
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0].cwd, "D:/Custom")
                self.assertEqual(items[0].kind, "prompt")
                ledger = list(logs.adapter_codex())
                self.assertEqual(len(ledger), 1)
                self.assertEqual(logs.clean_intent(ledger[0][3]), "Check custom Codex home")
                self.assertEqual(logs._session_counts()["Codex"], 1)
            with patch.dict(os.environ, {"CODEX_HOME": str(root), "AGENT_WORKLOG_HOME": str(FIXTURE_HOME)}), patch.object(logs, "HOME", str(FIXTURE_HOME)):
                self.assertFalse(any(item.cwd == "D:/Custom" for item in iter_activity("codex")))

    def test_thinning_deterministic_ids_metadata_and_redaction(self):
        now = datetime.now(timezone.utc)
        items = [ActivityItem(now + timedelta(seconds=n), "activity", "codex", "session", "D:/Demo", None) for n in [0, 10, 29, 30, 31, 60]]
        items.insert(0, ActivityItem(now, "prompt", "codex", "session", "D:/Demo", "sk-abcdefghijklmnop12345"))
        events = to_events(items)
        self.assertEqual(sum(event["event"] == "heartbeat" for event in events), 3)
        self.assertEqual(to_events(items), events)
        self.assertFalse(any("title" in event for event in to_events(items, "metadata")))
        self.assertEqual(next(event["title"] for event in events if "title" in event), "[密钥已隐藏]")
        cases = json.loads((ROOT / "tests/fixtures/redaction-cases.json").read_text(encoding="utf-8"))
        for raw, expected in cases:
            self.assertEqual(sanitize_title(raw), expected)

    def test_incremental_filter_preserves_heartbeat_phase(self):
        start = datetime(2026, 11, 8, tzinfo=timezone.utc)
        items = [ActivityItem(start + timedelta(seconds=n), "activity", "codex", "session", "D:/Demo", None) for n in range(0, 101, 10)]
        full = to_events(items, "metadata")
        cutoff = int((start + timedelta(seconds=10)).timestamp() * 1000)
        incremental = to_events(items, "metadata", since_ms=cutoff)
        expected = [event for event in full if event["ts"] >= cutoff]
        self.assertEqual(incremental, expected)
        self.assertFalse(any(event["event"] == "session_start" for event in incremental))

    def test_old_session_file_with_recent_prompt_is_included(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "sessions/rollout-2020-01-01T00-00-00-old.jsonl"
            source.parent.mkdir()
            now = datetime.now(timezone.utc)
            old = now - timedelta(days=40)
            rows = [
                {"timestamp": old.isoformat(), "type": "session_meta", "payload": {"cwd": "D:/LongSession"}},
                {"timestamp": old.isoformat(), "type": "response_item", "payload": {"role": "user", "content": "Original session intention"}},
                {"timestamp": now.isoformat(), "type": "response_item", "payload": {"role": "user", "content": "Continue the existing project"}},
            ]
            source.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
            since = now - timedelta(hours=2)
            with patch.dict(os.environ, {"CODEX_HOME": str(root), "AGENT_WORKLOG_HOME": ""}):
                self.assertTrue(any(logs.clean_intent(row[3]) == "Continue the existing project" for row in logs.adapter_codex(since)))
                history = list(iter_activity("codex", since, include_history=True))
                self.assertEqual(len(history), 3)
                converted = to_events(history, since_ms=int(since.timestamp() * 1000))
                self.assertEqual([event["event"] for event in converted], ["prompt"])
                self.assertEqual(converted[0]["title"], "Original session intention")
