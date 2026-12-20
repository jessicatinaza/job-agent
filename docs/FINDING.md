# Job finding: plan

Status: planned, not built. This is the agreed design for finding postings; the build
order is at the end. Every API detail, model name and price below is **unverified** until
confirmed in a trial run, and each trial network fetch is approved first.

## Goal

The person sets constraints (role types, locations, things to avoid), and one "Find jobs"
action returns matching postings into the Found column for review. Two sources share the
same checks: a **company watch** (public job-board feeds, no AI) and an **AI-assisted role
search**. Nothing is ever applied to or sent; every posting is reviewed by the person.

## Principles

- The AI only suggests web addresses. The app fetches and checks every page itself, and
  page text is never sent back to the AI.
- "No longer listed" is a fact about the posting, not a status. Status rules in
  `models.py` don't change, and nothing is hidden or deleted.
- Outside requests happen only when the person presses a button (token-protected POST).
- No live network in tests; feeds and pages are fictional fixtures.

## Sources

1. **Company watch** (first). A list of companies the person follows, read from their
   public job-board feeds: Greenhouse first, then Lever and Ashby.
2. **Role search** (second). One request to Anthropic's Messages API with the web search
   tool, limited by `allowed_domains` to job-board hosts. Default model Sonnet 5.5, with
   Opus as a setting (unverified ids). Defaults: 15 results and 5 searches per run. An
   estimated cost is shown before each run, and actual usage is recorded after it.

Never used: LinkedIn, Indeed, Glassdoor or ZipRecruiter (blocked in code), logins,
cookies, CAPTCHA solving or a headless browser.

## Company watch

- **Finding the board** from a careers link: `boards.greenhouse.io/{token}`,
  `job-boards.greenhouse.io/{token}` or an embed link with `for={token}`; later
  `jobs.lever.co/{site}` (EU: `jobs.eu.lever.co`) and `jobs.ashbyhq.com/{name}`. The feed is
  read once to confirm ("Greenhouse · 23 open roles") before the company is saved. A
  custom careers page can later be checked once, on request, for links to those boards;
  otherwise the company shows "Board not supported: check by hand".
- **Greenhouse feed (trial fetches, 2026-12-19):** the list endpoint returns the whole
  board in one response, with `meta.total`. Links can be on the company's own domain
  (`…/jobs/search?gh_jid=…`), which doesn't name the token, so the form also takes the
  token itself. An unknown token gets 404 with `{"status":404,"error":"Job not found"}`.
  A single job includes `content`, its HTML escaped once as entities.
- **Each check** compares the feed with the last snapshot: new posting ids are saved as
  New, ones still there get a new "last seen", missing ones get `removed_at` ("No longer
  listed"), and ones that come back are cleared.
- **Outage guard:** a failed check marks nothing removed, and an empty feed marks
  nothing removed until a second check in a row is also empty.
- **Last posted:** the newest date the feed gives, else the newest "first seen"
  (labelled as such). Greenhouse's list gives `first_published`; slice 1 still shows
  first seen, and storing the date waits for a later migration.
- **Adding:** in the first slice, each posting has "Add to board", which makes a Found job
  with the full posting text. With constraints, matching postings are added
  automatically and the rest stay in the company view.

## Verification (role search results)

For every search result: check the address (the existing URL rule plus the outbound
guard); for a known board, read the posting from the board's API (404 means gone);
otherwise fetch the page and look for a schema.org `JobPosting` block and closed-posting
phrases; extract plain text (capped); re-check the constraints locally against the real
text. Results are added as Found, recorded as already on the board, or listed in the run
report as "couldn't verify" with the reason, an Open posting link and "Add anyway", which
opens the Add job form filled in.

## Constraints

One row in the database (`data/`, never committed): role types (SDR/BDR, GTM Engineer,
Customer Success, Implementation, plus custom), each with editable title keywords;
locations; work arrangements; things to avoid (title words, phrases, companies); posted
within N days; results and searches per run. Edited in a Search settings panel that
shows exactly what text the role search would send. One local matcher decides for both
sources.

## Freshness

Jobs from a source show "last seen" and "No longer listed" when their posting disappears;
nothing is hidden. A Re-check button runs the verifier on one job: it updates the seen
dates, fills the description only when it's empty, and never changes the status. Manual
jobs are "not tracked" until their first re-check.

## Data model

**Slice 1 (schema version 2; adds tables only, `jobs` unchanged):**

- `watched_companies`: id, name, board_kind (greenhouse, lever or ashby), board_token,
  careers_url, created_at, last_checked_at, last_check_error, empty_checks;
  unique (board_kind, board_token).
- `board_postings`: id, company_id, external_id, title, location, url, first_seen_at,
  last_seen_at, removed_at, job_id (set to empty if the job is deleted);
  unique (company_id, external_id); each job links to at most one posting.

**Later:** on `jobs`, `listing_state`, `last_seen_at`, `last_checked_at`, `posting_key`
(unique) and `url_key` (a normalized address for duplicate checks); `search_settings`;
`find_runs` and `run_results` for run history and usage.

**Migration:** each version step runs in one transaction and ends by setting
`PRAGMA user_version`. Holding the write lock, it first copies a file database to
`data/backups/`. Tests build the old version from a frozen copy of its schema. The real
database is migrated only after the person approves that commit, with the backup shown
first.

## What the app can't detect, and how it says so

- **Always-open postings** ("General Application", or listed for a long time) are
  labelled as possibly always open, never as fake.
- **Reposts** under a new id look new; the same title at the same company within 30 days
  gets "possibly a repost".
- **Workday, iCIMS, custom and JavaScript-built pages** have no feed or no readable
  content; they're shown as "not supported" or "couldn't verify", with the reason.
- **Feeds and pages can disagree** for a while. The run report says what a check can't
  tell, and every label carries its reason.

## Terms and etiquette

- Only the boards' public posting APIs and pages a person or a search pointed to. Each
  vendor's terms are confirmed and noted here before that source is built.
- Greenhouse (checked 2026-12-19): the Job Board API's GET endpoints are documented as
  public, with no authentication; the only stated limit is "Requests may be rate limited
  for security and traffic reasons." `robots.txt` on boards-api.greenhouse.io disallows
  only `/embed/`. greenhouse.com/legal links no website, API or job-board terms for the
  public (its "Terms of service" link leads back to that page), and its subscription
  agreement covers paying customers only. No published document addresses programmatic
  access or reuse of posting data, so this source is built on the public API with the
  limits below.
- Blocked sites are refused by the fetcher itself (`BLOCKED_SITES` in
  `finding/fetch.py`) for every address, redirect and `robots.txt` request: a host
  is refused if any part of its name is linkedin, indeed, glassdoor or ziprecruiter,
  which covers country domains too. The list grows only by a code change with a
  test; it isn't a setting.
- `robots.txt` is honored for every fetch, cached for each host for a day.
- An honest, generic User-Agent (`job-agent/0.x (personal job tracker)`), with no name
  or email.
- One request at a time in the whole app, at least a second apart per host;
  `Retry-After` and backoff on 429 or 503; 10-second timeouts and a 2 MB cap; checks on
  demand only.

## Security

- All outside requests are made by the server; the browser's CSP stays `'self'`.
- Outbound guard: http(s) on the scheme's own port (80 or 443) only, public addresses
  only (no loopback, private or link-local), no IP-address hosts, the connection goes to
  the address that was checked, and every redirect is re-checked (at most 3).
- Fetched text is stripped of HTML, capped, stored and shown as plain text.
- **API key:** `ANTHROPIC_API_KEY` or an `ant auth login` profile, never entered in the
  UI, stored in the database, returned by the API or logged. `/api/session` reports only
  whether AI search is available. SDK errors become fixed `ErrorOut` messages. Tests
  check that a dummy key never appears in responses or logs and scan tracked files for
  `sk-ant-`.
- Cost limits enforced on the server: searches per run, result cap, `max_tokens`.
- The README's "no requests outside your computer" line changes to list exactly when and
  where the app makes outside requests.

## Privacy: what the role search sends

Only the constraints (role types, keywords, locations, things to avoid, the date window).
Never the resume, notes, contacts or saved jobs; duplicate checks run on the machine. The
search terms pass from Anthropic to its search provider.

## Later, not designed here

- **Profile:** a master resume and a list of facts the person approved, kept in
  `data/profile/` and never committed. It may suggest constraints for the person to
  approve, and it feeds fit scoring together with each job's saved description. The AI
  client module, the "what's sent" preview and the usage records are written so that
  fit scoring can reuse them.
- **News signals** (funding, layoffs, leadership changes) for prospecting would need a
  news source whose terms allow automated use, matching news to companies, a
  `company_signals` table, and a "what's sent" disclosure if AI is used.

## Build order

1. **Slice 1 (company watch, Greenhouse only):** the migration; the repository; the
   Greenhouse reader; the guarded fetcher; the watch logic and API; generated types and
   client; the Companies view with Check now and Add to board; docs. Trial fetches
   (Greenhouse API docs, its `robots.txt`, one public feed) come before the Greenhouse
   reader.
2. **Rest of phase 1:** Lever and Ashby, the constraints panel with automatic matching,
   run history, freshness on jobs with Re-check, badges on board cards, Detect for
   careers pages, pausing and removing companies.
3. **Phase 2 (role search):** the verifier, the AI search module with a fake client in
   tests, key handling, the cost estimate before each run, and the preview of what's sent.

## Unverified until the trial

Lever and Ashby endpoints, fields and terms (Greenhouse was checked; see above);
Anthropic model ids, prices and the per-search fee; the web search tool version,
`allowed_domains` behavior, and whether structured output works with web search.
