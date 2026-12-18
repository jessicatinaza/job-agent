# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project
Job application tracker (Python 3.12, FastAPI, SQLite, React + TypeScript dashboard in `web/`): stage 1 of a human-in-the-loop job search agent.
Later stages (finding postings, tailoring resumes, helping apply) must never submit anything without the user's explicit approval.
This is a **public portfolio repo**.

## Rules
1. **Never commit secrets or personal data.** No API keys, tokens, `.env` files, real job databases, resumes,
   or real recruiter or contact details. Before every commit, check `git status` and the staged diff for anything sensitive.
2. **Keep real data out of tracked files.** Real data lives only in gitignored locations: `data/`, `resumes/`, `.env`.
   Screenshots, examples, docs and tests use fictional data only (`data/demo.db`, `example.com` addresses).
3. **Explain Python concepts using Swift analogies.** The user is returning to programming with an iOS/Swift background.
   When a Python idiom comes up (dataclasses, context managers, decorators, packages, etc.), briefly relate it to the Swift equivalent.
   Explain choices in plain language, work one file at a time, and wait for the user's approval of each edit before writing it.
4. **Commit after each implementation step**, with a clear, descriptive message.
5. **Ask before anything destructive or irreversible**: deleting files, force-pushing, rewriting git history
   (rebase, amend of pushed commits, reset --hard), or wiping `data/`.
6. **Never push, add a remote, or change repository visibility** without the user's explicit approval.
7. **Change the real database only through the repository functions** in `job_agent/tracker/repository.py`;
   never edit `data/jobs.db` directly (no ad-hoc `sqlite3` sessions or scripts that write to it).

Note: `scripts/seed_demo.py` deleting and rebuilding `data/demo.db` (only that file, fictional data) is approved behavior, not a violation of rule 5.

## Working rules
- **Ask before creating any file**, including stubs, scratch files and logs. Scratch work goes in the
  session's scratchpad, never in the repo or the home folder.
- **No downloads, `npx` or network fetches without asking.** Use plain Node for one-off checks and
  `npx --no-install` for local tools.
- **No output redirects to files.** Use the text reporter and pipe output to the screen.
- **Show the full command, including any redirects, before running it.**
- **Run `git status --short` after every command that runs tests, builds or other tools**, and report
  anything that isn't a planned file.
- **Never touch `data/jobs.db` in tests, demos or browser checks** (see rule 7); use scratchpad copies of
  `data/demo.db`.
- **Before every commit, show the staged list and the commit message.** No attribution trailers.

## Project status
- Done: stages 1a–1c (FastAPI, local-only security, serving `web/dist`), stage 2
  (`web/` scaffold, generated API types, typed client), stage 3 (header, hero, funnel),
  stage 4 (board, Closed row, job cards, read-only detail panel with history), stage 5
  (next moves with an optional note, Undo, refreshing after each change), stage 6a
  (the Add job form, with duplicate-URL handling), stage 6b (search, stat tiles that
  filter the board, "3 of 9" column counts) and stage 7 (the accessibility pass and its
  fixes, the browser checks in `web/scripts/browser-checks/`, and the parity check in
  `docs/PARITY.md`), then the status legend's removal (the Rejected and Skipped counts
  moved to the Closed row).
- Next, in this order: job finding (plan in `docs/FINDING.md`; saves each job's full posting
  text), then fit scoring, then tailored application materials, and prospecting last and
  optional; see Ideas in `docs/BACKLOG.md`. Open for the person to decide: the gaps in
  `docs/PARITY.md` (G1–G6) and whether to remove the Streamlit dashboard (ask before
  removing it).
- Posting URLs are checked on the server (http or https with a host).
  The design spec is `docs/DESIGN.md`; small follow-ups are in `docs/BACKLOG.md`.
- Status colors: only in `web/src/styles/status.css` (via `data-status`); labels only in
  `web/src/status.ts`. `npm test` checks contrast against `tokens.css`.
- The Vite config must set `build.assetsInlineLimit: 0`: the CSP blocks inlined `data:` URLs.

## Architecture
- Layering: UI → API → repository → db.
  - UI: the React front end in `web/` (built in stages), and the legacy Streamlit dashboard
    `app/dashboard.py`, which stays until the new UI reaches parity (then ask before removing it).
  - API: `src/job_agent/api/` (FastAPI). It calls repository functions only and serves `web/dist`.
  - Repository: `job_agent.tracker.repository`; db: `job_agent.tracker.db`.
- **No SQL outside `repository.py`** (schema DDL lives in `db.py`).
- **No status rules outside `models.py`** (`ALLOWED_TRANSITIONS`, derived `ACTIVE_STATUSES` and
  `TERMINAL_STATUSES`, `interview_rate`). `applied` is only reachable via `approved`.
  The UI shows numbers from the API and never recomputes them; while a filter is active it may also show how many of them are on screen ("3 of 9").
- The API contract is `web/openapi.json`, generated from the Pydantic schemas (see Commands).
  The front end's TypeScript types are generated from it; never edit either by hand.

## Security rules (local-only app)
- Bind to `127.0.0.1` only. Never add a host option or bind `0.0.0.0`.
- Never loosen the checks in `src/job_agent/api/security.py`:
  - Host must be `127.0.0.1:<port>` or `localhost:<port>`.
  - Every method except GET/HEAD needs a matching Origin (when present) and the
    `X-Job-Agent-Token` header (compared with `secrets.compare_digest`).
  - WebSockets are refused.
  - Security headers (CSP, X-Frame-Options, nosniff, Referrer-Policy) are on every response.
    Don't add CSP exceptions; bundle assets locally instead.
- No CORS middleware, ever.
- Dev mode (accepting the Vite dev server) only via the explicit `--dev` CLI flag:
  never an environment variable or a default.
- The per-launch token comes only from `GET /api/session`. Never log it, print it, put it in a URL,
  or write it into any served file.
- Paths whose first segment is `api` are API-only: an exact route or a JSON 404,
  never the HTML fallback.
- Every API error uses the `ErrorOut` shape `{error, message}`; never return tracebacks or
  exception text.

## Commands
- Install: `uv sync`
- Tests: `uv run pytest`
- Coverage (opt-in; plain test runs don't measure): `uv run pytest --cov --cov-report=term-missing`
  and, from `web/`, `npm run coverage`. HTML reports go to `htmlcov/` and `web/coverage/` (both gitignored).
- App (real data): `uv run job-agent` → http://127.0.0.1:8765
- App (demo data): `JOB_AGENT_DB=data/demo.db uv run job-agent`
- Front-end development: `uv run job-agent --dev` (also accepts the Vite dev server on port 5173)
- Regenerate the API contract after any API change: `uv run python -m job_agent.api.openapi`
  (a test fails while `web/openapi.json` is stale)
- Front end (from `web/`): `npm ci` (exact installs from the lockfile), `npm run build`,
  `npm run typecheck`, `npm test`, `npm run dev` (with `uv run job-agent --dev` running).
  `src/api/schema.d.ts` is generated by `npm run gen:api`; never edit it.
- `web/.npmrc` sets `ignore-scripts=true`: scripts call `gen:api` explicitly (no pre/post hooks).
- Seed demo DB: `uv run python scripts/seed_demo.py`
- Legacy Streamlit dashboard: `uv run streamlit run app/dashboard.py`
  (demo: `JOB_AGENT_DB=data/demo.db uv run streamlit run app/dashboard.py`)
- Browser checks (run by hand in headless Chrome, on scratch copies only): see
  `web/scripts/browser-checks/README.md`
