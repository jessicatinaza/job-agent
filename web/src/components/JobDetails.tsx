import { useId } from "react";

import type { Job } from "../api/client";
import { detailFields } from "../format";
import { ClampedText } from "./ClampedText";
import "./JobDetails.css";

export const DETAILS_HEADING = "Details";

/**
 * The saved fields the meta line doesn't show (source, contact, email, notes, description),
 * all as plain React text: nothing here is ever HTML or a link, the email included. Long
 * fields are clamped with "Show more". With no field set, it renders nothing at all, so
 * there's never a "Details" heading over an empty list.
 */
export function JobDetails({ job }: { job: Job }) {
  const headingId = useId();
  const fields = detailFields(job);
  if (fields.length === 0) return null;
  return (
    <section className="panel__section details" aria-labelledby={headingId}>
      <h3 id={headingId} className="section-label">
        {DETAILS_HEADING}
      </h3>
      <dl className="details__list">
        {fields.map(({ key, label, value, long }) => (
          <div key={key} className="details__row">
            <dt className="details__label">{label}</dt>
            <dd className="details__value">{long ? <ClampedText text={value} label={label} /> : value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
