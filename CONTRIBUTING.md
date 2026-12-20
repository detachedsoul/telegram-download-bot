# Contributing

## Local checks

Use Python 3.11+ and install `requirements.txt` in a virtual environment. No real Telegram credentials are needed to run the offline test suite:

```bash
python -m pip install -r requirements.txt
python -W error::ResourceWarning -m unittest discover -s tests -v
python -m compileall -q app tests scripts
python scripts/check_no_secrets.py --history
```

After staging changes, also run `python scripts/check_no_secrets.py` to check the Git index. Both scanners are heuristic; manually review staged changes and never commit `.env`, account sessions, `data/`, private download URLs, or checkpoints. See SECURITY.md.

## Change expectations

- Keep changes focused; use meaningful commits such as `feat: ...`, `fix: ...`, `test: ...`, or `docs: ...`.
- Add tests for new queue, naming, HTTP range, checkpoint, or completion-ledger behavior.
- Preserve owner-only bot control, private-LAN restrictions, source identity checks, and content-protection enforcement.
- Never load a complete ZIP/source batch into RAM or spool media to disk while claiming bounded-buffer streaming.
- Saved ZIP links are immutable snapshots. Changing their byte layout requires an explicit format/version/validator strategy; do not silently alter archive bytes for existing resumable links.
- Browser resume support and device storage are not the same as server-side HTTP range support. Do not claim live Chrome/iPhone behavior without testing it on those devices.
- Do not use a personal Telegram login in CI or upload session fixtures. Existing tests mock Telegram source traffic and use loopback HTTP where needed.

GitHub Actions is configured for Linux/Windows and Python 3.11–3.13. Local validation does not imply those remote jobs or live Telegram transfers have run.

## Reporting issues

Include the software version, command, error type, and a minimal non-sensitive reproduction. Remove account identifiers, filenames, tokens, private source links, and bearer download URLs from screenshots/logs. Report security-sensitive details privately as explained in SECURITY.md.
