# Backlog

Small items noted between sessions so nothing is forgotten. Remove an item in the
commit that does it. The plan for each stage is in `CLAUDE.md` (Project status) and
the design is in `docs/DESIGN.md`.

## Polish

- **Timeline dots alignment.** Check that the history timeline's dots line up with
  the status text next to them.
- **Logo mark.** The bar-chart icon doesn't quite fit; try descending horizontal bars.
- **Card meta wraps at six columns.** At ~153px wide, salary ranges wrap mid-range
  ('$50K–' / '$60K') and long company names are cut. Consider putting the age on its
  own line or a shorter salary format on cards.
- **Duplicate-key guard.** Fail any test where React logs 'Encountered two children with the
  same key', in src/test/setup.ts, with a positive control; own commit.
- **Remove the status legend.** Remove the colored status bar and the status counts under
  the hero, since the counts already appear in the column headers.
- **Test coverage.** Measure coverage for the back end and the dashboard (for example
  pytest-cov and @vitest/coverage-v8). Check what's already installed first, and propose
  the dev dependencies, config and commands before installing anything.

## From the 7c accessibility pass

- **Skip link (K1).** Selecting a card keeps focus on it, so reaching the panel takes up to
  16 Tab presses with the demo data; add a "Skip to job details" link, or move focus on select.
- **Field height (C3).** Text fields and the select are 40px tall, under the project's 44px
  `--touch-target` (WCAG's 24px is met); raise them, or note 40px for fields in DESIGN.md.
- **Region landmarks (M1).** 13 `region` landmarks (each column, Closed, Next moves, History…)
  crowd the landmark list; keep names on the major sections only (Board tests use the role).
- **Asides inside main (M2).** The job details and Add job `<aside>`s sit inside `<main>`, so
  they aren't top-level landmarks; allowed, but moving them needs a layout change.
- **DESIGN.md surface descriptions.** The token table gives `surface` to "inputs" and
  `surface-inset` to "Buttons inside a panel", but every field fills with `surface-inset`.

## Deferred from stage 5

- **Card age.** Consider showing days in the current stage on cards instead of days
  since the job was added (`created_at`). Needs a status-changed timestamp from the
  API for each job in `GET /api/jobs` (for example, the newest history entry's
  `changed_at`); `updated_at` isn't it, because other edits change it too.

## Ideas

Decided order after stage 7: the small items in Polish (remove the status legend, test
coverage), then job finding, fit scoring, application materials, and prospecting last
and optional. OTE and filters in the URL aren't placed yet.

- **Job finding agent: find postings from public sources (next feature).** On demand or
  on a schedule, check a configured list of sources, pull postings that match the
  person's criteria (role type, location, keywords), skip ones already on the board, and
  add them as "Found", with the full posting text saved in each job's description. The
  person still reviews every posting before anything is tailored or applied to. Sources
  are public and allowed: company job boards on Greenhouse, Lever and Ashby (public pages
  or public data feeds), company career pages for the person's target companies, and
  pasted or forwarded email alerts / RSS. No scraping of sites whose terms forbid it
  (LinkedIn, Indeed). Start small: a handful of target companies' public boards, no
  general web crawling. Until then, the Add job form covers manual entry. Shares its
  company list with the prospecting item below. Needs its own plan: source config, dedupe
  against existing jobs, tests with fake boards (no live network in tests), a way to see
  what each run found.
- **Fit scoring (after job finding).** An AI-assisted rating of how well each saved
  posting fits the person's criteria, from the description stored on the job: Strong,
  Maybe or Weak, each with a short reason, so the best matches are reviewed first. Advice
  only: it never moves, hides or deletes a job. Needs its own plan before building,
  covering the API key (kept locally, never in the repo), cost, and what text is sent to
  the AI service.
- **Application materials: tailored resume and cover letter (after fit scoring).**
  One feature with three inputs: a master resume, a short "career context" note the
  person writes once (the true background behind gaps or short stints, and how they want
  it framed), and the job description stored on the job. It drafts a tailored resume and
  a short cover letter (about 150 to 250 words) per job, saved with that job so each
  application keeps the version that was sent. Rules: never fabricate; nothing is used
  until it's reviewed; the review screen shows what changed from the master resume and
  flags any claim in the letter that can't be traced to the resume or the career-context
  note. The career-context note is private and the person decides what goes in it. Keep
  the API key out of Git. Needs its own plan before building: a technical design doc
  (`docs/APPLICATION_MATERIALS.md`: prompt and guardrail design, storage with a
  migration, export), a DESIGN.md section and an approved mockup of the review screen,
  and tests with a fake model so nothing calls a real API in the test suite.
- **Prospecting: target companies, contacts and outreach (last, optional).** For any
  role, not only sales. Track companies the person wants to work
  for (status: researching, contacted, replied, referral, applying), the people at them
  (name, role, where found), and an outreach log (messages, dates, follow-up reminders).
  Drafts of outreach messages are written from the person's real background and reviewed
  by them; the tool never sends anything itself. Contacts are entered by hand: the
  person copies details they can already see (e.g. from a LinkedIn profile) into an
  add-contact form with a paste-notes box. The tool never accesses LinkedIn, never opens
  profile links, and never uses browser automation on such sites. Research is limited to
  public company information (company site, news, funding, hiring); the agent does not
  look up personal details about an individual beyond what the person pasted. Store
  minimal data (name, role, company, link, the person's own notes), not full copies of
  profiles. Drafts may only use facts from the pasted notes, the company research, or
  the person's real background; never invent shared history. Offer a short version for
  connection-note character limits. Contact data is other people's personal data: keep
  it local, out of any public repo, and use fictional contacts in the demo data. Differs
  from existing hosted tools and browser extensions (networking CRMs, extensions that
  capture profiles and find emails): local-first, human-sent only, no scraping, and one
  system with the job board and tailored materials. Its target company list can feed the
  job finding agent. Needs its own plan: new tables and migration, API, a view alongside
  the board, tests with fake data.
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
