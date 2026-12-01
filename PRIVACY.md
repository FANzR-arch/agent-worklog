# Privacy model

`agent-worklog` reads local CLI-agent logs. Those logs can contain project names, paths,
customer information, prompts, source-code fragments, email addresses, and secrets.

## What stays local

The collector in `scripts/collect_agent_logs.py` uses only the Python standard library.
It does not contain network requests and it opens the source logs read-only.

The optional `scripts/sync_seedo.py` sends timestamps, project paths, and an optional
80-character first-prompt title to the Seedo desktop app over `127.0.0.1` only. It refuses
any non-loopback address.

## What may leave the machine

The generated Markdown, JSON, and CSV files contain cleaned excerpts from real prompts. If
you ask a cloud-hosted AI service to summarize those files, their content is sent to that
service under its own privacy and retention policy. “Local collection” therefore does
not automatically mean “local summarization.”

## Default safeguards

Redaction is on by default and runs before any text is written or truncated:

| What | Replaced with | Examples of what is matched |
|---|---|---|
| Secrets | `[密钥已隐藏]` | `sk-…`, `xai-…`, `ghp_…`, `github_pat_…`, `glpat-…`, `AKIA…`, `AIza…`, `xox?-…`, `hf_…`, JWTs, `Bearer …`, `api_key=` / `token:` / `password=` values, private-key blocks, hex strings of 32+ characters (full 40-character git hashes included) |
| Email addresses | `[邮箱已隐藏]` | `name@example.com` (image names such as `icon@2x.png` are kept) |
| Computer user names | `[用户名]` | `C:\Users\<name>`, `/Users/<name>`, `/home/<name>`, `/mnt/c/Users/<name>`, Claude Code folder names such as `C--Users-<name>-…`; sessions started in the home folder are listed under project `~` |

- Redaction is best-effort, not a substitute for reviewing the report. Project names,
  customer names, internal URLs, and business content are **not** redacted.
- `--no-redact` disables this protection and should be used only with trusted local data
  handling.
- Generated reports are ignored by the repository’s `.gitignore` patterns.

Before sharing a report, search it for customer names, internal URLs, credentials,
absolute paths, and unpublished business information.
