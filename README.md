# agent-worklog

[![tests](https://github.com/FANzR-arch/agent-worklog/actions/workflows/test.yml/badge.svg)](https://github.com/FANzR-arch/agent-worklog/actions/workflows/test.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB)](https://www.python.org/)
[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

命令行里的 AI Agent 用得越多，越难回答一个简单问题：

> 我这周到底推进了什么？

`agent-worklog` 扫描本机现存的 Claude Code、Codex、Gemini CLI 和 Grok 对话日志，提取真实用户提问，
按日、周或月整理成 Markdown / JSON / CSV 三个文件，再交给你选择的 Agent 写成日报、周报、月报。

- 采集不联网，不修改原始日志
- **默认脱敏**：密钥、邮箱、路径里的电脑用户名都会遮住
- 纯 Python 标准库，零依赖；整个仓库也能当 Skill 放进 Claude Code
- 自动探测常见日志位置与系统本地时区，换机器、换人即可用

## 它怎么工作

```text
本地 Agent 日志
    ↓ adapters
用户提问 + 时间 + 项目 + 会话
    ↓ 去噪 / 脱敏 / 去重 / 分桶
Markdown + JSON + CSV
    ↓ 可选：交给 AI 总结
日报 / 周报 / 月报
```

采集和总结是两层。脚本负责可验证的数据整理；「这周的三条主线是什么」仍由人或 AI 判断。

## 快速开始

需要 Python 3.9+。

```bash
git clone https://github.com/FANzR-arch/agent-worklog.git
cd agent-worklog

# 1. 看本机有哪些 Agent 日志、各有多少会话（不读取内容）
python scripts/collect_agent_logs.py --list-agents

# 2. 按周整理近 4 周（本周 + 前 3 周），出 Markdown、JSON、CSV 三个文件
python scripts/collect_agent_logs.py --granularity week --out out
```

终端输出（合成数据）：

```text
本机 Agent 日志（只读，不联网）
  ✓ Claude Code   33 个会话
  ✓ Codex         16 个会话
  ✓ Gemini CLI    5 个会话
  ✓ Grok          6 个会话
  ! Antigravity   找到了，暂不支持（protobuf(.pb) 二进制）

按周 · 近 4 周（11-09 起） · 已脱敏：密钥、邮箱、电脑用户名

  周                      会话  提问  主要项目
  2026-W49 (11-30~12-06)     9    28  Blog, Shop, Seedo
  2026-W48 (11-23~11-29)    15    54  Notes, Portfolio, Shop
  2026-W47 (11-16~11-22)    20    57  Portfolio, Notes, Shop
  2026-W46 (11-09~11-15)    16    52  Seedo, Blog, Shop
  合计                      60   191

  Claude Code  33 会话  134 提问
  Codex        16 会话   35 提问
  Gemini CLI    5 会话   11 提问
  Grok          6 会话   11 提问
  暂不支持：Antigravity

输出 3 个文件 → out
  worklog-intents.week.md     可读原料，交给 Agent 写周报
  worklog-intents.week.json   同一份数据，JSON 格式
  worklog-summary.week.csv    汇总表，Excel / 飞书直接打开
```

输出文件：

| 文件 | 内容 |
|---|---|
| `worklog-intents.<粒度>.md` | 可读原料：每期 × 每个 Agent 的会话数、提问数、项目、最新的去重提问 |
| `worklog-intents.<粒度>.json` | 同一份数据的 JSON（`user_msgs` = 提问数） |
| `worklog-summary.<粒度>.csv` | 汇总表，每期 × 每个 Agent 一行；utf-8-sig，Excel / 飞书直接打开中文不乱码 |

更多用法：

```bash
# 按日 / 按月（不写 --since 时：按日 = 近 7 天，按月 = 本月 + 前 2 个月）
python scripts/collect_agent_logs.py --granularity day --out out
python scripts/collect_agent_logs.py --granularity month --out out

# 指定回溯天数（按天数算，不对齐自然周/月）
python scripts/collect_agent_logs.py --granularity week --since 14 --out out

# 只看项目名中包含 philthink 的记录（不区分大小写）
python scripts/collect_agent_logs.py --granularity week --project philthink --out out

# 每期每个 Agent 默认保留最新 60 条去重提问
python scripts/collect_agent_logs.py --granularity week --max-intents 120 --out out

# 不要 CSV；关闭脱敏（只给自己看时）
python scripts/collect_agent_logs.py --granularity week --no-csv --out out
python scripts/collect_agent_logs.py --granularity week --no-redact --out out
```

旧写法 `--csv` 仍可用（CSV 现在默认就出）。

Windows 如果控制台中文乱码：

```powershell
$env:PYTHONUTF8='1'
python scripts\collect_agent_logs.py --granularity week --out .\out
```

## 作为 Agent Skill 使用

整个仓库可以作为一个自包含 Skill：

- Claude Code：复制到项目 `.claude/skills/agent-worklog/` 或用户级 `~/.claude/skills/`
- Codex / Grok / 其他 Agent：复制到对应的 skills 目录
- 纯脚本用户：只拷 `scripts/collect_agent_logs.py` 也能跑

根目录的 [`SKILL.md`](SKILL.md) 定义了从采集、总结到报告交付的完整工作流。

## 支持的数据源

| Agent | 日志位置 | 状态 |
|---|---|---|
| Claude Code | `~/.claude/projects/*/*.jsonl` | 已解析 |
| Codex | `~/.codex/sessions/**`、`~/.codex/archived_sessions/**`（或 `CODEX_HOME`） | 已解析 |
| Gemini CLI | `~/.gemini/tmp/<项目>/chats/session-*.jsonl`（旧版 `.json`） | 已解析 |
| Grok | `~/.grok/sessions/<项目>/<会话>/chat_history.jsonl` | 已解析（只有会话开始时间） |
| Antigravity | `~/.gemini/antigravity/conversations/*.pb` | 仅检测（protobuf 二进制） |
| Cursor | `~/.cursor` / workspaceStorage SQLite | 仅检测 |
| Qwen / Continue / Aider | 各自目录 | 仅检测 |

「仅检测」表示会出现在探测报告中，但目前不会读取对话内容。

**提问数**只算用户真正输入的话：Claude Code 的工具返回、系统注入（isMeta）、子 agent（sidechain）的提问，
Codex 只带环境信息的消息，都不计入。项目名取用户提问时所在工作目录的最后一级。

## 隐私边界

采集脚本没有网络请求，只用只读方式打开日志。输出前默认遮住：

- **密钥** → `[密钥已隐藏]`：`sk-…`（OpenAI / Anthropic）、`xai-…`、`ghp_…` / `github_pat_…`、`glpat-…`、`AKIA…`、`AIza…`、`xox?-…`、`hf_…`、JWT、`Bearer …`、`api_key=` / `token:` / `password=` 这类键值、私钥块、32 位以上十六进制串（完整的 40 位 git 提交哈希也会被遮，7 位短哈希不受影响）。
- **邮箱** → `[邮箱已隐藏]`（`icon@2x.png` 这类图片文件名不算邮箱）。
- **电脑用户名** → `[用户名]`：`C:\Users\<名字>`、`C:/Users/<名字>`、`/Users/<名字>`、`/home/<名字>`、`/mnt/c/Users/<名字>`，名字带空格也行；还有 Claude Code 项目目录名里的 `C--Users-<名字>-…`。在家目录里直接开的会话，项目名记成 `~`。

这只是尽力而为的脱敏。项目名、客户名、内部链接或业务内容仍会进入结果，公开报告前必须人工检查。

更重要的是：如果把生成文件交给云端 AI 总结，文件内容会按该服务的隐私政策发送给模型提供商。
本地采集不等于本地总结。完整说明见 [`PRIVACY.md`](PRIVACY.md)。

确实需要原始内容时可以关闭脱敏：

```bash
python scripts/collect_agent_logs.py --granularity week --no-redact --out out
```

### 截图 / 录屏用合成数据

```bash
python tests/make_demo_home.py demo-home
# macOS / Linux
AGENT_WORKLOG_HOME=demo-home python scripts/collect_agent_logs.py --granularity week --out out
# PowerShell
$env:AGENT_WORKLOG_HOME="demo-home"; python scripts/collect_agent_logs.py --granularity week --out out
```

指定 `AGENT_WORKLOG_HOME` 后，所有日志只从这个目录读，不会碰到真实日志。

## 已知边界

- 日志覆盖上限取决于各 Agent 当前还保留多少本地会话。
- 会话数、提问数只能说明使用痕迹，不能直接等同于工作量。
- Grok 日志缺少逐条时间戳，因此整个会话按开始日期归档（从会话 UUIDv7 解出）。
- ChatGPT 网页、Claude.ai、豆包等没有本地 CLI 日志的服务不在覆盖范围。
- 脱敏规则遮不住自定义格式的口令，也遮不住写在正文里的人名、客户名。

## 扩展新 Agent

在 `scripts/collect_agent_logs.py` 中增加一个 adapter：

```python
def adapter_xxx(since_dt=None):
    yield (local_datetime, cwd_or_project, session_id, raw_user_text)
```

- `local_datetime`：本地时区 aware 时间（用 `parse_iso()` 解 ISO、`parse_ms()` 解毫秒时间戳）。
- `cwd_or_project`：工作目录完整路径（取最后一级当项目名，家目录脱敏成 `~`）。
- 逐行读日志用 `_jsonl(path)`，坏行、坏编码只跳过那一行。

然后注册到 `ADAPTERS`，显示名加到 `AGENT_NAMES`，会话数在 `_session_counts()` 里补一行。
时区转换、去噪、脱敏、去重、分桶和输出都由公共流程处理。

贡献前请使用合成日志运行测试，不要把真实对话或报告提交进仓库：

```bash
python -m unittest discover -s tests -v
```

更多约定见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。

## 同步到 Seedo（可选）

在 Seedo 设置 → 本地 Agent 开启 Agent 工作记录，再运行 `python scripts/sync_seedo.py`。
支持 `--since-days N`（1–90）、`--full`、`--agents claude,codex,grok`、`--dry-run`、`--quiet`、`--json`。
退出码 0 成功，2 表示 Seedo 未运行或未启用，可跳过，1 为其他错误。
只向本机 `127.0.0.1` 发送时间、项目路径和可选的首句前 80 字；首句和台账用同一套脱敏。Gemini CLI 暂不参与同步。
`AGENT_WORKLOG_HOME` 可覆盖日志家目录，`SEEDO_DISCOVERY_FILE` 可覆盖发现文件，`SEEDO_SYNC_STATE_FILE` 可覆盖同步状态文件，便于合成数据测试。
台账采集、Agent 探测和活动扫描共用 `CODEX_HOME` 指定的 Codex 日志目录。指定 `AGENT_WORKLOG_HOME` 时，全部日志仅从该目录读取。
增量同步会先依据完整会话历史还原心跳抽稀序列，再按增量窗口筛选发送事件，避免窗口移动改变事件 ID。
请求同时按 100 个事件和 256KB UTF-8 内容限制分批，支持包含中文的长项目路径。

## License

[MIT](LICENSE)
