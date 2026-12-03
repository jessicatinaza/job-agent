import type { Status } from "../api/client";

/** Decorative: the status label is always shown next to it (DESIGN.md principle 3). */
export function StatusDot({ status }: { status: Status }) {
  return <span className="status-dot" data-status={status} aria-hidden="true" />;
}
