import type { Status } from "./api/client";

/**
 * Every status's label, defined once. Colors live in styles/status.css, keyed by
 * data-status, so no component hard-codes one. Typed as a Record over the generated
 * Status union: a status added to the API fails `npm run typecheck` until it has a
 * label here. Key order is display order (DESIGN.md: Offer before Rejected).
 */
export const STATUS_LABEL: Record<Status, string> = {
  found: "Found",
  tailored: "Tailored",
  approved: "Approved",
  applied: "Applied",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
  passed: "Skipped", // label only: the stored value, API, CSS and tokens keep "passed"
};

export const STATUS_ORDER = Object.keys(STATUS_LABEL) as Status[];

/** Text on the button that moves a job to each status (DESIGN.md: "Move to {Status}"). */
export const MOVE_LABEL: Record<Status, string> = {
  ...(Object.fromEntries(STATUS_ORDER.map((s) => [s, `Move to ${STATUS_LABEL[s]}`])) as Record<Status, string>),
  passed: "Skip this role", // a verb, never "Pass"
};

/** The board's six columns, left to right (DESIGN.md "Layout"). */
export const BOARD_STATUSES: readonly Status[] = [
  "found", "tailored", "approved", "applied", "interview", "offer",
];

/** Shown in the Closed row below the board. */
export const CLOSED_STATUSES: readonly Status[] = ["rejected", "passed"];
