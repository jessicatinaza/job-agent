import { useEffect, useState } from "react";

import { errorMessage, type ApiClient, type JobDetail, type StatusChange } from "../api/client";
import { detailMeta, formatDate } from "../format";
import { STATUS_LABEL } from "../status";
import { StatusDot } from "./StatusDot";
import "./DetailPanel.css";

type Load =
  | { state: "idle" }
  | { state: "loading"; id: number }
  | { state: "error"; id: number; message: string }
  | { state: "ready"; id: number; detail: JobDetail; refreshError: string | null };

type Props = {
  client: Pick<ApiClient, "getJob">;
  jobId: number | null;
  refreshKey: number; // changes when the board refreshes: reload the same job quietly
};

export function DetailPanel({ client, jobId, refreshKey }: Props) {
  const [load, setLoad] = useState<Load>({ state: "idle" });
  const [attempt, setAttempt] = useState(0); // "Try again"

  useEffect(() => {
    if (jobId === null) {
      setLoad({ state: "idle" });
      return;
    }
    let current = true; // a late response for a previous selection is ignored
    const showingThisJob = (prev: Load) => prev.state === "ready" && prev.id === jobId;
    // Same job reloading (refresh): keep showing it; a different job: show loading.
    setLoad((prev) => (showingThisJob(prev) ? prev : { state: "loading", id: jobId }));
    client.getJob(jobId).then(
      (detail) => current && setLoad({ state: "ready", id: jobId, detail, refreshError: null }),
      (error: unknown) =>
        current &&
        setLoad((prev) =>
          prev.state === "ready" && prev.id === jobId // a quiet refresh failed: keep the job on screen
            ? { ...prev, refreshError: errorMessage(error) }
            : { state: "error", id: jobId, message: errorMessage(error) },
        ),
    );
    return () => {
      current = false;
    };
  }, [client, jobId, refreshKey, attempt]);

  if (load.state === "idle") {
    return (
      <aside className="panel panel--placeholder" aria-label="Job details">
        <p>Select a role to see its history and what you can do next.</p>
      </aside>
    );
  }
  if (load.state === "loading") {
    return (
      <aside className="panel" aria-label="Job details" aria-busy="true">
        <p role="status" className="panel__status">
          Loading job details…
        </p>
      </aside>
    );
  }
  if (load.state === "error") {
    return (
      <aside className="panel" aria-label="Job details">
        <p role="alert" className="panel__error">
          Couldn't load this job: {load.message}
        </p>
        <button type="button" className="panel__button" onClick={() => setAttempt((n) => n + 1)}>
          Try again
        </button>
      </aside>
    );
  }

  const { job, history } = load.detail;
  const meta = detailMeta(job);
  return (
    <aside className="panel" aria-labelledby="panel-company">
      {load.refreshError && (
        <p role="alert" className="panel__notice">
          Couldn't refresh this job: {load.refreshError} Showing the last loaded details.
        </p>
      )}
      <span className="status-chip" data-status={job.status}>
        <StatusDot status={job.status} />
        {STATUS_LABEL[job.status]}
      </span>
      <div>
        <h2 id="panel-company" className="panel__company">
          {job.company}
        </h2>
        <p className="panel__title">{job.title}</p>
      </div>
      {meta && <p className="panel__meta">{meta}</p>}
      {/* Stage 5 adds "Next moves" and Undo here; the Resume section comes later. */}
      <section className="panel__section" aria-labelledby="history-heading">
        <h3 id="history-heading" className="section-label">
          History
        </h3>
        <Timeline history={history} />
      </section>
    </aside>
  );
}

/** Newest first. The API sends oldest first; reverse a copy, never the API's array. */
export function Timeline({ history }: { history: readonly StatusChange[] }) {
  const newestFirst = [...history].reverse();
  return (
    <ol className="timeline">
      {newestFirst.map((change) => (
        <li key={change.id} className="timeline__item">
          <StatusDot status={change.to_status} />
          <div>
            <div className="timeline__head">
              <span className="timeline__status">{STATUS_LABEL[change.to_status]}</span>
              <time className="timeline__date" dateTime={change.changed_at}>
                {formatDate(change.changed_at)}
              </time>
            </div>
            {change.note && <p className="timeline__note">{change.note}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}
