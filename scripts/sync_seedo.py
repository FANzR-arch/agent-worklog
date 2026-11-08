#!/usr/bin/env python3
"""Send timestamp/project metadata to Seedo over authenticated loopback HTTP."""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from activity import iter_activity

REDACTIONS = [
    r"sk-[A-Za-z0-9_-]{16,}", r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}",
    r"AKIA[0-9A-Z]{16}", r"xox[abpr]-[A-Za-z0-9-]{10,}",
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}", r"[A-Fa-f0-9]{32,}",
]
def sanitize_title(text):
    for pattern in REDACTIONS:
        text = re.sub(pattern, "[已隐藏]", text)
    return text.replace("\r", " ").replace("\n", " ")[:80]

class Unavailable(Exception):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def request(discovery, method, endpoint, body=None, timeout=5):
    base = urllib.parse.urlsplit(discovery["base_url"])
    if base.scheme != "http" or base.hostname not in ("127.0.0.1", "localhost") or base.username or base.password or base.path not in ("", "/") or base.query or base.fragment:
        raise ValueError("Seedo 接口仅允许本机 HTTP 地址。")
    token = Path(discovery["token_file"]).read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[a-fA-F0-9]{64}", token):
        raise ValueError("Seedo 令牌格式无效。")
    req = urllib.request.Request(discovery["base_url"].rstrip("/") + endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "User-Agent": "agent-worklog-sync/1"}, method=method)
    # Ignore proxy environment variables for local credentials.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=timeout) as response:
            value = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 403:
            raise Unavailable("请在 Seedo 设置 → 本地 Agent 打开 Agent 工作记录。") from None
        raise ValueError("Seedo 请求失败（HTTP %s）。" % error.code) from None
    except urllib.error.URLError:
        raise Unavailable("Seedo 未运行，请启动 Seedo 并打开 Agent 工作记录。") from None
    if not value.get("ok"):
        raise ValueError("Seedo 返回错误。")
    return value["data"]

def to_events(items, capture="title", heartbeat_ms=30_000, since_ms=None):
    seen_sessions = set()
    titles = set()
    first_titles = {}
    last_heartbeat = {}
    events = []
    for item in sorted(items, key=lambda item: (item.local_dt, item.agent, item.session_id)):
        session = (item.agent, item.session_id)
        ts = int(item.local_dt.timestamp() * 1000)
        in_window = since_ms is None or ts >= since_ms
        current = []
        def event(kind):
            raw = "%s|%s|%s|%s" % (item.agent, item.session_id, kind, ts)
            value = {"event_id": hashlib.sha256(raw.encode()).hexdigest()[:32], "agent": item.agent,
                     "session_id": item.session_id, "event": kind, "ts": ts, "source": "worklog-sync"}
            if item.cwd:
                value["cwd"] = item.cwd
            return value
        if session not in seen_sessions:
            current.append(event("session_start"))
            seen_sessions.add(session)
        if item.kind == "prompt":
            value = event("prompt")
            if item.text and session not in first_titles:
                first_titles[session] = sanitize_title(item.text)
            if capture == "title" and in_window and session not in titles and session in first_titles:
                value["title"] = first_titles[session]
                titles.add(session)
            current.append(value)
        elif item.kind == "activity" and ts - last_heartbeat.get(session, -10**18) >= heartbeat_ms:
            current.append(event("heartbeat"))
            last_heartbeat[session] = ts
        if in_window:
            events.extend(current)
    # Duplicated log lines or duplicate archived files should not inflate dry-run counts.
    return list({event["event_id"]: event for event in events}.values())

def event_batches(events):
    """Respect both the API's event count and UTF-8 request body limits."""
    batch = []
    size = 2  # JSON array brackets.
    for event in events:
        encoded_size = len(json.dumps(event, ensure_ascii=False).encode("utf-8"))
        if encoded_size + 2 > 256 * 1024:
            raise ValueError("单条同步事件超过请求大小上限。")
        addition = encoded_size + (2 if batch else 0)
        if batch and (len(batch) == 100 or size + addition > 256 * 1024):
            yield batch
            batch = []
            size = 2
            addition = encoded_size
        batch.append(event)
        size += addition
    if batch:
        yield batch

def sync(args):
    discovery_path = Path(os.environ.get("SEEDO_DISCOVERY_FILE") or str(Path(os.environ.get("APPDATA", str(Path.home() / "AppData/Roaming"))) / "com.seedo.desktop/agent_api.json"))
    if not discovery_path.exists():
        raise Unavailable("未找到 Seedo，请在 Seedo 设置 → 本地 Agent 打开 Agent 工作记录。")
    discovery = json.loads(discovery_path.read_text(encoding="utf-8"))
    status = request(discovery, "GET", "/api/v1/status")
    if not status.get("agentlog_enabled"):
        raise Unavailable("请在 Seedo 设置 → 本地 Agent 打开 Agent 工作记录。")
    state_path = Path(os.environ.get("SEEDO_SYNC_STATE_FILE") or str(Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Seedo/agentlog/worklog_sync_state.json"))
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            state = {}
    except (OSError, ValueError):
        state = {}
    now = datetime.now().astimezone()
    events = []
    agents = [name.strip().lower() for name in args.agents.split(",")]
    if any(name not in ("claude", "codex", "grok") for name in agents):
        raise ValueError("Agent 必须为 claude、codex 或 grok。")
    next_state = dict(state)
    for agent in agents:
        days = 90 if args.full else (args.since_days if args.since_days is not None else 30)
        since = now - timedelta(days=days)
        if not args.full and args.since_days is None and isinstance(state.get(agent), (int, float)):
            since = max(now - timedelta(days=90), datetime.fromtimestamp(state[agent]/1000).astimezone() - timedelta(hours=2))
        # Reconstruct thinning from the session history before clipping the window.
        # Otherwise its first retained line shifts heartbeat IDs on every overlap scan.
        current = iter_activity(agent, since, include_history=True)
        events.extend(to_events(current, status.get("agentlog_capture", "metadata"),
                                status.get("agentlog_heartbeat_ms", 30_000),
                                since_ms=int(since.timestamp() * 1000)))
        next_state[agent] = int(now.timestamp() * 1000)
    totals = {"accepted": 0, "duplicates": 0, "skipped": 0}
    if not args.dry_run:
        for batch in event_batches(events):
            result = request(discovery, "POST", "/api/v1/agent/events", batch)
            if result.get("rejected"):
                raise ValueError("Seedo 拒绝了部分事件，未推进同步状态。")
            for key in totals:
                totals[key] += result.get(key, 0)
        state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="worklog-sync-", dir=state_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump(next_state, output)
            os.replace(temporary, state_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    per_agent = {agent: {"sessions": len({e["session_id"] for e in events if e["agent"] == agent}), "events": sum(e["agent"] == agent for e in events)} for agent in sorted({e["agent"] for e in events})}
    result = {"events": len(events), "agents": per_agent, **totals, "grok_note": "Grok 仅会话，无法计算时长"}
    if args.dry_run:
        result["samples"] = events[:5]
    return result

def main(argv=None):
    parser = argparse.ArgumentParser(description="同步本机 Agent 工作时间到 Seedo")
    parser.add_argument("--since-days", type=int)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--agents", default="claude,codex,grok")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.since_days is not None and not 1 <= args.since_days <= 90:
        parser.error("--since-days 必须在 1–90 之间")
    try:
        result = sync(args)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        elif not args.quiet or args.dry_run:
            print("已同步到 Seedo，事件 {events}，新增 {accepted}，重复 {duplicates}，跳过 {skipped}。".format(**result))
            print(json.dumps(result, ensure_ascii=False))
        return 0
    except Unavailable as error:
        if not args.quiet:
            print(str(error), file=sys.stderr)
        return 2
    except Exception:
        # Do not print raw exceptions, which can contain request headers or log content.
        print("Seedo 同步失败，请检查本地接口、令牌文件和同步路径。", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
