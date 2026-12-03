import type { CSSProperties } from "react";

import type { StatusCounts } from "../api/client";
import { STATUS_LABEL, STATUS_ORDER } from "../status";
import { StatusDot } from "./StatusDot";
import "./Funnel.css";

/** One segment per status with a nonzero count; widths come from CSS flex-grow.
 *  The bar is decorative: the legend carries the same numbers as text. */
export function Funnel({ counts }: { counts: StatusCounts }) {
  const nonzero = STATUS_ORDER.filter((status) => counts[status] > 0);
  return (
    <section className="funnel" aria-labelledby="funnel-heading">
      <h2 id="funnel-heading" className="section-label">
        Current status
      </h2>
      <div className="funnel__bar" aria-hidden="true">
        {nonzero.map((status) => (
          <span
            key={status}
            className="funnel__segment"
            data-status={status}
            // The only inline style: a data value can't live in a static stylesheet.
            style={{ "--count": counts[status] } as CSSProperties}
          />
        ))}
      </div>
      <ul className="legend">
        {STATUS_ORDER.map((status) => (
          <li key={status} className="legend__item">
            <StatusDot status={status} />
            <span>{STATUS_LABEL[status]}</span>
            <span className="legend__count">{counts[status]}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
