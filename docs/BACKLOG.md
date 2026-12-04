# Backlog

Small items noted between sessions so nothing is forgotten. Remove an item in the
commit that does it. The plan for each stage is in `CLAUDE.md` (Project status) and
the design is in `docs/DESIGN.md`.

## Polish

- **Funnel legend repeats the column headers.** The legend under the funnel bar shows
  the same labels and counts as the board's column headers. Try a quieter legend first
  (smaller, muted text), then compare it against dropping the legend.
- **Timeline dots alignment.** Check that the history timeline's dots line up with
  the status text next to them.
- **Logo mark.** The bar-chart icon doesn't quite fit; try descending horizontal bars.
- **Card meta wraps at six columns.** At ~153px wide, salary ranges wrap mid-range
  ('$50K–' / '$60K') and long company names are cut. Consider putting the age on its
  own line or a shorter salary format on cards.

## Deferred from stage 5

- **Card age.** Consider showing days in the current stage on cards instead of days
  since the job was added (`created_at`). Needs a status-changed timestamp from the
  API for each job in `GET /api/jobs` (for example, the newest history entry's
  `changed_at`); `updated_at` isn't it, because other edits change it too.

## Before stage 7

- **Server-side URL check.** The API and repository accept any text as a posting URL
  (the Streamlit form could store a `javascript:` URL too). Add an http/https check in
  the repository, as its own small Python commit with tests, before stage 7 shows links.
  Rendering will still check the scheme.

## Stage 7, or whenever the posting URL is shown

- **Safe links only.** Only allow `http:` and `https:` posting URLs as links
  (no `javascript:`, `data:` or other schemes).

## Ideas

- **OTE (on-target earnings) as an optional field.** Many sales postings list base pay
  plus commission, or a single OTE figure, and the salary min/max fields only fit base
  pay. Add an optional OTE range (or single amount) to a job. This touches every layer:
  a database migration (bump `PRAGMA user_version`), the Pydantic models and repository,
  the API (`JobCreate` and the job responses), `openapi.json` and the generated types,
  the Add job form (under More details, whole non-negative numbers like the salary
  fields), and how cards and the detail panel display it. Needs its own tests and its
  own commit, and should be decided after stage 7. For now, put commission details in
  Notes.
- **Filters in the URL (maybe later).** Keep the active tile and search in the URL, so a
  reload or a bookmarked link keeps them. Today a reload starts unfiltered.

## Before publishing

- **Path traversal, by hand.** Run
  `curl --path-as-is http://127.0.0.1:8765/../../etc/passwd` once against a real build
  (the placeholder page hid it before). It should return the JSON 404, never file
  contents.
- **History audit.** Audit the full git history for secrets and personal data before
  the repo is ever made public or pushed. Do not push or change visibility without
  the user's explicit approval.
