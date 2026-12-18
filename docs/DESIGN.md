# Pipeline: design spec

A dark, dense, calm job-tracker UI with one electric-lime accent. This file describes the intended look and behavior of the custom front end that replaces the Streamlit dashboard. It was derived from an interactive mockup that used only fictional demo data.

**Precedence:** where this spec conflicts with `models.py` (status transitions) or `repository.py` (counting rules), the backend wins. The UI never decides what is allowed; it asks the API.

## Principles

1. **See the whole search at a glance.** Board first, numbers second, details on demand.
2. **One accent.** Lime is reserved for the primary action, the selected item, and the Offer stage. Everything else is neutral.
3. **Color is never the only signal.** Every status shows its text label next to its color.
4. **Quiet surfaces, clear hierarchy.** Few boxes, generous spacing, large confident numbers.
5. **Local and private.** No external requests at runtime. Fonts are bundled with the app.

## Design tokens

### Color

| Token | Hex | Use |
|---|---|---|
| bg | `#0C0E12` | Page background |
| surface | `#14171D` | Cards, panels, inputs |
| surface-hover | `#1B2029` | Card hover |
| surface-inset | `#0F1218` | Buttons inside a panel |
| border | `#262B35` | Default 1px borders |
| border-strong | `#2B313C` | Panel buttons, chips |
| border-hover | `#3A4252` | Card hover border |
| border-field | `#626C7E` | Form field borders: 3:1 on every surface (WCAG 1.4.11) |
| divider | `#1E232C` | Section dividers |
| text | `#EDEFF3` | Primary text |
| text-secondary | `#A9B1BF` | Titles, descriptions |
| text-muted | `#8A93A3` | Labels, meta, captions |
| accent | `#C8F25A` | Primary button, selected outline, Offer |
| on-accent | `#0C0E12` | Text on the accent |
| selected-bg | `#222922` | Selected card and Closed item (8% accent over surface) |
| focus-ring | `#EDEFF3` | Keyboard focus ring; never the accent |
| demo-text / demo-bg / demo-border | `#F2C46B` / `#2A2212` / `#4A3B1E` | "Demo data" pill |

All text colors pass 4.5:1 against bg and surface. Keep it that way when adjusting shades.

### Status colors

Chosen to differ in lightness as well as hue. Always pair with the label.

| Status | Hex |
|---|---|
| Found | `#98A2B3` |
| Tailored | `#6EA8FE` |
| Approved | `#5EEAD4` |
| Applied | `#FACC15` |
| Interview | `#FB923C` |
| Offer | `#C8F25A` |
| Rejected | `#F87171` |
| Skipped (stored as `passed`) | `#64748B` |

Define this mapping once in the front end and reuse it everywhere: board column headers, card dots, Closed row counts, detail panel chip, move buttons, and history timeline.

### Typography

Bundle both fonts locally (no Google Fonts requests at runtime).

- **Space Grotesk** (500, 600, 700): headings and all large numbers.
- **Inter** (400, 500, 600): everything else.

| Role | Font | Size / weight |
|---|---|---|
| Page headline | Space Grotesk 700 | 52px, line-height 1.05, letter-spacing -0.02em |
| Section heading | Space Grotesk 600 | 22px |
| Panel company name | Space Grotesk 600 | 24px, letter-spacing -0.01em |
| Stat number | Space Grotesk 600 | 40px |
| Body | Inter 400 | 14 to 15px |
| Card company | Inter 600 | 13px |
| Card title, captions | Inter 400 | 12 to 13px |
| Micro meta | Inter 400 | 11px |
| Section label | Inter 500 | 12px, uppercase, letter-spacing 0.08 to 0.1em |

### Spacing, radius, borders

- Page padding: 40px horizontal. Section gaps: 24 to 36px. Component gaps: 8, 10, 12, 16px.
- Radius: cards and inputs and buttons 12px; panels and stat tiles 16px; pills and dots 999px.
- Borders: 1px solid `border`. Selected card: `accent` border on a `selected-bg` background.
- Minimum touch target: 44px height for buttons and inputs.

## Layout (designed at 1440px wide)

1. **Header** (wraps on narrow screens): logo mark and "Pipeline", the "Demo data" pill (only when the demo database is in use), the database file name (muted, 12px; the file name only, never a folder path; wraps if long), search input (max 420px), "Add job" primary button.
2. **Hero**: kicker "Job search", headline "{n} roles in motion", one summary sentence. On the right, three stat tiles: Applied, Interviews, Offers.
3. **Board and detail panel**, side by side:
   - Board (flexible): six columns (Found, Tailored, Approved, Applied, Interview, Offer), each min 150px, in one row when the board is at least 960px wide, otherwise in rows of three (at least 474px) or two (at least 312px), and one column on the narrowest screens. Below it, a "Closed" row for Rejected and Skipped jobs, with each status's count beside its heading.
   - Detail panel (340 to 360px, so six columns fit beside it at the 1,440px page width). At 1,100px and below it moves below the board.

## Components

- **Logo mark:** 32px rounded square in accent, three ascending bars in bg color.
- **Stat tile:** label (12px muted), big number, hint line (11px muted: "ever reached" or "right now").
- **Column header:** colored dot, label, count on the right; a 2px rule in the status color beneath it.
- **Job card:** a real `<button>`. Company (one line, ellipsis), title (two lines, clamped), then a meta row: arrangement and salary on the left, age ("26d") on the right. Hover: surface-hover and border-hover. Selected: selected-bg and accent border.
- **Closed row item:** 250px button: status dot, company and title (ellipsis), status label on the right. The "Closed" heading is followed by Rejected and Skipped, each with a status dot and the API's count (shown even at 0); while filtering, "{shown} of {count}" like the column headers. The counts sit outside the heading, so the region is named "Closed".
- **Empty column:** dashed border box, "Nothing here".
- **Detail panel (selected):** status chip (dot and label), company, title, meta line (arrangement, location, salary), the posting link ("View posting on {host}", opens in a new tab; saved text that isn't an http(s) address is shown as plain text, never a link), "Next moves", Undo, Details, History.
- **Details:** section label "Details", then a list of label and value pairs: Source, Contact, Email, Notes, Description. Only fields with text are shown (empty or blank ones are left out, never "None"); with none set, there is no Details section at all. Values are plain text: line breaks are kept, long words wrap anywhere, and the email is never a link. Notes and Description are clamped to 6 lines, with a "Show more" / "Show less" text button (`aria-expanded`, named "Show more of the description") shown only when the text is actually cut off; another job's text always starts collapsed.
- **Detail panel (nothing selected):** dashed box, "Select a role to see its history and what you can do next." With nothing tracked at all (the API's total is 0): "No roles yet. Use Add job to save your first one." A search or filter with no matches keeps the first text.
- **Move button:** full width, 44px, inset surface, status dot, "Move to {Status}", arrow icon right. Hover border turns accent.
- **Undo button:** transparent, bordered, undo icon, "Undo last change". Disabled (40% opacity) when the job has only its creation entry.
- **History:** vertical timeline, newest first. Dot in the status color, connecting line, status label, date, optional note beneath. The creation entry (no previous status) shows "Added to tracker" when it has no note.
- **Primary button:** accent background, on-accent text, 600 weight, 44px.
- **Focus ring:** 2px `focus-ring` outline with 2px offset on every interactive element, for keyboard focus only (`:focus-visible`). Never lime, so focus can't be mistaken for selection.

## Behavior

- **Select:** clicking a card (or Closed item) selects it: tinted background and accent border, detail panel fills. Selection persists across moves.
- **Next moves:** the list comes from the API, which applies `ALLOWED_TRANSITIONS`. A terminal status (Rejected, Offer, Skipped) shows "This is a final status. Use Undo to correct a mistake." instead of buttons.
- **Move:** moves the card to the new column, appends a history entry, and refreshes counts, headline, and summary.
- **Undo:** calls the backend's undo, which deletes the newest history entry and restores the previous status. Never offered on a job with no history beyond creation.
- **Search:** filters board cards and the Closed row by company or title, case-insensitive, as you type. While a search or tile filter is active, each column header and Closed row count shows how many of its cards are on screen out of the API's count ("3 of 9"); the headline and stat tiles stay global.
- **Add job:** opens a form in the detail panel's place: company and title required and the posting URL always visible; location, work arrangement, salary range, notes, source, contact name and email, and description optional, collapsed under "More details". A created job appears in Found, becomes selected, and its heading takes focus. Errors are shown inline in plain words, never as server text or a stack trace; a duplicate URL offers "Show the saved role".
- **Errors:** every failed request shows a readable message near the action that caused it, and leaves the UI in its previous state.

## Derived numbers (must match the backend)

- **Active ("roles in motion"):** jobs currently in Found, Tailored, Approved, Applied, or Interview.
- **Applied and Interviews tiles:** jobs that *ever* reached that status (from status history), not current status. The backend's `ever_reached_counts` is the source of truth.
- **Offers tile:** jobs currently in Offer.
- Tiles are toggle buttons that filter the board, one at a time; a tile at 0 is dimmed unless it's the active filter.
- **Interview rate:** ever interviewed divided by ever applied, rounded to a whole percent.
- **Column and Closed row counts:** current status.

Display these from API responses. Do not recompute them from the job list in the browser.

## Responsive and accessibility

- Header wraps; board columns reflow from six to three to two per row as the board narrows, and to one column on the narrowest screens; detail panel stacks under the board at 1,100px and below.
- Use real `<button>`, `<input>` with an `aria-label` or `<label>`, and `<a>` for links. No clickable divs.
- Icon-only controls get an `aria-label`; decorative SVGs get `aria-hidden="true"`.
- Text contrast 4.5:1 minimum, including small gray labels.
- Forced colors (e.g. Windows High Contrast): the selected card, the selected Closed item and the pressed stat tile get a `Highlight` border, and the tile's check icon uses `CanvasText`, so selection never depends on the accent alone.

## Reserved for later (resume features)

The detail panel gets a "Resume" section below the move buttons: the tailored resume for that job (download or preview), a comparison against the master resume, and the approve action that moves a job from Tailored to Approved. Leave vertical space and a stable structure for it. The same pattern will apply to contacts and outreach drafts.

## Privacy and the demo data

- The mockup and all screenshots use fictional data only (invented companies, example.com addresses, no real contacts).
- The "Demo data" pill shows when the app runs against the demo database. Take README screenshots in that mode, cropped to the app only.
