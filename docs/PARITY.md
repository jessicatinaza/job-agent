# Parity: the new dashboard and the Streamlit one

This compares the new dashboard (`web/`, served by the local API) with the older Streamlit
dashboard (`app/dashboard.py`), feature by feature, so the person can decide whether the
Streamlit dashboard can be removed. The decision is theirs: `CLAUDE.md` says to ask before
removing it, and nothing here removes or changes it. Compared at commit `7ff986f`, with
the fictional demo data only.

## Summary

The Streamlit dashboard has 21 features. In the new dashboard, 12 work the same way,
8 work differently and 1 is missing. Six gaps (G1–G6, below) are open decisions: two come
from the missing feature (G1 and G2, both from S13), three are parts of features that work
differently (G3, G4 and G5), and one is a set of filters the new dashboard replaces with
other views (G6).

## Feature by feature

Each row has one verdict: **Works** (the same feature), **Differs** (the same need, met
another way; a missing part is noted with its gap number) or **Missing**.

| # | Streamlit feature | New dashboard | Verdict | Where |
|---|---|---|---|---|
| | **Header** | | | |
| S1 | Title "Job application tracker" | Logo and "Pipeline"; the headline is "{n} roles in motion" | Differs | `Header.tsx`, `Hero.tsx` |
| S2 | "Demo data" badge on the demo database | "Demo data" pill, from the API | Works | `Header.tsx` |
| S3 | Database file name (never the path) | The same, file name only | Works | `Header.tsx` |
| | **Adding a job** | | | |
| S4 | Add job form: company, title and posting URL; the other fields under a collapsed "More details" | The same fields and split; the form takes the detail panel's place instead of a sidebar | Works | `AddJobForm.tsx`, `addJob.ts` |
| S5 | After an add: the form clears, the new job is selected, a success message | The form closes, filters clear, the new job is selected and its heading focused; the add is announced | Works | `App.tsx` |
| S6 | A failed add shows the error and keeps what was typed | Errors inline beside each field; a duplicate URL offers "Show the saved role"; the draft is kept | Works | `AddJobForm.tsx` |
| | **Counts and filters** | | | |
| S7 | Six count cards: Tracked, Applied and Interviews (ever reached, with "N active"), Offers, Rejections, Passed | Three tiles (Applied, Interviews, Offers); the total is in the summary sentence, Rejected and Skipped in the funnel legend and the Closed row, current interviews in the Interview column (gap G6) | Differs | `Hero.tsx`, `Funnel.tsx`, `Board.tsx` |
| S8 | Each card filters the list; the active card is marked (filled, check, icon), and a card at 0 is disabled | Tiles filter the board; the pressed tile has a check and the selected look (Highlight in forced colors); a tile at 0 is dimmed | Works | `Hero.tsx`, `Hero.css` |
| S9 | "Filter by status" dropdown, for any current status | No dropdown: each status has its own board column, and search filters by company or title | Differs | `Board.tsx`, `Header.tsx`, `filters.ts` |
| S10 | "Showing N jobs that reached X" | "Showing N roles that reached X, matching "…"." | Works | `FilterBar.tsx`, `filters.ts` |
| S11 | "Clear filter" button | "Clear filters", which also puts focus in search | Works | `FilterBar.tsx`, `App.tsx` |
| | **The job list** | | | |
| S12 | Jobs table: company, title, status, base salary, Updated date, link | Cards: company, title, arrangement and salary, and the age since the job was added; the status is the column; the link is in the detail panel (gap G3) | Differs | `Board.tsx`, `format.ts`, `PostingLink.tsx` |
| S13 | Built into the table: sort by column, search, CSV download | Not there: no sorting and no export (gaps G1, G2); search is in the header instead | Missing | — |
| S14 | Empty states: no jobs yet, no jobs in this status | "No roles yet. Use Add job…", "Nothing here" per column, "No roles match these filters." | Works | `DetailPanel.tsx`, `Board.tsx`, `filters.ts` |
| | **One job** | | | |
| S15 | A dropdown to pick the job, limited to the filtered list | Click its card or Closed item; the selection stays through moves and refreshes | Differs | `Board.tsx`, `App.tsx` |
| S16 | Current status, and "arrangement · location · salary" | Status chip and the same line, with the same rule for a repeated location | Works | `DetailPanel.tsx`, `format.ts` |
| S17 | Move: a "Move to" dropdown, an optional note, "Update status" | One button per allowed move, with the optional note above them | Differs | `NextMoves.tsx` |
| S18 | "…is a final status. Use Undo to correct a mistake." | The same sentence | Works | `NextMoves.tsx` |
| S19 | "Undo last change (From → To)", disabled when there's nothing to undo | "Undo last change" with "Back to {status}"; disabled the same way; the From → To pair isn't shown (gap G5) | Differs | `NextMoves.tsx` |
| S20 | Messages after a move or undo, and errors (including a busy database) | "Moved to X." and "Undone: back to X." announced; errors shown beside the action | Works | `NextMoves.tsx` |
| | **History** | | | |
| S21 | History tab with a count; a table of When (date and time), From, To and Note ("Added to tracker") | A timeline, newest first: status, date and note ("Added to tracker"); no time of day, no From and no count (gap G4) | Differs | `DetailPanel.tsx`, `format.ts` |

## Only in the new dashboard

- A board with a column per status and counts, and a Closed row for Rejected and Skipped
  (stored as `passed`). While filtering, column counts read "3 of 9".
- The funnel bar and legend (`docs/BACKLOG.md` proposes removing the legend).
- A headline with the active count, and a summary with the total, applications and the
  interview rate.
- Search by company or title; Escape clears it.
- A Details section with source, contact, email, notes and description (clamped to 6
  lines). The Streamlit dashboard never shows these again after a job is added.
- The posting link, named by its host and opened safely in a new tab; saved text that
  isn't a web address is shown as text.
- Card age ("26d").
- A refresh when the tab is shown again, keeping the last good data if a refresh fails.
- Keyboard and screen-reader support: managed focus after every action, polite
  announcements, a focus ring on every control, field borders at 3:1 and forced-colors
  support.

## Gaps for the removal decision

All open: the person decides each one (add it, accept the difference, or move it to
`docs/BACKLOG.md`).

| Gap | What the new dashboard doesn't have | From | Decision |
|---|---|---|---|
| G1 | Export the list as CSV | S13 | Open |
| G2 | Sort the list by a column | S13 | Open |
| G3 | An "Updated" date in the list (related: "Card age" in `docs/BACKLOG.md`) | S12 | Open |
| G4 | The time of day, the From status and a count in History | S21 | Open |
| G5 | The From → To pair on Undo | S19 | Open |
| G6 | Tracked, Rejections and Passed as filters (the Closed row already lists Rejected and Skipped) | S7 | Open |

## How it was checked

- **Streamlit dashboard:** read from `app/dashboard.py` in full; it was not run. The
  table's built-in sorting, search and CSV download (S13) come from `st.dataframe`'s known
  behavior, not from a run.
- **New dashboard:** read from `web/src/`, with `npm test` (440 tests in 27 files) and
  `uv run pytest` (529 tests) passing at `7ff986f`.
- **Browser checks:** the new dashboard was checked in headless Chrome with
  `web/scripts/browser-checks/` (`overflow.mjs`, `clamp.mjs`, `a11y.mjs`), served by
  `serve.py` from a scratch build of `7ff986f` and a fresh scratch copy of the demo
  database for each check; all three exited 0 (`a11y.mjs`: 0 flagged).
- **Reduced motion:** the only CSS transition (the "More details" chevron,
  `AddJobForm.css`) runs only under `prefers-reduced-motion: no-preference`; there are no
  animations.
