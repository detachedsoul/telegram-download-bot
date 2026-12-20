# Publish this project to your GitHub repository

## What is included

- `main` with reconstructed release commits v1.0–v1.8 and subsequent repository-preparation commits.
- Annotated release tags `v1.0` through `v1.8`.
- The current resumable, Chrome-first, Wi-Fi ZIP source code and offline tests.
- GitHub Actions tests on Linux/Windows with Python 3.11, 3.12, and 3.13.
- Dependabot configuration, security guidance, and an offline heuristic credential scanner.

The historical milestones were imported **now** from preserved release ZIPs/current source. They are not original commits from the earlier development sessions, and no timestamps were backdated. See RELEASE_HISTORY.md. Release-import commits use the neutral identity `Telegram Batch Desk <project@local.invalid>`; they do not claim your name or a GitHub account.

## 1 · Restore the actual Git repository

Install Git for Windows if needed, extract the delivered GitHub ZIP, and open PowerShell in its extracted folder (the one containing `telegram-batch-desk.bundle`).

```powershell
git clone --branch main .\telegram-batch-desk.bundle telegram-batch-desk
cd telegram-batch-desk
git log --oneline --decorate
git tag --list
```

**Clone the bundle to retain the commits/tags.** The accompanying `source` folder is only a convenient source snapshot. Uploading that folder using GitHub's browser UI will not transfer the bundled commit history.

If you are using the already-initialized workspace repository rather than the downloaded package, it is at `/home/user/telegram-batch-bot` and already has `.git`; do not initialize another repository inside it.

## 2 · Set your identity for future commits

Use your own chosen name and your GitHub-verified email or GitHub-provided no-reply address:

```powershell
git config user.name "YOUR NAME"
git config user.email "YOUR VERIFIED OR GITHUB NO-REPLY EMAIL"
```

These commands configure future commits in this repository. They do not falsely reattribute the reconstructed releases to you. If you intentionally want to rewrite commit authors, do it before publishing and understand that hashes/tags change; no rewrite is required to push the prepared history.

## 3 · Create an empty GitHub repository

In GitHub, create a new repository, for example `telegram-batch-desk`:

- Choose public/private intentionally; private is a sensible starting point for review.
- **Do not initialize it with a README, license, or .gitignore.** This local project already has a history and README.
- Copy the repository's HTTPS or SSH URL. You authenticate with GitHub locally through Git Credential Manager, a supported credential, or SSH. Never paste tokens into this chat, commit them, or put them in the remote URL.

**GitHub hosts the source, not your running bot.** Keep the Telegram service on your trusted Windows computer for direct local Wi-Fi downloads. GitHub Pages cannot host this Python/account-connected service, and GitHub Actions here only runs offline tests; it must not receive your personal Telegram session.

## 4 · Check for private data before pushing

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\check_no_secrets.py
.\.venv\Scripts\python.exe scripts\check_no_secrets.py --history
.\.venv\Scripts\python.exe -W error::ResourceWarning -m unittest discover -s tests -v
git status --short
```

The initial bundle includes no actual `.env`, Telegram session, runtime data folder, downloaded media, saved bearer links, or ZIP checkpoints. Still review your own files before publishing. The scanner is heuristic, not a security audit, and cannot detect every credential. See SECURITY.md.

Keep your existing real bot configuration/data **outside the published history**. `.gitignore` excludes common credentials, sessions, databases, and `data/`, but ignores do not remove files already tracked. Use the default private `data/` directory or ensure custom DATA_DIR paths are explicitly ignored too.

Do not upload your old working directory through a browser without checking it: personal sessions and `.env` from your own Windows installation are not part of the safe source package.

## 5 · Connect and push main plus tags

Cloning the bundle creates an `origin` pointing to the bundle. Replace it with **your actual repository URL**, not the example placeholders:

```powershell
git remote set-url origin https://github.com/YOUR_USERNAME/telegram-batch-desk.git
git push -u origin main
git push origin --tags
```

If you are using the workspace repository directly, no remote has been configured; use `git remote add origin YOUR_REPOSITORY_URL` instead of `set-url`.

If the remote already has unrelated commits, do not force-push blindly. Use a new empty repository or reconcile its history first. The commands above assume an empty remote.

After pushing, inspect GitHub's Commits, Tags, and Actions pages. CI has been configured but **has not been run on GitHub from this workspace**. Local tests were run on the available Linux/Python environment; Windows and other Python-version matrix results will be known after CI runs.

## 6 · Future changes

```powershell
git status
git add app tests README.md
.\.venv\Scripts\python.exe scripts\check_no_secrets.py
git diff --cached
git commit -m "fix: describe the change"
git push
```

Stage intended source files, not private runtime data. You do not need to push old tags again unless new tags are created. A suitable future release can be tagged separately; the existing v1.8 tag intentionally identifies the runtime release before later publication-only CI/docs commits.

## License choice

No software license has been selected on your behalf. If you intend open-source reuse, choose a license you want and add its LICENSE file in a new commit. Public visibility alone is not a substitute for a license grant. Do not select an incompatible license for any future third-party code you add.
