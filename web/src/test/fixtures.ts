// Fictional data only. Timestamps use the API's real format (checked against the demo
// database): ISO 8601 UTC ending in "Z", with microseconds on changes made in the app.
import type { Job, JobDetail, Status, StatusChange, StatusCounts } from "../api/client";
import { LIMITS } from "../addJob";

export const NOW = new Date("2026-12-03T12:00:00Z");

export const counts = (o: Partial<StatusCounts> = {}): StatusCounts => ({
  found: 0, tailored: 0, approved: 0, applied: 0, interview: 0, offer: 0, rejected: 0, passed: 0, ...o,
});

export function makeJob(o: Partial<Job> & Pick<Job, "id">): Job {
  return {
    company: `Company ${o.id}`,
    title: "Account Executive",
    status: "found",
    created_at: "2026-11-07T12:00:00Z",
    updated_at: "2026-11-21T09:14:03.482117Z",
    url: null,
    location: null,
    work_arrangement: null,
    salary_min: null,
    salary_max: null,
    source: null,
    contact_name: null,
    contact_email: null,
    description: null,
    notes: null,
    ...o,
  };
}

export function change(
  id: number,
  to: Status,
  from: Status | null,
  at: string,
  note: string | null = null,
): StatusChange {
  return { id, to_status: to, from_status: from, changed_at: at, note };
}

export function detailFor(job: Job, history?: StatusChange[]): JobDetail {
  return {
    job,
    history: history ?? [change(job.id * 100, "found", null, job.created_at)],
    next_statuses: [],
    undoable: null,
  };
}

/** `seed` repeated and cut to exactly `length` characters: one "word" with no spaces. */
function unbroken(seed: string, length: number): string {
  return seed.repeat(Math.ceil(length / seed.length)).slice(0, length);
}

const PARAGRAPH = "Own the full sales cycle with mid-market customers and work closely with product.\n\n";

/** Paragraphs with blank lines between them, plus one 300-character unbroken token, cut to `length`. */
function longText(length: number): string {
  const token = unbroken("Northwind", 300);
  return `${PARAGRAPH}${token}\n\n${PARAGRAPH.repeat(Math.ceil(length / PARAGRAPH.length))}`.slice(0, length);
}

const POSTING_PREFIX = "https://careers.example.com/jobs/";
const EMAIL_DOMAIN = "@example.com";

/**
 * The longest job the API accepts: every text field at its limit (LIMITS, which a test checks
 * against web/openapi.json), with no spaces in the short fields so nothing can wrap at a word
 * break, and the widest salary range. Used to check that nothing overflows. Fictional.
 */
export const WORST_CASE: Job = makeJob({
  id: 901,
  status: "interview",
  company: unbroken("Northwind", LIMITS.company),
  title: unbroken("AccountExecutive", LIMITS.title),
  url: POSTING_PREFIX + unbroken("account-executive-", LIMITS.url - POSTING_PREFIX.length),
  location: unbroken("Lisbon", LIMITS.location),
  work_arrangement: "hybrid",
  salary_min: 1_200_000,
  salary_max: 999_999_999,
  source: unbroken("Referral", LIMITS.source),
  contact_name: unbroken("Alexandra-Marie-", LIMITS.contact_name),
  contact_email: unbroken("pat.rivera", LIMITS.contact_email - EMAIL_DOMAIN.length) + EMAIL_DOMAIN,
  notes: longText(LIMITS.notes),
  description: longText(LIMITS.description),
});
