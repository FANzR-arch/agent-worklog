# Changelog

## 1.2.0 - 2026-12-02

- Write Markdown, JSON, and CSV by default (`--no-csv` turns CSV off; `--csv` is still accepted).
- Broaden default redaction (more token formats, private keys, user names with spaces, Claude Code
  project folder names, home-folder sessions shown as `~`) and use Chinese placeholders
  `[密钥已隐藏]`, `[邮箱已隐藏]`, `[用户名]`. Redaction now runs before truncation.
- Count only real user prompts: skip Claude Code tool results, `isMeta` and sidechain messages, and
  Codex messages that only carry environment context. Use the first real text block of a message.
- Add Gemini CLI (`~/.gemini/tmp/*/chats`, JSONL and legacy JSON). Antigravity stays detect-only.
- Default windows follow the calendar: last 7 days, this week + 3 previous weeks, or this month +
  2 previous months. An explicit `--since N` still counts N days.
- Aligned terminal tables for `--list-agents` and the per-period summary; each output file is listed
  with its purpose.
- Skip a bad line instead of the whole file; reject `--since` values below 1.
- Pre-filter lines before JSON parsing (about twice as fast on large Claude Code logs).
- Optional local sync of activity timestamps to the Seedo desktop app (`scripts/sync_seedo.py`).
- Tests are timezone- and line-ending-independent; `tests/make_demo_home.py` builds synthetic demo logs.

## 1.1.0 - 2026-07-16

- Keep recent messages from long-running Codex sessions even when the session filename is old.
- Sort intents by their real timestamps before applying `--max-intents`.
- Count unique sessions correctly across multiple reporting periods.
- Redact common secrets, email addresses, and user-home paths by default.
- Add `--no-redact`, `--version`, synthetic unit tests, and Windows/Linux CI.
- Clarify the privacy boundary between local collection and cloud-hosted summarization.

## 1.0.0 - 2026-07-14

- Initial Claude Code, Codex, and Grok log adapters.
- Day, week, and month grouping with Markdown, JSON, and CSV outputs.
