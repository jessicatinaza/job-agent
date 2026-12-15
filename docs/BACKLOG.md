# Backlog

Small items noted between sessions so nothing is forgotten. Remove an item in the
commit that does it. The plan for each stage is in `CLAUDE.md` (Project status) and
the design is in `docs/DESIGN.md`.

## Stage 7c (paused)

Paused after the "Show less" focus fix (5e42085). What's left, in order, each its own
commit:

1. **Shared CSS test helpers.** Move `rule()` and `value()` from add-form-layout.test.ts
   and JobDetails.test.tsx into `src/test/css.ts`; refactor only, all tests unchanged.
   `styles/focus.test.ts` has a different `rule()` (one exact selector list) and keeps it.
2. **Overflow fixes.** `overflow-wrap: anywhere` on the panel's company, title and meta
   line and on the card title, so an unbroken 200-character name can't widen the page;
   one board column below 312px (two from 312px). One CSS-source test each, and
   DESIGN.md's layout line gains "one column on the narrowest screens".
3. **Keyboard walkthrough and one measurement pass** in headless Chrome: focus order and
   visible focus, then target sizes, text spacing, landmarks and headings, and
   input-border contrast. Report findings first; fix only the ones chosen.
4. **Browser checks in the repo.** Rebuild the clamp and overflow browser checks (the
   originals lived in session scratchpads that no longer exist), then commit them into
   `web/scripts/browser-checks/` with a short README (how to run them, the jobs.db
   guard). They covered: the 6-line clamp, its button's name, Enter and Space, the
   resize remeasure and the "Show less" focus case; and no sideways scrolling at 320,
   390, 720, 1100 and 1440px with the worst-case job. The other audit scripts are not
   planned.
5. **`docs/PARITY.md`**: one table against the Streamlit dashboard (works / differs /
   missing, with gaps marked for the removal decision), and a short note on how each
   check was run, including one line on reduced motion (the only transition is already
   gated).
6. **CLAUDE.md status update.**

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
- **Duplicate-key guard.** Fail any test where React logs 'Encountered two children with the
  same key', in src/test/setup.ts, with a positive control; own commit.

## Deferred from stage 5

- **Card age.** Consider showing days in the current stage on cards instead of days
  since the job was added (`created_at`). Needs a status-changed timestamp from the
  API for each job in `GET /api/jobs` (for example, the newest history entry's
  `changed_at`); `updated_at` isn't it, because other edits change it too.

## Ideas

- **Application materials: tailored resume and cover letter (next feature after stage 7).**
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
- **Job finding agent: find postings from public sources (after application
  materials).** On demand or on a schedule, check a configured list of sources, pull
  postings that match the person's criteria (role type, location, keywords), skip ones
  already on the board, and add them as "Found". The person still reviews every posting
  before anything is tailored or applied to. Sources are public and allowed: company job
  boards on Greenhouse, Lever and Ashby (public pages or public data feeds), company
  career pages for the person's target companies, and pasted or forwarded email alerts /
  RSS. No scraping of sites whose terms forbid it (LinkedIn, Indeed). Start small: a
  handful of target companies' public boards, no general web crawling. Until then, the
  Add job form covers manual entry. Shares its company list with the prospecting item
  below. Needs its own plan: source config, dedupe against existing jobs, tests with
  fake boards (no live network in tests), a way to see what each run found.
- **Prospecting: target companies, contacts and outreach (after application
  materials).** For any role, not only sales. Track companies the person wants to work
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

## Before publishing

- **Path traversal, by hand.** Run
  `curl --path-as-is http://127.0.0.1:8765/../../etc/passwd` once against a real build
  (the placeholder page hid it before). It should return the JSON 404, never file
  contents.
- **History audit.** Audit the full git history for secrets and personal data before
  the repo is ever made public or pushed. Do not push or change visibility without
  the user's explicit approval.
