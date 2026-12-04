import { useEffect, useRef, useState } from "react";

import { errorMessage, type ApiClient, type JobDetail, type StatusChange } from "../api/client";
import { detailMeta, formatDate } from "../format";
import { STATUS_LABEL } from "../status";
import { JobDetails } from "./JobDetails";
import { NextMoves } from "./NextMoves";
import { PostingLink } from "./PostingLink";
import { StatusDot } from "./StatusDot";
import "./DetailPanel.css";

export const PANEL_TEXT = {
  pick: "Select a role to see its history and what you can do next.",
  noJobs: "No roles yet. Use Add job to save your first one.",
  added: "Added to tracker", // the first history entry
} as const;

// `loads` counts finished loads of this job, success or failure. NextMoves waits for it
// to change after an action, so its buttons unlock even when the refresh fails.
type Ready = { state: "ready"; id: number; detail: JobDetail; refreshError: string | null; loads: number };

type Load =
  | { state: "idle" }
  | { state: "loading"; id: number }
  | { state: "error"; id: number; message: string }
  | Ready;

type Props = {
  client: Pick<ApiClient, "getJob" | "moveJob" | "undoJob">;
  jobId: number | null;
  refreshKey: number; // changes when the board refreshes: reload the same job quietly
  onChanged: () => void; // a move or undo succeeded (or needs a reload): refresh everything
  // Focus this job's company heading once it has loaded (after an add, or "Show the saved
  // role"), then call onFocusHandled so the parent clears the request: single use, so a
  // later remount or refresh never steals focus.
  focusHeadingId?: number | null;
  onFocusHandled?: () => void;
  // True when the API says nothing is tracked at all (summary.total === 0). Not the
  // filtered board: a search with no matches still says "Select a role…".
  noJobs?: boolean;
};

export function DetailPanel({ client, jobId, refreshKey, onChanged, focusHeadingId = null, onFocusHandled, noJobs = false }: Props) {
  const [load, setLoad] = useState<Load>({ state: "idle" });
  const [attempt, setAttempt] = useState(0); // "Try again"
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (jobId === null) {
      setLoad({ state: "idle" });
      return;
    }
    let current = true; // a late response for a previous selection is ignored
    const showingThisJob = (prev: Load): prev is Ready => prev.state === "ready" && prev.id === jobId;
    // Same job reloading (refresh): keep showing it; a different job: show loading.
    setLoad((prev) => (showingThisJob(prev) ? prev : { state: "loading", id: jobId }));
    client.getJob(jobId).then(
      (detail) =>
        current &&
        setLoad((prev) => ({
          state: "ready",
          id: jobId,
          detail,
          refreshError: null,
          loads: showingThisJob(prev) ? prev.loads + 1 : 1,
        })),
      (error: unknown) =>
        current &&
        setLoad((prev) =>
          showingThisJob(prev) // a quiet refresh failed: keep the job on screen
            ? { ...prev, refreshError: errorMessage(error), loads: prev.loads + 1 }
            : { state: "error", id: jobId, message: errorMessage(error) },
        ),
    );
    return () => {
      current = false;
    };
  }, [client, jobId, refreshKey, attempt]);

  useEffect(() => {
    if (focusHeadingId !== null && load.state === "ready" && load.id === focusHeadingId) {
      headingRef.current?.focus();
      onFocusHandled?.();
    }
  }, [focusHeadingId, load, onFocusHandled]);

  if (load.state === "idle") {
    return (
      <aside className="panel panel--placeholder" aria-label="Job details">
        <p>{noJobs ? PANEL_TEXT.noJobs : PANEL_TEXT.pick}</p>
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
        <h2 id="panel-company" ref={headingRef} tabIndex={-1} className="panel__company">
          {job.company}
        </h2>
        <p className="panel__title">{job.title}</p>
      </div>
      {meta && <p className="panel__meta">{meta}</p>}
      <PostingLink url={job.url} />
      {/* Keyed by job: switching jobs resets the note and messages. */}
      <NextMoves key={job.id} client={client} detail={load.detail} loads={load.loads} onChanged={onChanged} />
      {/* Keyed by job, like NextMoves: another job's text always starts collapsed. */}
      <JobDetails key={`details-${job.id}`} job={job} />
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
            {note(change) && <p className="timeline__note">{note(change)}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}

/** The note under a history entry: the saved note, else "Added to tracker" for the
 *  creation entry (the only one with no "from" status), else nothing. */
function note(change: StatusChange): string | null {
  return change.note || (change.from_status === null ? PANEL_TEXT.added : null);
}
