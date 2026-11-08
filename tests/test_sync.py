import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from support import ROOT
sys.path.insert(0, str(ROOT / "scripts"))
import sync_seedo as sync
from activity import ActivityItem

class SyncTests(unittest.TestCase):
    def test_batches_obey_utf8_size_and_count_limits(self):
        events = [{"event_id": str(i), "cwd": "中" * 1024} for i in range(200)]
        batches = list(sync.event_batches(events))
        self.assertGreater(len(batches), 2)
        self.assertEqual([event for batch in batches for event in batch], events)
        for batch in batches:
            self.assertLessEqual(len(batch), 100)
            self.assertLessEqual(len(json.dumps(batch, ensure_ascii=False).encode("utf-8")), 256 * 1024)
        self.assertEqual(list(sync.event_batches([])), [])

    def test_incremental_run_does_not_create_new_events_from_old_lines(self):
        from datetime import timedelta
        now = datetime.now(timezone.utc)
        first = now - timedelta(hours=2, seconds=5)
        items = [ActivityItem(first + timedelta(seconds=n), "activity", "codex", "stable", "D:/Synthetic", None) for n in range(0, 101, 10)]
        seen = set()
        batches = []

        def stream(agent, since, include_history=False):
            if agent != "codex":
                return []
            return items if include_history else [item for item in items if item.local_dt >= since]

        def request(_, method, endpoint, body=None):
            if method == "GET":
                return {"agentlog_enabled": True, "agentlog_capture": "metadata"}
            accepted = sum(event["event_id"] not in seen for event in body)
            seen.update(event["event_id"] for event in body)
            batches.append(accepted)
            return {"accepted": accepted, "duplicates": len(body)-accepted, "skipped": 0, "rejected": []}

        with tempfile.TemporaryDirectory() as directory:
            discovery = Path(directory) / "discovery.json"
            discovery.write_text("{}")
            env = {"SEEDO_DISCOVERY_FILE": str(discovery), "SEEDO_SYNC_STATE_FILE": str(Path(directory) / "state.json")}
            with patch.dict(os.environ, env), patch.object(sync, "iter_activity", side_effect=stream), patch.object(sync, "request", side_effect=request):
                self.assertEqual(sync.main(["--quiet"]), 0)
                first_batches = len(batches)
                self.assertEqual(sync.main(["--quiet"]), 0)
                self.assertEqual(batches[first_batches:], [0])

    def test_batches_duplicates_failure_disabled_and_state_commit(self):
        mode = {"status": 200, "enabled": True, "post_count": 0, "fail_batch": 0}
        seen = set()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def reply(self, data, status=200):
                self.send_response(status); self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write(json.dumps(data).encode())
            def do_GET(self):
                self.reply({"ok": True, "data": {"agentlog_enabled": mode["enabled"], "agentlog_capture": "metadata"}}, mode["status"])
            def do_POST(self):
                mode["post_count"] += 1
                values = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if mode["post_count"] == mode["fail_batch"]:
                    self.reply({"ok": False}, 500); return
                if any("title" in value for value in values):
                    self.reply({"ok": False}, 500); return
                duplicates = sum(value["event_id"] in seen for value in values)
                seen.update(value["event_id"] for value in values)
                self.reply({"ok": True, "data": {"accepted": len(values)-duplicates, "duplicates": duplicates, "skipped": 0, "rejected": []}})
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                directory = Path(directory)
                token = directory / "token"; token.write_text("a" * 64)
                discovery = directory / "discovery.json"
                discovery.write_text(json.dumps({"base_url": "http://127.0.0.1:%s" % server.server_port, "token_file": str(token)}))
                state = directory / "state.json"
                items = [ActivityItem(datetime.now(timezone.utc), "prompt", "codex", "session-%s" % i, "D:/Synthetic", "not transmitted") for i in range(101)]
                env = {"SEEDO_DISCOVERY_FILE": str(discovery), "SEEDO_SYNC_STATE_FILE": str(state)}
                with patch.dict(os.environ, env), patch.object(sync, "iter_activity", side_effect=lambda agent, _, **kwargs: items if agent == "codex" else []), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    mode["fail_batch"] = 2
                    self.assertEqual(sync.main(["--quiet"]), 1)
                    self.assertFalse(state.exists())
                    mode["fail_batch"] = 0
                    self.assertEqual(sync.main(["--quiet"]), 0)
                    self.assertTrue(state.exists())
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output): self.assertEqual(sync.main(["--json"]), 0)
                    self.assertEqual(json.loads(output.getvalue())["accepted"], 0)
                    mode["enabled"] = False
                    previous = state.read_bytes()
                    self.assertEqual(sync.main(["--quiet"]), 2)
                    self.assertEqual(state.read_bytes(), previous)
                    mode["enabled"] = True; mode["status"] = 401
                    self.assertEqual(sync.main(["--quiet"]), 1)
                    mode["status"] = 403
                    self.assertEqual(sync.main(["--quiet"]), 2)
                    with patch.object(sync, "request", side_effect=TimeoutError):
                        self.assertEqual(sync.main(["--quiet"]), 1)
                    self.assertEqual(state.read_bytes(), previous)
                    discovery.unlink()
                    self.assertEqual(sync.main(["--quiet"]), 2)
        finally:
            server.shutdown(); server.server_close(); thread.join()

    def test_http_timeout_is_bounded(self):
        import time
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self): time.sleep(0.2)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                token = Path(directory) / "token"; token.write_text("a" * 64)
                discovery = {"base_url": "http://127.0.0.1:%s" % server.server_port, "token_file": str(token)}
                with self.assertRaises(TimeoutError):
                    sync.request(discovery, "GET", "/api/v1/status", timeout=0.02)
        finally:
            server.shutdown(); server.server_close(); thread.join()
