# Backlog

Small items noted between sessions so nothing is forgotten. Remove an item in the
commit that does it. The plan for each stage is in `CLAUDE.md` (Project status) and
the design is in `docs/DESIGN.md`.

## Polish

- **Funnel legend repeats the column headers.** The legend under the funnel bar shows
  the same labels and counts as the board's column headers. Try a quieter legend first
  (smaller, muted text), then compare it against dropping the legend.
- **Detail panel error has no error styling.** `.panel__error` (shown when a job's
  details can't load) looks like ordinary text. Add an error color or an icon, and
  check its contrast in `contrast.test.ts`.
- **Timeline dots alignment.** Check that the history timeline's dots line up with
  the status text next to them.
- **Logo mark.** The bar-chart icon doesn't quite fit; try descending horizontal bars.

## Stage 5 (next moves, Undo)

- **Card age.** Consider showing days in the current stage on cards instead of days
  since the job was added (`created_at`).
- **"Skip", not "Pass".** The button that moves a job to the `passed` status should be
  labelled "Skip".
- **Labels in server messages.** If the UI shows a server message that quotes a status,
  show the label ("Skipped"), not the stored value ("passed").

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
