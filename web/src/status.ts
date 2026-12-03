import type { Status } from "./api/client";

/**
 * Every status's label and color, defined once (DESIGN.md "Status colors").
 * Typed as a Record over the generated Status union, so a status added to the
 * API fails `npm run typecheck` until it is styled here. Key order is display order.
 */
export const STATUS_STYLE: Record<Status, { label: string; color: string }> = {
  found: { label: "Found", color: "var(--status-found)" },
  tailored: { label: "Tailored", color: "var(--status-tailored)" },
  approved: { label: "Approved", color: "var(--status-approved)" },
  applied: { label: "Applied", color: "var(--status-applied)" },
  interview: { label: "Interview", color: "var(--status-interview)" },
  offer: { label: "Offer", color: "var(--status-offer)" },
  rejected: { label: "Rejected", color: "var(--status-rejected)" },
  passed: { label: "Passed", color: "var(--status-passed)" },
};

export const STATUS_ORDER = Object.keys(STATUS_STYLE) as Status[];
