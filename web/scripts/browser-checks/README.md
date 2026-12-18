# Browser checks

Three checks in headless Chrome for what the jsdom tests can't see: real layout, real key
presses and real colors. They aren't part of `npm test`, the typecheck or the build; run them
by hand before and after a change to layout, focus or colors. They run against a scratch build
and a scratch copy of the demo database, never `data/jobs.db`.

## What each check proves

- **`overflow.mjs`**: with the worst-case job open (every field at its longest, long unbroken
  words), the page, the board and the detail panel never scroll sideways at 320, 390, 720,
  1100 or 1440px.
- **`clamp.mjs`**: a long description is clamped to 6 lines; its button is named "Show more of
  the description"; Enter expands it and Space collapses it with focus staying on the button;
  the button goes when a wider panel lets the text fit and comes back when it narrows again;
  and pressing "Show less" when the text then fits moves focus to the text, not the page, so
  Tab carries on from there.
- **`a11y.mjs`**: the keyboard and measurement pass, in six sections (run one by naming it):
  - `walk`: Tab through the whole page and back with Shift+Tab at 1440 and 390px. Every stop
    shows a focus ring at 3:1, is in view and isn't covered, in DOM order.
  - `flows`: where focus lands after selecting a card, Show more, Add job (open, Escape, an
    empty save, a duplicate URL), a move with a note and Undo, search and Escape, and a stat
    tile filter and Clear.
  - `measure`: no control under 24px (WCAG 2.5.8), and nothing cut off or scrolling sideways
    with WCAG 1.4.12's text spacing.
  - `structure`: landmarks and headings from Chrome's accessibility tree (report only).
  - `fields`: every form field's border at 3:1 against what's around it and its fill
    (WCAG 1.4.11).
  - `forced`: in emulated forced colors, the selected card, the selected Closed item and the
    pressed stat tile still look different from the rest.

What they can't tell you: what a screen reader says (they read the accessibility tree, not
speech), how a real Windows high-contrast theme looks (forced colors are emulated with
Chrome's palette), or anything about touch.

## Safeguards

- `serve.py` refuses, before it binds, a database not named `browser-check.db`, one inside
  `data/`, a link to `data/jobs.db` or `data/demo.db`, and the repo's own `web/dist`. It binds
  `127.0.0.1` only.
- The checks refuse a server whose database isn't `browser-check.db`, or one that reports the
  real demo database.
- Chrome runs with a throwaway profile in the system's temp folder, deleted when the check
  ends, and can resolve no host but `127.0.0.1`.
- The per-launch token stays in memory; nothing prints it.

## Before you start

- `uv sync` at the repo root, and `npm ci` in `web/`.
- Node 26 or later, as `web/package.json` requires.
- Chrome or Chromium, and `CHROME_PATH` set to its binary. For example, on macOS:
  `export CHROME_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"`;
  on Linux, whatever `which chromium` or `which google-chrome` prints.
- `data/demo.db`. If it's missing: `uv run python scripts/seed_demo.py`.

## How to run them

Terminal 1, at the repo root:

```sh
# 1. A scratch folder
SCRATCH=$(mktemp -d)

# 2. A copy of the demo database, with the one name the checks accept
cp data/demo.db "$SCRATCH/browser-check.db"

# 3. A build in the scratch folder (never web/dist)
(cd web && npm run build -- --outDir "$SCRATCH/dist")

# 4. The server; it runs until Ctrl-C
uv run --frozen --offline python web/scripts/browser-checks/serve.py \
  --db "$SCRATCH/browser-check.db" --dist "$SCRATCH/dist"
```

Terminal 2, at the repo root, once terminal 1 shows `Browser checks: browser-check.db at
http://127.0.0.1:8765`:

```sh
# 5. One check
node web/scripts/browser-checks/overflow.mjs; echo "exit $?"
node web/scripts/browser-checks/clamp.mjs; echo "exit $?"
node web/scripts/browser-checks/a11y.mjs; echo "exit $?"        # all sections
node web/scripts/browser-checks/a11y.mjs fields; echo "exit $?" # one section
```

Give each check a fresh copy: the checks write to the database (`overflow.mjs` and
`clamp.mjs` each add a job, and `a11y.mjs` moves a job and undoes it), and `a11y.mjs` picks
its cards from what's there. Between checks, stop the server with Ctrl-C in terminal 1, then
repeat steps 2 and 4.

```sh
# 6. Clean up, in terminal 1 after Ctrl-C
[ -n "$SCRATCH" ] && rm -rf -- "$SCRATCH"
```

To use another port, pass `--port N` to `serve.py` and set `CHECK_PORT=N` for the checks.

## Exit codes and a clean result

Every check exits 0 when clean, 1 with findings and 2 when it couldn't run (no server, the
wrong database, no `CHROME_PATH`, a timeout). A setup problem prints a line starting
`browser-checks:` or `serve.py:` that says what to fix.

- **`overflow.mjs`**: five rows, each `ok`, then `no sideways overflow at any width`. The
  `wider than their box` lines are context, not failures: the card's one-line company
  (`job-card__company`), the `visually-hidden` labels (screen-reader text in a 1px box) and the
  other intended ellipses and clamps appear there while the page itself doesn't scroll. Only a row marked `OVERFLOW` fails.
- **`clamp.mjs`**: nine `ok` lines (1, 2, 3a, 3b, 4a, 4b, 5a, 5b, 5c), then `the clamp works at
  both widths`. If a layout change means the description is no longer cut off at 1440px, or
  still cut off at 1000px, it stops with exit 2 and says whether to make `DESCRIPTION` longer
  or shorter.
- **`a11y.mjs`**: ends with `0 flagged`. Lines marked `<<` or `CHECK` are findings. These are
  expected and not counted:
  - `skip` lines: the data has nothing to try. With the demo data, no job has a Show more
    button, so that flow is skipped; `clamp.mjs` covers it.
  - `(intended)` lines under text spacing: the deliberate ellipses, clamps and
    `visually-hidden` text.
  - the `below 44px` list: the project's own touch-target bar, not WCAG's (see "Field
    height (C3)" in `docs/BACKLOG.md`).
  - the whole `structure` section, which is report only: Chrome lists headings in its own
    node order, so a `(skips from hN)` note there can be a false alarm.

## README screenshots

`screenshots.mjs` isn't a check: it captures the three images in `docs/screenshots/` from the
fictional demo data, at 2x. It's the one script here that reads the real `data/demo.db`,
because only that file shows the "Demo data" pill (`docs/DESIGN.md` asks for it). It refuses
unless the server reports the demo database, never saves anything, and writes only to a
folder you name outside the repo. It exits 0 when the three PNGs are written and 2 when it
couldn't run.

Terminals 1 and 2, at the repo root (the API on the demo database, and the current source):

```sh
JOB_AGENT_DB=data/demo.db uv run job-agent --dev
(cd web && npm run dev)
```

Terminal 3, at the repo root:

```sh
shasum -a 256 data/demo.db                     # note it; it shouldn't change
SHOTS=$(mktemp -d)
CHECK_PORT=5173 node web/scripts/browser-checks/screenshots.mjs "$SHOTS"; echo "exit $?"
shasum -a 256 data/demo.db
```

Look at the PNGs in `$SHOTS` before copying them into `docs/screenshots/`.
