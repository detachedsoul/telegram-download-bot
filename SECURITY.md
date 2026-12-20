# Security and private account data

This service runs a signed-in personal Telegram account, an owner-only control bot, and a private-LAN HTTP ZIP server. Treat the host as a trusted Telegram device.

## Never commit or share

- `.env`, API secrets, bot tokens, login codes, or two-step passwords.
- `*.session*`, including account/bot authorizations and journal files.
- The entire `data/` directory: it contains account/entity caches, filenames, persistent bearer download links, completion receipts, and ZIP resume checkpoints.
- Downloaded files, private group links, database backups, or logs containing private URLs.

`.env.example` is intentionally safe to commit. `.gitignore` is a convenience, not proof: it does not remove files already tracked. Run `python scripts/check_no_secrets.py --history` before publishing and enable GitHub's available secret scanning/push protection. The included scanner is heuristic and cannot detect every kind of secret.

If a credential is ever exposed, **revoke/rotate it**. Deleting the visible file or the latest commit is not enough: earlier commits, caches, forks, and downloads can retain it. Terminate compromised personal account sessions in Telegram Settings → Devices; revoke bot tokens through BotFather.

## Local ZIP server

- Use only trusted private Wi-Fi. Do not port-forward, tunnel, or publicly reverse-proxy this HTTP service.
- Plain HTTP is not protected against a compromised local router/network observer. Private IP restrictions are not a replacement for a secure network.
- Anyone who knows a bearer link and can reach the service can download that fixed batch. Do not post those URLs in issues or screenshots. `/revokelinks` revokes every saved link and clears its resume metadata.
- Protect the host's filesystem, backups, and OS account. The app does not encrypt its local metadata or control OS paging.
- Source media must be accessible and authorized to save. Content protection and source identity/size checks must not be removed to bypass restrictions.

## Reporting problems

Do not publish credentials, session files, private links, or private source filenames in a public issue. If the GitHub repository owner has enabled private vulnerability reporting, use the repository's Security → Report a vulnerability workflow. Otherwise arrange a private channel with the owner before disclosing sensitive details; no contact address is configured in this template.

## Verification limits

Tests use mocked Telegram source traffic and real loopback HTTP where applicable. They do not constitute a security audit, live account interoperability test, or verification of Chrome on iPhone background/resume behavior. Review changes and test with non-sensitive data before use.
