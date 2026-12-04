import type { Job, WorkArrangement } from "./api/client";

/** Compact dollars, as in the Streamlit dashboard: 50000 → $50K, 52500 → $52.5K, 1200000 → $1.2M. */
export function money(amount: number): string {
  for (const [size, suffix] of [[1_000_000, "M"], [1_000, "K"]] as const) {
    if (amount >= size) return `$${(amount / size).toFixed(1).replace(/\.0$/, "")}${suffix}`;
  }
  return `$${amount}`;
}

/** One readable salary range, or null when there is none (never "null" or "None"). */
export function salaryText(low: number | null, high: number | null): string | null {
  if (low !== null && high !== null) return low === high ? money(low) : `${money(low)}–${money(high)}`;
  if (low !== null) return `${money(low)}+`;
  if (high !== null) return `Up to ${money(high)}`;
  return null;
}

export const ARRANGEMENT_LABEL: Record<WorkArrangement, string> = {
  remote: "Remote",
  hybrid: "Hybrid",
  onsite: "Onsite",
};

/** Card meta: arrangement and salary (DESIGN.md "Job card"). */
export function cardMeta(job: Job): string {
  const arrangement = job.work_arrangement && ARRANGEMENT_LABEL[job.work_arrangement];
  return [arrangement, salaryText(job.salary_min, job.salary_max)].filter(Boolean).join(" · ");
}

/** Panel meta: arrangement, location, salary. A location equal to the arrangement
 *  ("Remote" twice) is shown once, as in the Streamlit dashboard. */
export function detailMeta(job: Job): string {
  const arrangement = job.work_arrangement && ARRANGEMENT_LABEL[job.work_arrangement];
  const location =
    job.location && job.location.toLowerCase() !== arrangement?.toLowerCase() ? job.location : null;
  return [arrangement, location, salaryText(job.salary_min, job.salary_max)].filter(Boolean).join(" · ");
}

/**
 * The API's timestamps: ISO 8601 in UTC, e.g. "2026-11-03T17:00:00Z" or, for changes made in
 * the app, with microseconds: "2026-12-03T01:49:17.113246Z". JavaScript only guarantees parsing
 * up to milliseconds, so the fraction is cut to 3 digits before Date.parse. Anything that
 * doesn't match returns null instead of being guessed at.
 */
const TIMESTAMP = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})$/;

export function parseTimestamp(text: string): Date | null {
  const match = TIMESTAMP.exec(text);
  if (!match) return null;
  const [, base, fraction = "", zone] = match;
  const millis = Date.parse(`${base}.${fraction.padEnd(3, "0").slice(0, 3)}${zone}`);
  return Number.isNaN(millis) ? null : new Date(millis);
}

const DAY_MS = 86_400_000;

/** Whole days from `createdAt` to `now`; never negative; null if the timestamp is unreadable. */
export function ageDays(createdAt: string, now: Date): number | null {
  const created = parseTimestamp(createdAt);
  if (created === null) return null;
  return Math.max(0, Math.floor((now.getTime() - created.getTime()) / DAY_MS));
}

const DATE_FORMAT = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" });

/** "Nov 7, 2026", in the viewer's time zone; "—" if the timestamp is unreadable. */
export function formatDate(text: string): string {
  const date = parseTimestamp(text);
  return date === null ? "—" : DATE_FORMAT.format(date);
}
