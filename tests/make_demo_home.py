#!/usr/bin/env python3
"""生成一份合成的演示家目录（近 4 周的 Claude Code / Codex / Gemini CLI / Grok 日志），用于截图和录屏。

    python tests/make_demo_home.py demo-home
    AGENT_WORKLOG_HOME=demo-home python scripts/collect_agent_logs.py --list-agents
    AGENT_WORKLOG_HOME=demo-home python scripts/collect_agent_logs.py --granularity week --out out
    （PowerShell：$env:AGENT_WORKLOG_HOME="demo-home"）

全部是虚构内容；里面故意放了假密钥、假邮箱和 C:\\Users\\demo 路径，用来展示脱敏。
"""
import json, os, random, sys, uuid
from datetime import datetime, timedelta, timezone

PROJECTS = {
    "Blog": ["给博客首页加暗色模式", "把文章列表改成按标签筛选", "修复手机上代码块溢出", "写一篇 Python 入门文章的大纲"],
    "Seedo": ["设置页改成左右两栏", "加一个导出 CSV 的按钮", "排查启动慢的问题", "给同步状态加中文提示"],
    "Portfolio": ["作品集首页换成网格布局", "压缩首页图片体积", "加一个联系我表单"],
    "Notes": ["整理上周会议纪要", "把读书笔记按主题归档", "写周报草稿"],
    "Shop": ["商品详情页加尺码表", "修复购物车数量不刷新", "核对优惠券规则"],
}
SECRET_PROMPTS = [
    "用 sk-demo1234567890abcdefXYZ 测一下接口，结果发到 demo.user@example.com",
    r"读一下 C:\Users\demo\Desktop\需求.md 再开工",
]


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def write_jsonl(path, rows, mtime):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    os.utime(path, (mtime.timestamp(), mtime.timestamp()))


def prompts_for(rng, project, n):
    pool = PROJECTS[project]
    return [rng.choice(pool) for _ in range(n)]


def claude(home, rng, start, project, prompts):
    cwd = "C:\\Users\\demo\\Projects\\" + project
    rows, t = [], start
    for p in prompts:
        rows.append({"type": "user", "timestamp": iso(t), "cwd": cwd, "message": {"role": "user", "content": p}})
        t += timedelta(seconds=20)
        rows.append({"type": "assistant", "timestamp": iso(t), "cwd": cwd, "message": {"content": [{"type": "text", "text": "好的。"}]}})
        t += timedelta(seconds=30)
        rows.append({"type": "user", "timestamp": iso(t), "cwd": cwd, "toolUseResult": {"stdout": "ok"},
                     "message": {"content": [{"tool_use_id": "toolu_demo", "type": "tool_result", "content": "ok"}]}})
        t += timedelta(minutes=rng.randint(3, 15))
    slug = "C--Users-demo-Projects-" + project
    write_jsonl(os.path.join(home, ".claude", "projects", slug, str(uuid.UUID(int=rng.getrandbits(128))) + ".jsonl"), rows, t)


def codex(home, rng, start, project, prompts):
    cwd = "C:\\Users\\demo\\Projects\\" + project
    rows, t = [{"type": "session_meta", "timestamp": iso(start), "payload": {"cwd": cwd}}], start
    for p in prompts:
        rows.append({"type": "response_item", "timestamp": iso(t), "payload": {"role": "user", "content": [{"type": "input_text", "text": p}]}})
        t += timedelta(minutes=rng.randint(3, 12))
    name = "rollout-%s-%s.jsonl" % (start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S"), uuid.UUID(int=rng.getrandbits(128)))
    write_jsonl(os.path.join(home, ".codex", "sessions", start.strftime("%Y/%m/%d"), name), rows, t)


def gemini(home, rng, start, project, prompts):
    folder = os.path.join(home, ".gemini", "tmp", project.lower())
    os.makedirs(os.path.join(folder, "chats"), exist_ok=True)
    with open(os.path.join(folder, ".project_root"), "w", encoding="utf-8") as fh:
        fh.write("C:\\Users\\demo\\Projects\\" + project)
    rows, t = [{"sessionId": str(uuid.UUID(int=rng.getrandbits(128))), "startTime": iso(start), "kind": "main"}], start
    for i, p in enumerate(prompts):
        rows.append({"id": "m%d" % i, "timestamp": iso(t), "type": "user", "content": [{"text": p}]})
        t += timedelta(minutes=rng.randint(2, 8))
    name = "session-%s-%08x.jsonl" % (start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H-%M"), rng.getrandbits(32))
    write_jsonl(os.path.join(folder, "chats", name), rows, t)


def grok(home, rng, start, project, prompts):
    ms = "%012x" % int(start.timestamp() * 1000)
    uid = "%s-%s-7000-8000-%012x" % (ms[:8], ms[8:], rng.getrandbits(48))
    cwd = "C%3A%5CUsers%5Cdemo%5CProjects%5C" + project
    write_jsonl(os.path.join(home, ".grok", "sessions", cwd, uid, "chat_history.jsonl"),
                [{"role": "user", "content": p} for p in prompts], start)


def main(home, seed=7):
    try: sys.stdout.reconfigure(encoding="utf-8")
    except Exception: pass
    rng = random.Random(seed)
    now = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0)
    monday = now.replace(hour=9) - timedelta(days=now.weekday())
    plan = [(claude, 14, (2, 6)), (codex, 6, (1, 4)), (gemini, 3, (1, 3)), (grok, 3, (1, 2))]
    first = True
    for fn, sessions_per_week, (lo, hi) in plan:
        for week in range(4):                  # 本周 + 前 3 周，和默认窗口一致
            days = 7 if week else now.weekday() + 1
            for _ in range(rng.randint(max(1, sessions_per_week * days // 14), max(1, sessions_per_week * days // 7))):
                start = monday - timedelta(days=week * 7) + timedelta(days=rng.randrange(days), hours=rng.randint(0, 10))
                start = min(start, now - timedelta(hours=1))
                project = rng.choice(list(PROJECTS))
                prompts = prompts_for(rng, project, rng.randint(lo, hi))
                if first:                       # 一条带假密钥、假邮箱和用户路径的提问，展示脱敏
                    prompts = SECRET_PROMPTS + prompts
                    start = now - timedelta(hours=3)
                    first = False
                fn(home, rng, start, project, prompts)
    os.makedirs(os.path.join(home, ".gemini", "antigravity", "conversations"), exist_ok=True)
    print("合成演示数据已写到 " + home)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo-home")
