#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
agent-worklog · 跨-Agent 对话日志采集器（可移植 / 可分享）

全量扫描本机各命令行 AI Agent 的对话记录，抽取真实用户意图，
按 日 / 周 / 月 分桶，导出 Markdown + JSON + CSV，供 Agent 写成工作记录表。

设计原则（保证分享出去在别人机器上能跑）：
  - 用家目录与标准环境变量自动探测，不硬编码任何用户名/绝对路径
  - 自动使用系统本地时区，不硬编码时区偏移
  - 只读本地日志文件，不联网，不改原始日志
  - 默认脱敏：密钥、邮箱、路径里的电脑用户名（--no-redact 关闭）
  - 找不到某个 Agent 就跳过并报告，不报错

已支持：Claude Code、Codex、Gemini CLI、Grok
仅检测不解析：Antigravity(.pb 二进制)、Cursor(SQLite)、Qwen 等 —— 会在报告里列出

用法：
  python collect_agent_logs.py --list-agents                 # 只探测，不采集
  python collect_agent_logs.py --granularity week            # 近 4 周，按周
  python collect_agent_logs.py --granularity day   --since 7  --out out
  python collect_agent_logs.py --granularity month --since 90 --out out
"""
import argparse, getpass, glob, json, os, re, sys, unicodedata, urllib.parse
from datetime import datetime, timezone, timedelta
from collections import Counter, defaultdict

HOME = os.environ.get("AGENT_WORKLOG_HOME") or os.path.expanduser("~")
VERSION = "1.2.0"
LOCAL_TZ = None   # None = 系统本地时区；测试里固定成某个时区

# ---------------------------------------------------------------- 时间工具（本地时区）
def to_local(dt_utc_or_naive):
    """把 aware(UTC) 或 naive 时间统一转成本地 aware 时间。"""
    if dt_utc_or_naive.tzinfo is None:
        dt_utc_or_naive = dt_utc_or_naive.replace(tzinfo=timezone.utc)
    return dt_utc_or_naive.astimezone(LOCAL_TZ)

def _now():
    return datetime.now(timezone.utc).astimezone(LOCAL_TZ)

def _from_ts(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).astimezone(LOCAL_TZ)

def parse_iso(s):
    try:
        return to_local(datetime.fromisoformat(str(s).replace("Z", "+00:00")))
    except Exception:
        return None

def parse_ms(ms):
    try:
        return _from_ts(int(ms) / 1000)
    except Exception:
        return None

def period_key(dt, granularity):
    """返回 (排序键, 显示标签)。"""
    if granularity == "day":
        k = dt.strftime("%Y-%m-%d");  return k, k
    if granularity == "week":
        iso = dt.isocalendar()
        monday = dt - timedelta(days=dt.weekday())
        sunday = monday + timedelta(days=6)
        return f"{iso[0]}-W{iso[1]:02d}", f"{iso[0]}-W{iso[1]:02d} ({monday:%m-%d}~{sunday:%m-%d})"
    if granularity == "month":
        k = dt.strftime("%Y-%m");  return k, k
    raise ValueError(granularity)

# ---------------------------------------------------------------- 噪音过滤
BAD_PREFIX = ("<", "#", "base directory for this skill", "continue from where",
              "your tool call", "could not attach", "[request interrupted",
              "caveat:", "contents of", "the following", "you are ",
              "do you have an image", "use your image generation",
              "this session is being continued")
def clean_intent(text, cap=200, redact=True):
    if not isinstance(text, str):
        return None
    t = text.split("<system-reminder>")[0].strip()
    t = re.sub(r"<environment_context>.*?</environment_context>", "", t, flags=re.S).strip()
    if not t:
        return None
    if t.lower().startswith(BAD_PREFIX):
        return None
    if t.startswith("[") and t.endswith("]") and len(t) < 60:
        return None
    t = " ".join(t.split())
    if len(t) < 4:
        return None
    return (redact_text(t) if redact else t)[:cap]   # 先脱敏再截断，避免截断处留下半截密钥

# ---------------------------------------------------------------- 脱敏（默认开启）
SECRET_MASK, EMAIL_MASK, USER_MASK = "[密钥已隐藏]", "[邮箱已隐藏]", "[用户名]"

_SECRET_RES = [re.compile(p) for p in (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)",
    r"\bsk-[A-Za-z0-9_-]{16,}",                        # OpenAI / Anthropic（sk-ant-…）等
    r"\bxai-[A-Za-z0-9_-]{20,}",                       # xAI
    r"\bgh[pousr]_[A-Za-z0-9]{20,}", r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bglpat-[A-Za-z0-9_-]{20,}",                     # GitLab
    r"\bAKIA[0-9A-Z]{16}\b",                           # AWS
    r"\bAIza[0-9A-Za-z_-]{35}",                        # Google
    r"\bxox[abprs]-[A-Za-z0-9-]{10,}",                 # Slack
    r"\bhf_[A-Za-z0-9]{30,}",                          # Hugging Face
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}(?:\.[A-Za-z0-9_-]+)?",  # JWT
    r"[A-Fa-f0-9]{32,}",                               # 32 位以上十六进制（令牌；完整提交哈希也会遮）
)]
_BEARER_RE = re.compile(r"(?i)(\bBearer\s+)[A-Za-z0-9._~+/=-]{16,}")
_KV_RE = re.compile(r"""(?i)(\b(?:api[_-]?key|apikey|secret[_-]?key|client[_-]?secret|access[_-]?token"""
                    r"""|auth[_-]?token|refresh[_-]?token|token|password|passwd|pwd)\b["']?\s*[:=]\s*["']?)"""
                    r"""([^\s"',;&，。；、）)\]}\u4e00-\u9fff]{6,})""")
# 邮箱；icon@2x.png 这类图片文件名不算
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
                       r"\.(?!(?:png|jpe?g|gif|webp|svg|avif|ico|bmp|tiff?|mp4|mov|pdf)(?![A-Za-z0-9]))"
                       r"[A-Za-z]{2,}(?![A-Za-z0-9-])")
# 路径里的用户名：C:\Users\<名字>、C:/Users/<名字>、/Users/<名字>、/home/<名字>、/mnt/c/Users/<名字>
_USERS_PREFIX = r"(?:[A-Za-z]:[\\/]+[Uu]sers[\\/]+|(?<![\w.])(?:/mnt/[a-z])?/(?:Users|home)/+)"
_USER_PATH_RE = re.compile("(" + _USERS_PREFIX + ")" + "(?!" + re.escape(USER_MASK) + ")"
                           + r"(?!(?:Public|Default|Shared)\b)"
                           + r"""(?:[^\\/\s"'<>|:*?`]+(?: [^\\/\s"'<>|:*?`]+){1,2}(?=[\\/])|[^\\/\s"'<>|:*?`]+)""")
_HOME_DIR_RE = re.compile(r"^(?:(?:[A-Za-z]:)?[\\/]+[Uu]sers[\\/]+|(?:/mnt/[a-z])?/(?:Users|home)/+)[^\\/]+[\\/]*$|^/root/?$")

def _known_user_names():
    """本机登录名，用来遮住带空格的用户名（C:\\Users\\Jane Doe）和 Claude 的目录名（C--Users-Jane-Doe-…）。"""
    cands = [os.environ.get("USERNAME"), os.environ.get("USER"),
             os.path.basename(os.path.expanduser("~").rstrip("\\/"))]
    try:
        cands.append(getpass.getuser())
    except Exception:
        pass
    return sorted({c.strip() for c in cands if c and len(c.strip()) >= 2}, key=len, reverse=True)

KNOWN_USERS = _known_user_names()

def _mask_user(m):
    return m.group(1) + USER_MASK

def redact_text(text, users=None):
    """遮住密钥、邮箱和路径里的电脑用户名。users 默认取本机登录名。"""
    if not isinstance(text, str) or not text:
        return text
    for rx in _SECRET_RES:
        text = rx.sub(SECRET_MASK, text)
    text = _BEARER_RE.sub(lambda m: m.group(1) + SECRET_MASK, text)
    text = _KV_RE.sub(lambda m: m.group(1) + SECRET_MASK, text)
    text = _EMAIL_RE.sub(EMAIL_MASK, text)
    for name in (KNOWN_USERS if users is None else users):
        text = re.sub("(?i)(" + _USERS_PREFIX + ")" + re.escape(name) + r"(?![A-Za-z0-9_.-])", _mask_user, text)
        slug = re.sub(r"[^A-Za-z0-9]", "-", name)   # Claude 项目目录名：非字母数字都换成 -
        text = re.sub(r"(?i)((?:\b[A-Za-z]-|(?<![\w.-]))-(?:Users|home)-)" + re.escape(slug) + r"(?![A-Za-z0-9])",
                      _mask_user, text)
    return _USER_PATH_RE.sub(_mask_user, text)

# 工具/临时目录名，不当作"项目"统计（通用，非个人特定）
PROJECT_DENY = {"scratchpad", "tmp", "temp", "out", "dist", "build",
                "node_modules", "agent-worklog"}
def basename(p):
    """日志可能来自别的操作系统；Linux 上 os.path.basename 拆不开 Windows 路径，这里两种分隔符都认。"""
    if not p:
        return None
    value = str(p).rstrip("\\/")
    return re.split(r"[\\/]", value)[-1] if value else None

def norm_project(p):
    b = basename(p)
    if not b:
        return None
    low = b.lower()
    if low in PROJECT_DENY or low.startswith(("_tmp", "tmp-", ".")):
        return None
    return b

def project_label(path, redact=True):
    """项目名 = 工作目录最后一级。脱敏时家目录本身记成 ~（否则最后一级就是用户名）。"""
    if not path:
        return None
    if redact and _HOME_DIR_RE.match(str(path).strip()):
        return "~"
    name = norm_project(path)
    return redact_text(name) if (redact and name) else name

def _cutoff(since_dt):
    """预筛下界：比窗口再早 1 天，避免时区边界误删。"""
    return None if since_dt is None else (since_dt - timedelta(days=1))

def _older_than(path, cut):
    """文件最后修改时间早于下界 → 内容全在窗口外。"""
    if cut is None:
        return False
    try:
        return _from_ts(os.path.getmtime(path)) < cut
    except OSError:
        return False

def _jsonl(path, want=None):
    """逐行读 JSONL；坏行、坏编码只跳过那一行，不丢整个文件。
    want(原始字节行) 返回 False 的行直接跳过、不解析——日志动辄几 GB，大部分是助手回复和工具输出。"""
    try:
        with open(path, "rb") as fh:
            for raw in fh:
                if want is not None and not want(raw):
                    continue
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    yield d
    except OSError:
        return

def _claude_prompt_line(raw):
    """Claude 的工具返回也记成 type=user，体积占日志大头；带这两个键的整行跳过不解析。
    用户正文里就算写了这两个词，JSON 里是转义过的（\\"tool_use_id\\"），不会误跳。"""
    return b'"user"' in raw and b'"toolUseResult"' not in raw and b'"tool_use_id"' not in raw

def _texts(content):
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str)]
    return []

def _first_text(content):
    """取第一段真实输入；前面是系统提示、环境信息时跳过它们。"""
    texts = _texts(content)
    for t in texts:
        if clean_intent(t, redact=False):
            return t
    return texts[0] if texts else None

# ---------------------------------------------------------------- 各 Agent adapter
# 每个 adapter 是生成器，yield (local_dt, 工作目录或项目名, session_id, raw_text)
# since_dt 仅用于文件级快速预筛（可选），逐条日期仍由 collect() 精确过滤。

def claude_log_files():
    return glob.glob(os.path.join(HOME, ".claude", "projects", "*", "*.jsonl"))

def adapter_claude(since_dt=None):
    cut = _cutoff(since_dt)
    for f in claude_log_files():
        if _older_than(f, cut):
            continue
        slug = basename(os.path.dirname(f))
        sid = os.path.splitext(os.path.basename(f))[0][:8]
        for d in _jsonl(f, _claude_prompt_line):
            # 子 agent（sidechain）的提问是 Claude 自己写的；isMeta 是系统注入
            if d.get("type") != "user" or d.get("isSidechain") or d.get("isMeta"):
                continue
            dt = parse_iso(d.get("timestamp"))
            if dt is None:
                continue
            msg = d.get("message")
            txt = _first_text(msg.get("content")) if isinstance(msg, dict) else None
            cwd = d.get("cwd") if isinstance(d.get("cwd"), str) else None
            yield dt, cwd or slug, sid, txt

def _codex_fname_dt(path):
    m = re.search(r"(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})-(\d{2})", os.path.basename(path))
    return parse_iso(f"{m.group(1)}T{m.group(2)}:{m.group(3)}:{m.group(4)}+00:00") if m else None

def codex_log_files():
    """Use one source directory for the ledger, discovery and activity stream."""
    root = os.path.join(HOME, ".codex")
    if not os.environ.get("AGENT_WORKLOG_HOME"):
        root = os.environ.get("CODEX_HOME") or root
    files = glob.glob(os.path.join(root, "sessions", "**", "*.jsonl"), recursive=True)
    files += glob.glob(os.path.join(root, "archived_sessions", "**", "*.jsonl"), recursive=True)
    return files

def _codex_cwd(payload):
    if isinstance(payload.get("cwd"), str):
        return payload["cwd"]
    for t in _texts(payload.get("content")):
        m = re.search(r"<cwd>(.*?)</cwd>", t, flags=re.S)
        if m:
            return m.group(1).strip()
    return None

def adapter_codex(since_dt=None):
    cut = _cutoff(since_dt)
    for f in codex_log_files():
        if cut is not None:
            fdt = _codex_fname_dt(f)
            if fdt is not None and fdt < cut and _older_than(f, cut):
                continue
        sid = os.path.basename(f)[:40]
        state = {"cwd": None}
        # 工作目录找到之前每行都看；之后只看用户消息
        want = lambda raw: b'"user"' in raw or (state["cwd"] is None and b"cwd" in raw)
        for d in _jsonl(f, want):
            payload = d.get("payload") if isinstance(d.get("payload"), dict) else d
            if state["cwd"] is None:
                state["cwd"] = _codex_cwd(payload)
            if (payload.get("role") or d.get("role")) != "user":
                continue
            dt = parse_iso(d.get("timestamp") or payload.get("timestamp"))
            if dt is None:
                continue
            yield dt, state["cwd"], sid, _first_text(payload.get("content"))

def gemini_chat_files():
    base = os.path.join(HOME, ".gemini", "tmp", "*", "chats")
    return glob.glob(os.path.join(base, "session-*.jsonl")) + glob.glob(os.path.join(base, "session-*.json"))

def _gemini_project(chat_file):
    """项目目录下的 .project_root 记着工作目录；旧版本目录名是哈希，认不出就留空。"""
    proj_dir = os.path.dirname(os.path.dirname(chat_file))
    try:
        with open(os.path.join(proj_dir, ".project_root"), encoding="utf-8", errors="replace") as fh:
            root = fh.read().strip()
        if root:
            return root
    except OSError:
        pass
    name = os.path.basename(proj_dir)
    return None if re.fullmatch(r"[0-9a-fA-F]{64}", name) else name

def _gemini_records(path):
    """新版 session-*.jsonl 每行一条；旧版 session-*.json 是 {messages: [...]}。"""
    if path.endswith(".jsonl"):
        yield from _jsonl(path)
        return
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return
    msgs = d.get("messages") if isinstance(d, dict) else d
    for m in msgs if isinstance(msgs, list) else []:
        if isinstance(m, dict):
            yield m

def adapter_gemini(since_dt=None):
    cut = _cutoff(since_dt)
    for f in gemini_chat_files():
        if _older_than(f, cut):
            continue
        proj = _gemini_project(f)
        sid = os.path.splitext(os.path.basename(f))[0][:40]
        seen = set()
        for d in _gemini_records(f):
            if d.get("type") != "user":
                continue
            mid = d.get("id")
            if isinstance(mid, str):
                if mid in seen:
                    continue
                seen.add(mid)
            dt = parse_iso(d.get("timestamp"))
            if dt is None:
                continue
            yield dt, proj, sid, _first_text(d.get("content"))

def _uuid7_ms(u):
    try:
        return _from_ts(int(u.replace("-", "")[:12], 16) / 1000)
    except Exception:
        return None

def grok_log_files():
    return glob.glob(os.path.join(HOME, ".grok", "sessions", "*", "*", "chat_history.jsonl"))

def adapter_grok(since_dt=None):
    cut = _cutoff(since_dt)
    for f in grok_log_files():
        parts = f.replace("\\", "/").split("/")
        proj = urllib.parse.unquote(parts[-3]); uid = parts[-2]
        dt = _uuid7_ms(uid)
        if dt is None:
            try: dt = _from_ts(os.path.getmtime(f))
            except Exception: continue
        if cut is not None and dt < cut:           # 会话开始早于窗口 → 跳过
            continue
        for d in _jsonl(f):
            if (d.get("type") or d.get("role")) != "user":
                continue
            cont = d.get("content")
            if isinstance(cont, list):
                cont = " ".join(b.get("text", "") for b in cont if isinstance(b, dict))
            yield dt, proj, uid[:8], cont

ADAPTERS = {"Claude": adapter_claude, "Codex": adapter_codex, "Gemini": adapter_gemini, "Grok": adapter_grok}
AGENT_NAMES = {"Claude": "Claude Code", "Codex": "Codex", "Gemini": "Gemini CLI", "Grok": "Grok"}

def iter_activity(agent, since_dt=None):
    """Timestamp stream for Seedo, independent of ledger output formatting."""
    from activity import iter_activity as stream
    yield from stream(agent, since_dt)

# 仅检测、暂不解析的 Agent（报告用）
DETECT_ONLY = {
    "Antigravity": (os.path.join(HOME, ".gemini", "antigravity", "conversations"), "protobuf(.pb) 二进制"),
    "Cursor": (os.path.join(HOME, ".cursor"), "对话在 SQLite(state.vscdb)"),
    "Qwen":   (os.path.join(HOME, ".qwen"), "格式未验证"),
    "Continue": (os.path.join(HOME, ".continue"), "格式未验证"),
    "Aider":  (os.path.join(HOME, ".aider-desk"), "格式未验证"),
}

def _session_counts():
    """秒级：数会话文件数量，不解析内容。"""
    return {
        "Claude": len(claude_log_files()),
        "Codex": len(codex_log_files()),
        "Gemini": len(gemini_chat_files()),
        "Grok": len(grok_log_files()),
    }

def detect():
    counts = _session_counts()
    found = [(n, counts[n]) for n in ADAPTERS if counts.get(n)]
    missing = [(n, 0) for n in ADAPTERS if not counts.get(n)]
    detect_only = [(name, note) for name, (path, note) in DETECT_ONLY.items() if os.path.exists(path)]
    return found, missing, detect_only

# ---------------------------------------------------------------- 采集主流程
def _new_source():
    return {"intents": [], "_intent_times": {}, "sessions": set(), "projects": set(), "count": 0,
            "project_counts": Counter()}

def default_window(granularity, now=None):
    """不写 --since 时按自然周期对齐：近 7 天 / 本周 + 前 3 周 / 本月 + 前 2 个月，从第一天 0 点算起。"""
    today = (now or _now()).replace(hour=0, minute=0, second=0, microsecond=0)
    if granularity == "day":
        start, desc = today - timedelta(days=6), "近 7 天"
    elif granularity == "week":
        start, desc = today - timedelta(days=today.weekday() + 21), "近 4 周"
    else:
        y, m = today.year, today.month - 2
        if m < 1:
            y, m = y - 1, m + 12
        start, desc = today.replace(year=y, month=m, day=1), "近 3 个月"
    return start, f"{desc}（{start:%m-%d} 起）"

def collect(granularity, since_days, max_intents, project_kw=None, redact=True, since_dt=None):
    """count = 真实提问数（工具返回、系统注入、子 agent 提问不算）。窗口：since_dt 优先，否则近 since_days 天。"""
    since = since_dt or (_now() - timedelta(days=since_days))
    kw = project_kw.lower() if project_kw else None
    buckets = defaultdict(lambda: {"label": "", "src": defaultdict(_new_source)})
    for src, fn in ADAPTERS.items():
        for dt, proj, sid, raw in fn(since_dt=since):
            if dt < since:
                continue
            if kw and kw not in str(basename(proj) or "").lower():
                continue
            key, label = period_key(dt, granularity)
            b = buckets[key]; b["label"] = label
            s = b["src"][src]
            if sid: s["sessions"].add(sid)
            name = project_label(proj, redact)
            if name: s["projects"].add(name)
            c = clean_intent(raw, redact=redact)
            if not c:
                continue
            s["count"] += 1
            if name: s["project_counts"][name] += 1
            previous = s["_intent_times"].get(c)
            if previous is None or dt > previous:
                s["_intent_times"][c] = dt
    # 每期每源保留最新 max_intents 条，新的在前
    for b in buckets.values():
        for s in b["src"].values():
            rows = sorted(s.pop("_intent_times").items(), key=lambda item: item[1], reverse=True)
            s["intents"] = [intent for intent, _ in rows[:max_intents]]
    return buckets

def aggregate_totals(buckets):
    """各源在整个窗口里的 (去重会话数, 提问数)；跨期的同一会话只算一次。"""
    totals = defaultdict(lambda: [set(), 0])
    for b in buckets.values():
        for src, s in b["src"].items():
            totals[src][0].update(s["sessions"])
            totals[src][1] += s["count"]
    return {src: (len(v[0]), v[1]) for src, v in totals.items()}

def _active(s):
    return s is not None and bool(s["count"] or s["sessions"])

def to_json(buckets):
    out = {}
    for k in sorted(buckets, reverse=True):
        b = buckets[k]; out[k] = {"label": b["label"], "sources": {}}
        for src in ADAPTERS:
            s = b["src"].get(src)
            if not _active(s):
                continue
            out[k]["sources"][src] = {
                "sessions": len(s["sessions"]), "user_msgs": s["count"],
                "projects": sorted(p for p in s["projects"] if p), "intents": s["intents"]}
    return out

def to_csv(buckets, path):
    """汇总表：每期×每源一行。utf-8-sig(BOM) 保证 Excel/飞书直接打开中文不乱码。"""
    import csv
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["期间", "时间段", "Agent", "会话数", "提问数", "项目"])
        for k in sorted(buckets, reverse=True):
            b = buckets[k]
            for src in ADAPTERS:
                s = b["src"].get(src)
                if not _active(s):
                    continue
                w.writerow([k, b["label"], AGENT_NAMES[src], len(s["sessions"]), s["count"],
                            "; ".join(sorted(p for p in s["projects"] if p))])

def to_md(buckets, granularity, redact=True):
    gl = {"day": "日", "week": "周", "month": "月"}[granularity]
    note = ("> 已脱敏：密钥、邮箱、路径里的电脑用户名已遮住（--no-redact 关闭）。" if redact
            else "> 未脱敏（--no-redact）：含原始内容，发给别人前先自己过一遍。")
    lines = [f"# 工作意图原料（按{gl}，本地时区，{_now():%Y-%m-%d %H:%M} 生成）",
             "", "> 供 Agent 据此写工作记录表。每条为过滤后的真实用户意图。", note, ""]
    for k in sorted(buckets, reverse=True):
        b = buckets[k]
        lines.append(f"\n## {b['label']}")
        for src in ADAPTERS:
            s = b["src"].get(src)
            if not _active(s):
                continue
            projs = ", ".join(sorted(p for p in s["projects"] if p)) or "—"
            lines.append(f"\n### {AGENT_NAMES[src]} — {len(s['sessions'])}会话 / {s['count']}提问 / 项目: {projs}")
            for it in s["intents"]:
                lines.append(f"- {it}")
    return "\n".join(lines)

# ---------------------------------------------------------------- 终端显示
def _width(s):
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)

def _pad(s, w, right=False):
    gap = " " * max(0, w - _width(s))
    return gap + s if right else s + gap

def _clip(s, w):
    if _width(s) <= w:
        return s
    out = ""
    for ch in s:
        if _width(out + ch) > w - 3:
            break
        out += ch
    return out + "..."

def print_agents(found, missing, detect_only):
    rows = [("✓", AGENT_NAMES[n], f"{c} 个会话") for n, c in found]
    rows += [("-", AGENT_NAMES[n], "没找到") for n, _ in missing]
    rows += [("!", n, f"找到了，暂不支持（{note}）") for n, note in detect_only]
    name_w = max(_width(r[1]) for r in rows)
    print("本机 Agent 日志（只读，不联网）")
    for mark, name, info in rows:
        print(f"  {mark} {_pad(name, name_w)}   {info}")

def print_summary(buckets, granularity, window, redact, project_kw, detect_only, outputs, out_dir):
    word, col = {"day": ("按日", "日期"), "week": ("按周", "周"), "month": ("按月", "月份")}[granularity]
    head = f"{word} · {window} · " + ("已脱敏：密钥、邮箱、电脑用户名" if redact else "未脱敏（--no-redact）")
    if project_kw:
        head += f" · 只看项目含「{project_kw}」"
    print(head)
    rows, all_sessions = [], set()
    for k in sorted(buckets, reverse=True):
        b = buckets[k]; sessions, prompts, projects = set(), 0, Counter()
        for src, s in b["src"].items():
            ids = {(src, sid) for sid in s["sessions"]}
            sessions |= ids; prompts += s["count"]; projects.update(s["project_counts"])
        all_sessions |= sessions
        top = ", ".join(p for p, _ in projects.most_common(3)) or "—"
        rows.append((b["label"], str(len(sessions)), str(prompts), top))
    if not rows:
        print("\n  这段时间没有找到记录。")
    else:
        total = ("合计", str(len(all_sessions)), str(sum(int(r[2]) for r in rows)), "")
        header = (col, "会话", "提问", "主要项目")
        w0 = max(_width(r[0]) for r in rows + [total, header])
        w1 = max(_width(r[1]) for r in rows + [total, header])
        w2 = max(_width(r[2]) for r in rows + [total, header])
        def line(r):
            return f"  {_pad(r[0], w0)}  {_pad(r[1], w1, True)}  {_pad(r[2], w2, True)}  {_clip(r[3], 40)}".rstrip()
        print()
        print(line(header))
        for r in rows:
            print(line(r))
        print(line(total))
        print()
        totals = aggregate_totals(buckets)
        agents = [(AGENT_NAMES[src], f"{totals[src][0]} 会话", f"{totals[src][1]} 提问")
                  for src in ADAPTERS if src in totals]
        aw = [max(_width(r[i]) for r in agents) for i in range(3)]
        for r in agents:
            print(f"  {_pad(r[0], aw[0])}  {_pad(r[1], aw[1], True)}  {_pad(r[2], aw[2], True)}")
    if detect_only:
        print("  暂不支持：" + "、".join(n for n, _ in detect_only))
    print(f"\n输出 {len(outputs)} 个文件 → {out_dir}")
    name_w = max(_width(os.path.basename(p)) for p, _ in outputs)
    for p, desc in outputs:
        print(f"  {_pad(os.path.basename(p), name_w)}   {desc}")

# ---------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(description="跨-Agent 对话日志采集器")
    ap.add_argument("--version", action="version", version=f"agent-worklog {VERSION}")
    ap.add_argument("--granularity", choices=["day", "week", "month"], default="day")
    ap.add_argument("--since", type=int, default=None,
                    help="回溯天数（不写时：day=近 7 天，week=本周+前 3 周，month=本月+前 2 个月）")
    ap.add_argument("--out", default=".", help="输出目录")
    ap.add_argument("--max-intents", type=int, default=60, help="每期每源最多保留意图数")
    ap.add_argument("--project", default=None, help="只统计项目名含此关键词的记录（不区分大小写）")
    ap.add_argument("--no-csv", action="store_true", help="不导出 CSV 汇总表（默认导出）")
    ap.add_argument("--csv", action="store_true", help=argparse.SUPPRESS)   # 旧写法，CSV 已默认导出
    ap.add_argument("--no-redact", action="store_true",
                    help="关闭脱敏（默认遮住密钥、邮箱、路径里的电脑用户名）")
    ap.add_argument("--list-agents", action="store_true", help="只探测各 Agent，不采集")
    args = ap.parse_args(argv)
    if args.since is not None and args.since < 1:
        ap.error("--since 必须是正整数（天数）")
    if args.max_intents < 0:
        ap.error("--max-intents 不能是负数")
    try: sys.stdout.reconfigure(encoding="utf-8")   # Windows 控制台中文安全
    except Exception: pass

    found, missing, detect_only = detect()
    if args.list_agents:
        print_agents(found, missing, detect_only)
        return

    redact = not args.no_redact
    if args.since is not None:
        since_dt, window = _now() - timedelta(days=args.since), f"近 {args.since} 天"
    else:
        since_dt, window = default_window(args.granularity)
    buckets = collect(args.granularity, None, args.max_intents, project_kw=args.project, redact=redact, since_dt=since_dt)

    os.makedirs(args.out, exist_ok=True)
    report = {"day": "日报", "week": "周报", "month": "月报"}[args.granularity]
    base = os.path.join(args.out, f"worklog-intents.{args.granularity}")
    with open(base + ".md", "w", encoding="utf-8") as fh:
        fh.write(to_md(buckets, args.granularity, redact))
    with open(base + ".json", "w", encoding="utf-8") as fh:
        json.dump(to_json(buckets), fh, ensure_ascii=False, indent=1)
    outputs = [(base + ".md", f"可读原料，交给 Agent 写{report}"), (base + ".json", "同一份数据，JSON 格式")]
    if not args.no_csv:
        csv_path = os.path.join(args.out, f"worklog-summary.{args.granularity}.csv")
        to_csv(buckets, csv_path)
        outputs.append((csv_path, "汇总表，Excel / 飞书直接打开"))
    print_summary(buckets, args.granularity, window, redact, args.project, detect_only, outputs, args.out)

if __name__ == "__main__":
    main()
