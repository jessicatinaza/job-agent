import type { Job, Status, StatusCounts } from "../api/client";
import { FILTER_TEXT } from "../filters";
import { ageDays, cardMeta } from "../format";
import { BOARD_STATUSES, CLOSED_STATUSES, STATUS_LABEL } from "../status";
import { StatusDot } from "./StatusDot";
import "./Board.css";

type Selection = { selectedId: number | null; onSelect: (id: number) => void };

type BoardProps = Selection & {
  jobs: Job[]; // the cards to draw (already filtered by App)
  counts: StatusCounts; // from /api/summary: the column counts are never recounted here
  now: Date;
  // While filtering, headers show "{cards on screen} of {API count}"; the API's number is
  // never replaced, and the visible one is only how many cards this column draws.
  filtering?: boolean;
  busy?: boolean; // a new filtered list is loading; the old one stays on screen
};

export function Board({ jobs, counts, now, selectedId, onSelect, filtering = false, busy = false }: BoardProps) {
  const jobsIn = (status: Status) => jobs.filter((job) => job.status === status);
  const closed = jobs.filter((job) => CLOSED_STATUSES.includes(job.status));
  return (
    <section className="board" aria-labelledby="board-heading" aria-busy={busy || undefined}>
      <h2 id="board-heading" className="visually-hidden">
        Board
      </h2>
      <div className="board__columns">
        {BOARD_STATUSES.map((status) => (
          <Column
            key={status}
            status={status}
            count={counts[status]}
            jobs={jobsIn(status)}
            now={now}
            filtering={filtering}
            selectedId={selectedId}
            onSelect={onSelect}
          />
        ))}
      </div>
      <ClosedRow jobs={closed} counts={counts} selectedId={selectedId} onSelect={onSelect} filtering={filtering} />
    </section>
  );
}

type ColumnProps = Selection & { status: Status; count: number; jobs: Job[]; now: Date; filtering: boolean };

function Column({ status, count, jobs, now, selectedId, onSelect, filtering }: ColumnProps) {
  const headingId = `column-${status}`;
  return (
    <section className="column" aria-labelledby={headingId}>
      <h3 id={headingId} className="column__header" data-status={status}>
        <StatusDot status={status} />
        <span>{STATUS_LABEL[status]}</span>
        <span className="column__count">
          {filtering ? (
            <>
              {jobs.length} of {count}
              <span className="visually-hidden"> shown</span>
            </>
          ) : (
            count
          )}
        </span>
      </h3>
      {jobs.length === 0 ? (
        <p className="column__empty">{filtering ? FILTER_TEXT.noMatches : "Nothing here"}</p>
      ) : (
        <ul className="column__cards">
          {jobs.map((job) => (
            <li key={job.id}>
              <JobCard job={job} now={now} selected={job.id === selectedId} onSelect={onSelect} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

type CardProps = { job: Job; now: Date; selected: boolean; onSelect: (id: number) => void };

export function JobCard({ job, now, selected, onSelect }: CardProps) {
  const days = ageDays(job.created_at, now); // null if the timestamp is unreadable: show no age
  return (
    <button type="button" className="job-card" aria-pressed={selected} onClick={() => onSelect(job.id)}>
      <span className="job-card__company">{job.company}</span>
      <span className="job-card__title">{job.title}</span>
      <span className="job-card__meta">
        <span>{cardMeta(job)}</span>
        {days !== null && (
          <span>
            <span aria-hidden="true">{days}d</span>
            <span className="visually-hidden">, added {days === 1 ? "1 day" : `${days} days`} ago</span>
          </span>
        )}
      </span>
    </button>
  );
}

type ClosedRowProps = Selection & { jobs: Job[]; counts: StatusCounts; filtering: boolean };

function ClosedRow({ jobs, counts, selectedId, onSelect, filtering }: ClosedRowProps) {
  return (
    <section className="closed" aria-labelledby="closed-heading">
      <div className="closed__header">
        <h3 id="closed-heading" className="section-label">
          Closed
        </h3>
        {/* The API's current counts, never recounted; while filtering, "{shown} of {count}". */}
        <ul className="closed__counts" aria-label="Closed counts">
          {CLOSED_STATUSES.map((status) => (
            <li key={status} className="closed__count">
              <StatusDot status={status} />
              <span>{STATUS_LABEL[status]}</span>
              <span className="column__count">
                {filtering ? (
                  <>
                    {jobs.filter((job) => job.status === status).length} of {counts[status]}
                    <span className="visually-hidden"> shown</span>
                  </>
                ) : (
                  counts[status]
                )}
              </span>
            </li>
          ))}
        </ul>
      </div>
      {jobs.length === 0 ? (
        <p className="closed__empty">{filtering ? FILTER_TEXT.noClosedMatches : "Nothing closed yet"}</p>
      ) : (
        <ul className="closed__list">
          {jobs.map((job) => (
            <li key={job.id}>
              <button
                type="button"
                className="closed-item"
                aria-pressed={job.id === selectedId}
                onClick={() => onSelect(job.id)}
              >
                <StatusDot status={job.status} />
                <span className="closed-item__text">
                  <span className="closed-item__company">{job.company}</span>
                  <span className="closed-item__title">{job.title}</span>
                </span>
                <span className="closed-item__status">{STATUS_LABEL[job.status]}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
