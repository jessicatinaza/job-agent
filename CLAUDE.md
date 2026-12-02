# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project
Job application tracker (Python 3.12, SQLite, Streamlit): stage 1 of a human-in-the-loop job search agent.
Later stages (finding postings, tailoring resumes, helping apply) must never submit anything without the user's explicit approval.
This is a **public portfolio repo**.

## Rules
1. **Never commit secrets or personal data.** No API keys, tokens, `.env` files, real job databases, resumes,
   or real recruiter or contact details. Before every commit, check `git status` and the staged diff for anything sensitive.
2. **Keep real data out of tracked files.** Real data lives only in gitignored locations: `data/`, `resumes/`, `.env`.
   Screenshots, examples, docs and tests use fictional data only (`data/demo.db`, `example.com` addresses).
3. **Explain Python concepts using Swift analogies.** The user is returning to programming with an iOS/Swift background.
   When a Python idiom comes up (dataclasses, context managers, decorators, packages, etc.), briefly relate it to the Swift equivalent.
4. **Commit after each implementation step**, with a clear, descriptive message.
5. **Ask before anything destructive or irreversible**: deleting files, force-pushing, rewriting git history
   (rebase, amend of pushed commits, reset --hard), or wiping `data/`.
6. **Never push to a remote or change repository visibility** without the user's explicit approval.
7. **Change the real database only through the repository functions** in `job_agent/tracker/repository.py`;
   never edit `data/jobs.db` directly (no ad-hoc `sqlite3` sessions or scripts that write to it).

Note: `scripts/seed_demo.py` deleting and rebuilding `data/demo.db` (only that file, fictional data) is approved behavior, not a violation of rule 5.

## Architecture
- Layering: `app/dashboard.py` → `job_agent.tracker.repository` → `job_agent.tracker.db`.
- **No SQL outside `repository.py`** (schema DDL lives in `db.py`). The UI and future agent code call repository functions only.
- Status transition rules live in `job_agent/tracker/models.py` (`ALLOWED_TRANSITIONS`); `applied` is only reachable via `approved`.

## Commands
- Install: `uv sync`
- Tests: `uv run pytest`
- App (real data): `uv run streamlit run app/dashboard.py`
- Seed demo DB: `uv run python scripts/seed_demo.py`
- App (demo data): `JOB_AGENT_DB=data/demo.db uv run streamlit run app/dashboard.py`
