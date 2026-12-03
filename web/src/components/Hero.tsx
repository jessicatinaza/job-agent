import type { Summary } from "../api/client";
import "./Hero.css";

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Wording only: every number comes from the API's Summary as-is. */
export function headline(active: number): string {
  return `${count(active, "role", "roles")} in motion`;
}

export function summarySentence(summary: Summary): string {
  if (summary.total === 0) return "Nothing tracked yet.";
  const tracking = `Tracking ${count(summary.total, "role", "roles")}.`;
  if (summary.interview_rate === null) return `${tracking} No applications sent yet.`;
  const applications = count(summary.ever.applied, "application", "applications");
  return `${tracking} ${applications} so far, and ${summary.interview_rate}% reached an interview.`;
}

export function Hero({ summary }: { summary: Summary }) {
  return (
    <section className="hero" aria-labelledby="hero-headline">
      <div className="hero__text">
        <p className="section-label">Job search</p>
        <h1 id="hero-headline" className="hero__headline">
          {headline(summary.active)}
        </h1>
        <p className="hero__summary">{summarySentence(summary)}</p>
      </div>
      <dl className="stat-tiles">
        <StatTile label="Applied" value={summary.ever.applied} hint="ever reached" />
        <StatTile label="Interviews" value={summary.ever.interview} hint="ever reached" />
        <StatTile label="Offers" value={summary.current.offer} hint="right now" />
      </dl>
    </section>
  );
}

function StatTile({ label, value, hint }: { label: string; value: number; hint: string }) {
  return (
    <div className="stat-tile">
      <dt className="stat-tile__label">{label}</dt>
      <dd className="stat-tile__value">{value}</dd>
      <dd className="stat-tile__hint">{hint}</dd>
    </div>
  );
}
