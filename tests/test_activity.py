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
        self.assertEqual(next(event["title"] for event in events if "title" in event), "[已隐藏]")
        cases = json.loads((ROOT / "tests/fixtures/redaction-cases.json").read_text(encoding="utf-8"))
        for raw, expected in cases:
            self.assertEqual(sanitize_title(raw), expected)
