# agent-worklog

把散落在多个命令行 AI Agent 里的对话记录，全量扫出来、去噪、按 **日 / 周 / 月** 汇总成一张
**工作记录表**。回答「我到底做了什么」，适合写日报 / 周报 / 月报，也适合自我复盘。

- 只读本地日志，**不联网、不改原始日志**
- **默认脱敏**：密钥、邮箱、路径里的电脑用户名都会遮住（见下文「隐私」）
- 纯 Python 标准库，**零依赖**；也能当 skill 放进 Claude Code
- 自动探测日志位置 + 系统本地时区，**换机器/换人即可用**

---

## 快速使用

```bash
# 1. 看本机有哪些 Agent 日志、各有多少会话（不采集）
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

更多用法：

```bash
# 按日 / 按月（不写 --since 时：按日 = 近 7 天，按月 = 本月 + 前 2 个月）
python scripts/collect_agent_logs.py --granularity day --out out
python scripts/collect_agent_logs.py --granularity month --out out

# 指定回溯天数（按天数算，不对齐自然周/月）
python scripts/collect_agent_logs.py --granularity week --since 14 --out out

# 只统计某个项目（项目名含关键词，不区分大小写）
python scripts/collect_agent_logs.py --granularity week --project myproject --out out

# 不要 CSV；关闭脱敏（只给自己看时）
python scripts/collect_agent_logs.py --granularity week --no-csv --out out
python scripts/collect_agent_logs.py --granularity week --no-redact --out out
```

三个输出文件：

| 文件 | 内容 |
|---|---|
| `worklog-intents.<粒度>.md` | 可读原料：每期 × 每个 Agent 的会话数、提问数、项目、过滤后的用户提问 |
| `worklog-intents.<粒度>.json` | 同一份数据的 JSON（`user_msgs` = 提问数） |
| `worklog-summary.<粒度>.csv` | 汇总表，每期 × 每个 Agent 一行；utf-8-sig，Excel / 飞书直接打开中文不乱码 |

脚本只做**扫描 + 去噪 + 分桶**；把原料**总结成表**由 AI Agent 完成（见根 `SKILL.md` 的 Workflow）。
旧写法 `--csv` 仍可用（CSV 现在默认就出）。

> Windows 若中文乱码/报错：命令前加 `PYTHONUTF8=1`（PowerShell：`$env:PYTHONUTF8=1;` 再执行）。
> 需要 Python 3.7+。

---

## 隐私

- **不联网**：采集脚本只读本机日志文件，不发任何网络请求；只用只读方式打开日志，不改动它们。
- **默认脱敏**：md / json / csv 里的提问和项目名在写出前都会过一遍：
  - 密钥 → `[密钥已隐藏]`：`sk-…`（OpenAI / Anthropic）、`xai-…`、`ghp_…` / `github_pat_…`、`glpat-…`、`AKIA…`、`AIza…`、`xox?-…`、`hf_…`、JWT、`Bearer …`、`api_key=` / `token:` / `password=` 这类键值、私钥块、32 位以上十六进制串（完整的 40 位 git 提交哈希也会被遮，7 位短哈希不受影响）。
  - 邮箱 → `[邮箱已隐藏]`（`icon@2x.png` 这类图片文件名不算邮箱）。
  - 电脑用户名 → `[用户名]`：`C:\Users\<名字>`、`C:/Users/<名字>`、`/Users/<名字>`、`/home/<名字>`、`/mnt/c/Users/<名字>`，以及 Claude Code 项目目录名里的 `C--Users-<名字>-…`；本机登录名带空格也能遮住。在家目录里直接开的会话，项目名记成 `~`。
- **遮不住的**：项目名、客户名、业务内容本身不会被遮。报告要发给别人前，仍然请自己过一遍。
- 只给自己看时可以加 `--no-redact` 关闭脱敏。

---

## 支持的数据源

| Agent | 日志位置 | 状态 | 能否计算时长 |
|---|---|---|---|
| Claude Code | `~/.claude/projects/*/*.jsonl` | ✅ | ✅ 活动时间戳 |
| Codex | `~/.codex/sessions/**`、`~/.codex/archived_sessions/**`（或 `CODEX_HOME`） | ✅ | ✅ 活动时间戳 |
| Gemini CLI | `~/.gemini/tmp/<项目>/chats/session-*.jsonl`（旧版 `.json`） | ✅ | ✅ 逐条时间戳 |
| Grok | `~/.grok/sessions/<项目>/<会话>/chat_history.jsonl` | ✅ | ❌ 只有会话开始时间 |
| Antigravity | `~/.gemini/antigravity/conversations/*.pb` | 🔍 仅检测（protobuf 二进制）|
| Cursor | `~/.cursor` / workspaceStorage 的 SQLite | 🔍 仅检测 |
| Qwen / Continue / Aider | 各自目录 | 🔍 仅检测 |

「仅检测」= 会在探测报告里列出，但暂不解析其内容。

**提问数**只算用户真正输入的话：Claude Code 的工具返回、系统注入（isMeta）、子 agent（sidechain）的提问，Codex 只带环境信息的消息，都不计入。

---

## 分享给别人怎么做

整个 `agent-worklog/` 目录自包含，拷贝即用：

- **Claude Code**：放进对方的 `.claude/skills/agent-worklog/`（项目级）或 `~/.claude/skills/`（全局）。
- **Codex / Grok / 其它 Agent**：把目录放到对方约定的 skills 位置；核心 `scripts/collect_agent_logs.py` 可独立运行，不依赖任何 Agent。
- **纯脚本用户**：只拷 `scripts/collect_agent_logs.py` 也能跑，`--list-agents` 先探测。

> ⚠️ **代码可以随便分享，报告先过一遍**：脚本本身不含任何个人数据；生成的工作记录默认已遮住密钥、邮箱和用户名，但项目名、客户名、业务内容还在——发给别人前请自己先看一遍。

### 截图 / 录屏用合成数据

```bash
python tests/make_demo_home.py demo-home
# macOS / Linux
AGENT_WORKLOG_HOME=demo-home python scripts/collect_agent_logs.py --granularity week --out out
# PowerShell
$env:AGENT_WORKLOG_HOME="demo-home"; python scripts/collect_agent_logs.py --granularity week --out out
```

`AGENT_WORKLOG_HOME` 指定后，所有日志只从这个目录读，不会碰到真实日志。

---

## 扩展一个新 Agent（给会改代码的人）

在 `scripts/collect_agent_logs.py` 里加一个 adapter 即可：

1. 写一个生成器 `def adapter_xxx(since_dt=None): yield (local_dt, cwd_or_project, session_id, raw_text)`
   - `local_dt`：本地时区 aware 时间（用 `parse_iso()` 解 ISO、`parse_ms()` 解毫秒时间戳）。
   - `cwd_or_project`：工作目录完整路径（取最后一级当项目名；家目录脱敏成 `~`）。
   - `raw_text`：该轮用户原始输入（噪音由公共 `clean_intent()` 统一过滤，脱敏由 `redact_text()` 统一处理，不用自己做）。
   - 逐行读日志用 `_jsonl(path)`，坏行、坏编码只跳过那一行。
2. 注册到 `ADAPTERS = {..., "Xxx": adapter_xxx}`，显示名加到 `AGENT_NAMES`。
3. 数会话数的话，在 `_session_counts()` 里补一行（可选，让探测报告更准）。

时区、分桶（日/周/月）、去噪、脱敏、输出全部走公共逻辑，adapter 只负责「把某个 Agent 的日志读成 (时间, 目录, 会话, 原文)」。

测试：`cd tests && python -m unittest`（全部用合成数据）。

---

## 同步到 Seedo

在 Seedo 设置 → 本地 Agent 开启 Agent 工作记录，再运行 `python scripts/sync_seedo.py`。
支持 `--since-days N`（1–90）、`--full`、`--agents claude,codex,grok`、`--dry-run`、`--quiet`、`--json`。
退出码 0 成功，2 表示 Seedo 未运行或未启用，可跳过，1 为其他错误。仅向本机（127.0.0.1）发送时间、项目路径和可选的首句前 80 字；首句和台账用同一套脱敏。
Gemini CLI 暂不参与 Seedo 同步。
`AGENT_WORKLOG_HOME` 可覆盖日志家目录，`SEEDO_DISCOVERY_FILE` 可覆盖发现文件，`SEEDO_SYNC_STATE_FILE` 可覆盖同步状态文件，便于合成数据测试。
台账采集、Agent 探测和活动扫描共用 `CODEX_HOME` 指定的 Codex 日志目录。测试指定 `AGENT_WORKLOG_HOME` 时，全部日志仅从合成家目录读取。
增量同步会先依据完整会话历史还原心跳抽稀序列，再按增量窗口筛选发送事件，避免窗口移动改变事件 ID。
请求同时按 100 个事件和 256KB UTF-8 内容限制分批，支持包含中文的长项目路径。

---

## 局限

- **会话数 ≠ 工作量**：一次会话可能几分钟也可能几小时；汇总以会话数与内容为准。
- **日志保留窗口**：各 Agent 会轮换/清理旧会话，扫得到的上限 = 现存日志文件。
- **Grok 按会话开始日归属**：Grok 的 `chat_history.jsonl` 无逐条时间戳，整个会话记在开始那天（从会话 UUIDv7 解出）；跨天长会话会归到第一天。
- **脱敏靠规则**：常见格式的密钥、邮箱、用户名路径能遮住；自定义格式的口令、写在正文里的人名和客户名遮不住。
- **网页 / App 版聊天**：ChatGPT 网页、Claude.ai、豆包 App、Grok 网页等本机无日志文件，不在覆盖范围，需手动补。
