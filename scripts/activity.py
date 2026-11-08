"""Timestamp-only activity stream. Legacy intent adapters retain their output."""
import glob
import json
import os
import re
import urllib.parse
from collections import namedtuple
from datetime import datetime
import collect_agent_logs as logs

ActivityItem = namedtuple("ActivityItem", "local_dt kind agent session_id cwd text")

def _texts(payload):
    content = payload.get("content")
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [part["text"] for part in content if isinstance(part, dict) and isinstance(part.get("text"), str)]
    return []

def iter_activity(agent, since_dt=None):
    name = agent.lower()
    if name in ("claude", "claude-code"):
        files = glob.glob(os.path.join(logs.HOME, ".claude/projects/*/*.jsonl"))
    elif name == "codex":
        codex_home = os.path.join(logs.HOME, ".codex")
        if not os.environ.get("AGENT_WORKLOG_HOME"):
            codex_home = os.environ.get("CODEX_HOME") or codex_home
        files = glob.glob(os.path.join(codex_home, "sessions/**/*.jsonl"), recursive=True)
        files += glob.glob(os.path.join(codex_home, "archived_sessions/**/*.jsonl"), recursive=True)
    elif name == "grok":
        files = glob.glob(os.path.join(logs.HOME, ".grok/sessions/*/*/chat_history.jsonl"))
    else:
        return
    cutoff = logs._cutoff(since_dt)
    for filename in sorted(set(files)):
        # Use mtime for append-only logs so old sessions with new activity stay visible.
        try:
            if cutoff and datetime.fromtimestamp(os.path.getmtime(filename)).astimezone() < cutoff:
                continue
            if name == "grok":
                session_id = os.path.basename(os.path.dirname(filename))
                dt = logs._uuid7_ms(session_id)
                if dt and (since_dt is None or dt >= since_dt):
                    cwd = urllib.parse.unquote(os.path.basename(os.path.dirname(os.path.dirname(filename))))
                    yield ActivityItem(dt, "session_start", "grok", session_id, cwd, None)
                continue
            session_id = os.path.splitext(os.path.basename(filename))[0]
            cwd = None
            with open(filename, encoding="utf-8") as source:
                for line in source:
                    try:
                        record = json.loads(line)
                        if not isinstance(record, dict):
                            continue
                        payload = record.get("payload") if isinstance(record.get("payload"), dict) else record
                        candidate = record.get("cwd") or payload.get("cwd")
                        if isinstance(candidate, str):
                            cwd = candidate
                        parts = _texts(record.get("message", {})) if name in ("claude", "claude-code") else _texts(payload)
                        content = "\n".join(parts)
                        if content:
                            match = re.search(r"<cwd>(.*?)</cwd>", content, flags=re.S)
                            if match:
                                cwd = match.group(1)
                        dt = logs.parse_iso(record.get("timestamp") or payload.get("timestamp"))
                        if dt is None or (since_dt and dt < since_dt):
                            continue
                        if name == "codex" and record.get("type") in ("session_meta", "turn_context"):
                            yield ActivityItem(dt, "session_start", name, session_id, cwd, None)
                            continue
                        is_user = record.get("type") == "user" if name in ("claude", "claude-code") else (payload.get("role") or record.get("role")) == "user"
                        intent = None
                        if is_user:
                            for part in parts:
                                intent = logs.clean_intent(part)
                                if intent:
                                    break
                        kind = "prompt" if intent else "activity"
                        yield ActivityItem(dt, kind, "claude-code" if name in ("claude", "claude-code") else name, session_id, cwd, intent)
                    except (ValueError, TypeError, AttributeError):
                        continue
        except OSError:
            continue
