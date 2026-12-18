# Job Agent

A local job-application tracker with a human-review workflow. A FastAPI + SQLite back end
serves a React + TypeScript dashboard ("Pipeline") on your own machine.

**Work in progress.** This README describes only what is built today. Planned features are
listed under [Roadmap](#roadmap-planned-not-built) and do not exist yet.

## Screenshots

All screenshots use the fictional demo data.

![The board with the demo data: stage columns, stat tiles and the Closed row with its Rejected and Skipped counts](docs/screenshots/board.png)

![The detail panel for a selected role: status, posting link, saved details and status history](docs/screenshots/detail.png)

![The Add job form beside the board](docs/screenshots/add-job.png)

## What it is

A job search produces dozens of applications at different stages, and spreadsheets make
it hard to see what needs doing next or what changed when. Job Agent keeps every role in
one local database and shows the whole search on one board:

- **Board:** one column per stage (Found, Tailored, Approved, Applied, Interview, Offer),
  plus a Closed row for Rejected and Skipped roles, with their counts.
- **Summary:** roles in motion and an Applied / Interviews / Offers tile row (each tile
  filters the board).
- **Detail panel:** status, company, title, location and salary, a link to the posting,
  the details you saved (source, contact, notes, description) and the full status history.
- **Next moves:** only the moves the workflow allows from the current status, each with an
  optional note; any change can be undone.
- **Add job:** company, title and posting URL, with optional details; a URL that's already
  saved is caught and offers to show the existing role.
- **Search:** filters cards by company or title as you type.

The workflow puts a person in charge of every step: a role can only reach Applied by
being Approved first, and the server rejects any move the workflow doesn't allow. In this
version every status change is made by hand.

## Status

**Works now**

- The dashboard described above, served by the local API.
- Status rules, counts and history kept on the server; the dashboard displays them and
  never recalculates them.
- A fictional demo dataset for trying it out and for screenshots.
- An accessibility pass: keyboard flows and focus, contrast (including form field
  borders and forced colors), reflow and target sizes, with browser checks in
  `web/scripts/browser-checks/`.
- An older Streamlit dashboard (`app/dashboard.py`) that is being replaced by the new
  one and will be removed once the new dashboard covers everything it does.

**Planned next**

- Settle the open differences between the two dashboards, listed in
  [docs/PARITY.md](docs/PARITY.md) (for example CSV export and sorting the list), before
  the Streamlit dashboard is removed.

### Roadmap (planned, not built)

- **Finding postings:** check a configured list of public company job boards and add
  matching postings as Found, with the full posting text saved on each, for review.
- **Fit scoring:** rate how well each saved posting fits your criteria, as advice for
  what to review first.
- **Application materials:** draft a tailored resume and a short cover letter for a role
  from a master resume, a short personal "career context" note and the saved job
  description. Nothing is used until it has been reviewed, and claims that can't be
  traced to the source material are flagged.
- **Prospecting (optional):** track target companies, contacts entered by hand and an
  outreach log, with message drafts that are only ever sent by the person.
- **Smaller items:** an optional on-target-earnings (OTE) field and filters kept in the URL.

## How it differs from hosted trackers and auto-apply tools

- **Local data.** Everything is stored in a SQLite file on your machine. There is no
  account, no cloud service, and the app makes no requests outside your computer.
- **Human-sent only.** The app never submits an application or sends a message. Planned
  features draft things for review; sending stays with the person.
- **No scraping.** There is no scraping today, and the planned job finding is limited
  to public sources whose terms allow it.
- **No auto-apply.** Applied is a status you set after you have applied yourself.

## Security notes

The app is built for one person on their own computer. It is not designed to be exposed
to a network.

- **Local only.** The server binds to `127.0.0.1`, and requests are refused unless the
  Host is `127.0.0.1:<port>` or `localhost:<port>`.
- **Token and Origin checks.** Every request that changes data needs a per-launch token
  (from `GET /api/session`) in the `X-Job-Agent-Token` header, compared in constant
  time, plus a matching `Origin` when the browser sends one. WebSockets are refused and
  there is no CORS.
- **Security headers** on every response: Content-Security-Policy, X-Frame-Options,
  nosniff and Referrer-Policy. Fonts and assets are bundled; nothing loads from a CDN.
- **Text is shown as text.** Everything you type (notes, descriptions, contact details)
  is rendered as plain text, never as HTML, and email addresses are never turned into
  links.
- **Safe posting links.** A posting URL must be `http` or `https` with a real host,
  checked on the server and in the browser. Links open in a new tab with
  `rel="noopener noreferrer"`; saved text that isn't a web address is shown as plain text.
- **Plain error messages.** API errors use one `{error, message}` shape and never
  include stack traces or internal details.

## Running it with the demo data

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node.js 26 or later.

```sh
uv sync                                   # Python dependencies
uv run python scripts/seed_demo.py        # build data/demo.db (fictional data)
cd web && npm ci && npm run build && cd ..   # install exact packages, build the dashboard
JOB_AGENT_DB=data/demo.db uv run job-agent   # serve it on http://127.0.0.1:8765
```

Open <http://127.0.0.1:8765>. A "Demo data" label shows when the demo database is in use.
Without `JOB_AGENT_DB`, the app uses `data/jobs.db`. The whole `data/` folder is ignored
by Git, so your own data is never committed.

The older Streamlit dashboard runs with:

```sh
JOB_AGENT_DB=data/demo.db uv run streamlit run app/dashboard.py
```

## Running the tests

```sh
uv run pytest                  # back end: API, security checks, repository, status rules
cd web && npm test             # dashboard: components, accessibility names, CSS rules
cd web && npm run typecheck    # TypeScript
```

Test coverage is measured on request, not on every run:

```sh
uv run pytest --cov --cov-report=term-missing   # back end; --cov-report=html writes htmlcov/
cd web && npm run coverage                       # dashboard; also writes web/coverage/index.html
```

Browser checks for layout, keyboard and contrast run by hand in headless Chrome; see
`web/scripts/browser-checks/README.md`.

The API contract (`web/openapi.json`) is generated from the back end's schemas, and the
dashboard's types are generated from it. A test fails if the contract is out of date;
regenerate it with `uv run python -m job_agent.api.openapi`.

## How it was built

Built with Claude Code, Anthropic's AI coding assistant. The work went one file at a
time: each change was proposed first and was reviewed and approved by the author before
it was written, and each commit was checked before it was made. Alongside the unit
tests, selected changes (for example the posting-URL check and keyboard-focus fixes) were
checked with manual mutation testing. A line of the fix was removed on purpose to confirm
that a test fails, then restored exactly. Some behavior was also checked in a real
browser (headless Chrome).

## Tech stack

- **Back end:** Python 3.12, FastAPI, Uvicorn, SQLite (Python's built-in `sqlite3`), pytest
- **Dashboard:** React 19, TypeScript, Vite, Vitest and Testing Library; API types
  generated with openapi-typescript; Inter and Space Grotesk fonts bundled locally
- **Tooling:** uv and npm (exact installs from lockfiles)
- **Legacy:** Streamlit (being replaced)

---

Built by Jessica Tinaza · [LinkedIn](https://www.linkedin.com/in/jessica-tinaza)
