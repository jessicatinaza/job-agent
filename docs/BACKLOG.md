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

## Stage 6 (add job, search, filters)

- **Duplicate URL.** When adding a job returns `duplicate_url`, show a message with a
  button that selects the existing job, using the error's `existing_job_id`.

## Stage 7, or whenever the posting URL is shown

- **Safe links only.** Only allow `http:` and `https:` posting URLs as links
  (no `javascript:`, `data:` or other schemes).

## Before publishing

- **Path traversal, by hand.** Run
  `curl --path-as-is http://127.0.0.1:8765/../../etc/passwd` once against a real build
  (the placeholder page hid it before). It should return the JSON 404, never file
  contents.
- **History audit.** Audit the full git history for secrets and personal data before
  the repo is ever made public or pushed. Do not push or change visibility without
  the user's explicit approval.
