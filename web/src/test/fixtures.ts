// Fictional data only. Timestamps use the API's real format (checked against the demo
// database): ISO 8601 UTC ending in "Z", with microseconds on changes made in the app.
import type { Job, JobDetail, Status, StatusChange, StatusCounts } from "../api/client";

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
