# Release and commit provenance

## How this history was created

This repository did not have Git commits during the earlier development sessions.
For publication, saved release ZIPs v1.0–v1.7 and the current v1.8 source were imported
as sequential, reviewable milestone commits. **They are reconstructed snapshots, not
original day-by-day development commits.** No dates were backdated or original
work-time authorship invented. The commit messages and annotated tags disclose this.

The neutral import author/committer is `Telegram Batch Desk <project@local.invalid>`.
That reserved local address is not a real maintainer contact or your GitHub identity.
Set your own chosen author details for future commits using GITHUB_SETUP.md.

Generated test reports were excluded from every imported snapshot. Personal `.env`
files, account sessions, runtime data, private bearer links/checkpoints, downloaded
media, and environment/cache directories were not imported. Runtime data is not a
backup responsibility of this source repository; keep it privately on the host.

## Preserved milestones

| Annotated tag | Commit | Main change |
|---|---|---|
| `v1.0` | `a712f17` | Owner-only account-backed bot; source scans, bulk/individual naming, ZIP output. |
| `v1.1` | `9466a24` | Main/archive source discovery, direct group links, account diagnostics, login guard. |
| `v1.2` | `b2a1ccc` | Received attachments in private chats with other bots; exclude personal/control chats. |
| `v1.3` | `47f65e2` | Durable completion receipts, skip-completed behavior, download-all confirmation. |
| `v1.4` | `a6c16ab` | Configurable files per job; preserve remainder and progress with next-batch controls. |
| `v1.5` | `50fd093` | Bounded-memory ZIP generation and optional Telegram upload without media temp files. |
| `v1.6` | `0822a9f` | Direct private Wi-Fi HTTP ZIP delivery, link pages, Windows setup and server checks. |
| `v1.7` | `1f9426a` | Persistent reusable ZIP snapshots, file ranges/selections, prefix and literal space edits. |
| `v1.8` | `9d55d65` | HTTP byte-range resume, stable ZIP validators, CRC checkpoints, Chrome-first guidance. |

Tags `v1.0`–`v1.8` refer to reconstructed runtime snapshots. The `main` branch also
contains later commits adding publication safeguards, CI, and documentation. Tags
after `v1.8` (starting with `v1.9`) are normal commits created during development,
not reconstructed snapshots and not backdated.

## Publication preparation after v1.8

- Add broad credential/runtime ignores, security guidance, and a heuristic index/history scanner.
- Add six scanner/path tests: **182 local tests** now pass (176 runtime tests plus six repository-safety tests).
- Configure offline GitHub Actions on Linux/Windows for Python 3.11–3.13, plus Dependabot.
- Document bundle restoration, source-only GitHub hosting, author identity, and main/tag pushes.

Local test success is not a live Telegram/Chrome interoperability or security audit.
The GitHub Actions configuration has not executed remotely in this session.

## v1.9 — opt-in laptop/host disk saving (normal release commit)

Released via annotated tag `v1.9`, pointing to the `v1.9` release commit on `main`'s
history after PR merge. Changes relative to the `v1.8` runtime release:

- New explicit `/delivery laptop` mode that saves one ZIP (`/zip on`) or separate
  planned-name files including empty files (`/zip off`) into a folder on the machine
  running `app.bot` (`LOCAL_DOWNLOAD_DIR`, default `./downloads`, or `/savedir PATH`).
  Default delivery remains `/delivery wifi` (no local media/ZIP files written).
- Safety rules for laptop mode: destination must be a specific folder outside
  `DATA_DIR`; free-space preflight on that drive; streaming via hidden `.part` files
  renamed only after exact byte-count checks; never overwrites existing files (` (2)`,
  ` (3)` collision suffixes); unfinished `.part` files removed on error/cancel; source
  `media_key`/size and `noforwards` checks kept; receipts only after finalizing (all
  items for one ZIP, or per file for separate files); saved downloads are never deleted
  by `/clear`, `/purgetemp`, `/revokelinks`, or `KEEP_HOURS` cleanup.
- Docker: `Dockerfile` pre-creates writable `/app/downloads` for the unprivileged `bot`
  user and `compose.yaml` mounts named volume `telegram-downloads` there; `docker compose cp`
  instructions for copying files to the host laptop. `README.md` adds a delivery-modes
  reference and a dated guide to free hosting options and owner-only/sharing limits.
- README cleanup merged from PR #6 (removal of the GitHub publication and Read this
  first sections) is also included in the `v1.9` source.
- Added 18 laptop-mode tests and two extra repository-safety blocked-path cases:
  **200 local tests** pass (194 runtime plus 6 repository-safety tests), plus
  `compileall` and `scripts/check_no_secrets.py --history`. Live Telegram transfers,
  Docker volume builds, and public cloud hosting were not exercised live here.
