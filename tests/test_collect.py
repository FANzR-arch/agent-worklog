"""Redaction, prompt counting, Gemini CLI and terminal output. Synthetic data only."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from support import ROOT, FIXTURE_HOME, FrozenDateTime, collector
sys.path.insert(0, str(ROOT / "scripts"))
import collect_agent_logs as logs

S, E, U = logs.SECRET_MASK, logs.EMAIL_MASK, logs.USER_MASK


def run_cli(out, *extra):
    module = collector()
    module.datetime = FrozenDateTime
    stdout = io.StringIO()
    with patch.dict(os.environ, {"AGENT_WORKLOG_HOME": str(FIXTURE_HOME)}), contextlib.redirect_stdout(stdout):
        module.main(["--granularity", "week", "--since", "30", "--out", str(out), *extra])
    return stdout.getvalue()


class RedactTextTests(unittest.TestCase):
    def check(self, cases, users=()):
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(logs.redact_text(raw, users=list(users)), expected)

    def test_secrets(self):
        self.check([
            ("key sk-ant-api03-abcdefghijklmnopqrstuv", "key " + S),
            ("xai-abcdefghijklmnopqrstuvwx", S),
            ("AIzaSyA1234567890abcdefghijklmnopqrstuv", S),
            ("glpat-abcdefghijklmnopqrstu", S),
            ("hf_abcdefghijklmnopqrstuvwxyz1234", S),
            ("Authorization: Bearer abc.def-ghi_jkl.mnop12", "Authorization: Bearer " + S),
            ("password: hunter2hunter2", "password: " + S),
            ('"api_key": "Abc123SecretValue"', '"api_key": "' + S + '"'),
            ("-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY----- done", S + " done"),
            ("task-abcdefghijklmnopqrstuvwxyz stays", "task-abcdefghijklmnopqrstuvwxyz stays"),
            ("commit a1b2c3d is short", "commit a1b2c3d is short"),
            ("token 数量 128", "token 数量 128"),
            ("token=super-secret-value，下一句", "token=" + S + "，下一句"),
        ])

    def test_emails(self):
        self.check([
            ("mail jane.doe@example.com now", "mail " + E + " now"),
            ("邮箱是demo_user@163.com的那个", "邮箱是" + E + "的那个"),
            ("keep icon@2x.png and logo@3x.webp", "keep icon@2x.png and logo@3x.webp"),
            ("npm i @types/node", "npm i @types/node"),
        ])

    def test_user_paths(self):
        self.check([
            (r"C:\Users\bob\Desktop\a.md", "C:\\Users\\" + U + "\\Desktop\\a.md"),
            ("C:/Users/bob/Desktop", "C:/Users/" + U + "/Desktop"),
            ("C:\\\\Users\\\\bob\\\\x", "C:\\\\Users\\\\" + U + "\\\\x"),
            ("/Users/alice/code", "/Users/" + U + "/code"),
            ("cd /home/carol && ls", "cd /home/" + U + " && ls"),
            ("/mnt/c/Users/dave/x", "/mnt/c/Users/" + U + "/x"),
            (r"C:\Users\Public\Documents", r"C:\Users\Public\Documents"),
            ("https://example.com/home/frank", "https://example.com/home/frank"),
            (r"C:\Users\Alice Smith\project", "C:\\Users\\" + U + "\\project"),
            ("cd /home/carol && ls /tmp", "cd /home/" + U + " && ls /tmp"),
        ])

    def test_known_user_with_space_and_claude_slug(self):
        self.check([
            (r"open C:\Users\Jane Doe\Projects\Blog", "open C:\\Users\\" + U + "\\Projects\\Blog"),
            (r"C:\Users\Jane Doe的文件", "C:\\Users\\" + U + "的文件"),
            ("C--Users-Jane-Doe-Projects-Blog", "C--Users-" + U + "-Projects-Blog"),
            ("-home-jane-doe-site", "-home-" + U + "-site"),
        ], users=["Jane Doe", "jane-doe"])

    def test_project_label(self):
        self.assertEqual(logs.project_label(r"C:\Users\bob"), "~")
        self.assertEqual(logs.project_label("/home/carol/"), "~")
        self.assertEqual(logs.project_label("D:/Projects/Blog"), "Blog")
        self.assertEqual(logs.project_label(r"C:\Users\bob", redact=False), "bob")
        self.assertIsNone(logs.project_label("D:/x/node_modules"))


class AdapterTests(unittest.TestCase):
    def test_claude_counts_only_real_prompts(self):
        rows = [
            {"type": "user", "timestamp": "2026-11-07T01:00:00Z", "cwd": "D:/Work/Site", "message": {"content": "Real prompt one"}},
            {"type": "user", "timestamp": "2026-11-07T01:00:10Z", "cwd": "D:/Work/Site", "message": {"content": [{"type": "tool_result", "content": "output"}]}},
            {"type": "user", "timestamp": "2026-11-07T01:00:15Z", "cwd": "D:/Work/WanderedInto", "toolUseResult": {"stdout": "x"},
             "message": {"content": [{"tool_use_id": "toolu_1", "type": "tool_result", "content": "big output"}]}},
            {"type": "user", "timestamp": "2026-11-07T01:00:16Z", "cwd": "D:/Work/Site", "message": {"content": 'Why is "tool_use_id" missing here'}},
            {"type": "user", "timestamp": "2026-11-07T01:00:20Z", "cwd": "D:/Work/Site", "isSidechain": True, "message": {"content": "Prompt written for a sub-agent"}},
            {"type": "user", "timestamp": "2026-11-07T01:00:30Z", "cwd": "D:/Work/Site", "isMeta": True, "message": {"content": "Injected meta text"}},
            {"type": "user", "timestamp": "2026-11-07T01:00:40Z", "cwd": "D:/Work/Site", "message": {"content": [
                {"type": "text", "text": "<system-reminder>noise</system-reminder>"}, {"type": "text", "text": "Second block is the real prompt"}]}},
            {"type": "user", "timestamp": "2026-11-07T01:00:50Z", "cwd": "D:/Work/Site", "message": "not a dict"},
        ]
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home) / ".claude/projects/demo"
            folder.mkdir(parents=True)
            data = "\n".join(json.dumps(r) for r in rows).encode("utf-8") + b"\n\xff\xfe broken line\n"
            data += json.dumps({"type": "user", "timestamp": "2026-11-07T01:01:00Z", "cwd": "D:/Work/Site", "message": {"content": "After the broken line"}}).encode("utf-8")
            (folder / "session-a.jsonl").write_bytes(data)
            with patch.object(logs, "HOME", home), patch.object(logs, "datetime", FrozenDateTime), \
                    patch.dict(logs.ADAPTERS, {"Claude": logs.adapter_claude}, clear=True):
                buckets = logs.collect("week", 30, 60)
        source = next(iter(buckets.values()))["src"]["Claude"]
        self.assertEqual(source["count"], 4)
        self.assertEqual(source["intents"], ["After the broken line", "Second block is the real prompt",
                                             'Why is "tool_use_id" missing here', "Real prompt one"])
        self.assertEqual(source["projects"], {"Site"})

    def test_gemini_cli_json_and_jsonl(self):
        with patch.object(logs, "HOME", str(FIXTURE_HOME)):
            rows = list(logs.adapter_gemini())
            self.assertEqual(logs._session_counts()["Gemini"], 2)
        texts = [logs.clean_intent(r[3], redact=False) for r in rows]
        self.assertEqual(len(rows), 3)   # 重复 id 只算一次
        self.assertIn("Plan the release notes for /home/jdoe/site", texts)
        self.assertEqual({r[1] for r in rows}, {"D:/Projects/Blog", None})


class CliTests(unittest.TestCase):
    def test_default_outputs_three_redacted_files(self):
        with tempfile.TemporaryDirectory() as out:
            printed = run_cli(out)
            files = sorted(os.listdir(out))
            self.assertEqual(files, ["worklog-intents.week.json", "worklog-intents.week.md", "worklog-summary.week.csv"])
            content = "".join((Path(out) / f).read_text(encoding="utf-8-sig") for f in files)
            for leaked in ["sk-abcdefghijklmnop12345", "jane.doe@example.com", "Abc123SecretValue", "jdoe"]:
                self.assertNotIn(leaked, content)
            self.assertIn("已脱敏", printed)
            self.assertIn("合计", printed)
            self.assertIn("输出 3 个文件", printed)

    def test_no_redact_and_no_csv(self):
        with tempfile.TemporaryDirectory() as out:
            printed = run_cli(out, "--no-redact", "--no-csv")
            self.assertEqual(sorted(os.listdir(out)), ["worklog-intents.week.json", "worklog-intents.week.md"])
            md = (Path(out) / "worklog-intents.week.md").read_text(encoding="utf-8")
            self.assertIn("sk-abcdefghijklmnop12345", md)
            self.assertIn("jane.doe@example.com", md)
            self.assertIn("未脱敏", printed)

    def test_list_agents_table(self):
        with tempfile.TemporaryDirectory() as out:
            printed = run_cli(out, "--list-agents")
            self.assertEqual(os.listdir(out), [])
        lines = printed.splitlines()
        self.assertTrue(lines[0].startswith("本机 Agent 日志"))
        self.assertIn("  ✓ Claude Code   1 个会话", lines)
        self.assertIn("  ✓ Gemini CLI    2 个会话", lines)

    def test_default_window_aligns_to_calendar(self):
        from datetime import datetime, timezone, timedelta
        tz = timezone(timedelta(hours=8))
        wednesday = datetime(2026, 12, 2, 15, 30, tzinfo=tz)
        self.assertEqual(logs.default_window("week", wednesday), (datetime(2026, 11, 9, tzinfo=tz), "近 4 周（11-09 起）"))
        self.assertEqual(logs.default_window("day", wednesday)[0], datetime(2026, 11, 26, tzinfo=tz))
        self.assertEqual(logs.default_window("month", datetime(2026, 1, 15, tzinfo=tz))[0], datetime(2025, 11, 1, tzinfo=tz))

    def test_since_must_be_positive(self):
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                run_cli(out, "--since", "0")


if __name__ == "__main__":
    unittest.main()
