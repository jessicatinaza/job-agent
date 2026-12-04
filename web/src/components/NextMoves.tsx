import { useEffect, useId, useRef, useState } from "react";

import { ApiError, errorMessage, type ApiClient, type Job, type JobDetail } from "../api/client";
import { MOVE_LABEL, STATUS_LABEL } from "../status";
import { ArrowIcon, CheckIcon, UndoIcon } from "./icons";
import { StatusDot } from "./StatusDot";
import "./NextMoves.css";

/** StatusUpdate.note's max_length in the API (a test checks it against web/openapi.json). */
export const NOTE_MAX = 1000;

/** Every sentence this component shows, in one place. Status names come from status.ts. */
export const TEXT = {
  heading: "Next moves",
  noteLabel: "Note (optional)",
  notePlaceholder: "e.g. resume v2, referral from Sam",
  final: "This is a final status. Use Undo to correct a mistake.",
  undo: "Undo last change",
  undoHint: (status: string) => `Back to ${status}`,
  moved: (status: string) => `Moved to ${status}.`,
  undone: (status: string) => `Undone: back to ${status}.`,
  invalidTransition: "That move isn't available anymore. This job has been refreshed to show what's possible now.",
  nothingToUndo: "There's nothing to undo. This job has been refreshed to show its latest state.",
  notFound: "This job no longer exists.",
  trackerError: "This job's history couldn't be changed.",
} as const;

/**
 * The message for a failed move or undo, and whether to reload the job. The server's
 * messages for these codes quote stored values ("Cannot move from 'approved' to
 * 'passed'"), so the UI uses its own words and never shows a raw status.
 */
export function actionError(error: unknown): { text: string; reload: boolean } {
  if (error instanceof ApiError) {
    switch (error.code) {
      case "invalid_transition":
        return { text: TEXT.invalidTransition, reload: true };
      case "nothing_to_undo":
        return { text: TEXT.nothingToUndo, reload: true };
      case "not_found":
        return { text: TEXT.notFound, reload: true };
      case "tracker_error":
        return { text: TEXT.trackerError, reload: false };
    }
  }
  return { text: errorMessage(error), reload: false }; // e.g. 503: the server's own readable message
}

type Phase =
  | { kind: "idle" }
  | { kind: "sending"; key: string }
  // Done; waiting for the panel's next finished load (success or failure) before unlocking.
  | { kind: "awaiting"; key: string; loads: number; focus: "heading" | "button" };

type Props = {
  client: Pick<ApiClient, "moveJob" | "undoJob">;
  detail: JobDetail;
  loads: number; // how many loads of this job have finished; changes after each refresh
  onChanged: () => void; // refresh the board, summary and this panel
};

export function NextMoves({ client, detail, loads, onChanged }: Props) {
  const { job, next_statuses: next, undoable } = detail;
  const [note, setNote] = useState("");
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [done, setDone] = useState(""); // success message, announced politely
  const [error, setError] = useState<string | null>(null);
  const [focusRequest, setFocusRequest] = useState<{ key: string } | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  const loadsRef = useRef(loads);
  const headingId = useId();
  const noteId = useId();
  const busy = phase.kind !== "idle";

  useEffect(() => {
    loadsRef.current = loads;
    if (phase.kind === "awaiting" && loads !== phase.loads) {
      setPhase({ kind: "idle" });
      if (phase.focus === "button") setFocusRequest({ key: phase.key });
    }
  }, [loads, phase]);

  // After the buttons are enabled again. A button the reload removed falls back to the heading.
  useEffect(() => {
    if (!focusRequest) return;
    const button = buttons.current.get(focusRequest.key);
    (button && !button.disabled ? button : headingRef.current)?.focus();
  }, [focusRequest]);

  const register = (key: string) => (el: HTMLButtonElement | null) => {
    if (el) buttons.current.set(key, el);
    else buttons.current.delete(key);
  };

  async function run(key: string, action: () => Promise<Job>, success: (job: Job) => string, clearNote: boolean) {
    if (busy) return;
    setPhase({ kind: "sending", key });
    setDone("");
    setError(null);
    try {
      const updated = await action();
      if (clearNote) setNote("");
      setDone(success(updated));
      setPhase({ kind: "awaiting", key, loads: loadsRef.current, focus: "heading" });
      headingRef.current?.focus(); // the pressed button is about to disappear
      onChanged();
    } catch (err) {
      const { text, reload } = actionError(err);
      setError(text);
      if (reload) {
        setPhase({ kind: "awaiting", key, loads: loadsRef.current, focus: "button" });
        onChanged();
      } else {
        setPhase({ kind: "idle" });
        setFocusRequest({ key }); // never leave focus on a disabled button
      }
    }
  }

  return (
    <section className="panel__section moves" aria-labelledby={headingId} aria-busy={busy}>
      <h3 id={headingId} ref={headingRef} tabIndex={-1} className="section-label">
        {TEXT.heading}
      </h3>
      {next.length > 0 ? (
        <>
          <div className="moves__field">
            <label className="moves__label" htmlFor={noteId}>
              {TEXT.noteLabel}
            </label>
            <input
              id={noteId}
              className="moves__note"
              type="text"
              value={note}
              maxLength={NOTE_MAX}
              placeholder={TEXT.notePlaceholder}
              disabled={busy}
              onChange={(e) => setNote(e.target.value)}
            />
          </div>
          <ul className="moves__list">
            {next.map((status) => (
              <li key={status}>
                <button
                  type="button"
                  className="move-button"
                  disabled={busy}
                  ref={register(`move:${status}`)}
                  onClick={() =>
                    run(
                      `move:${status}`,
                      () => client.moveJob(job.id, status, note.trim() || null),
                      (moved) => TEXT.moved(STATUS_LABEL[moved.status]),
                      true,
                    )
                  }
                >
                  <StatusDot status={status} />
                  <span className="move-button__label">{MOVE_LABEL[status]}</span>
                  <ArrowIcon />
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="moves__final">{TEXT.final}</p>
      )}
      <button
        type="button"
        className="undo-button"
        disabled={busy || !undoable}
        ref={register("undo")}
        onClick={() =>
          run("undo", () => client.undoJob(job.id), (back) => TEXT.undone(STATUS_LABEL[back.status]), false)
        }
      >
        <UndoIcon />
        <span className="undo-button__text">
          <span>{TEXT.undo}</span>
          {undoable?.from_status && (
            <span className="undo-button__hint">{TEXT.undoHint(STATUS_LABEL[undoable.from_status])}</span>
          )}
        </span>
      </button>
      {error && (
        <p role="alert" className="moves__error">
          {error}
        </p>
      )}
      {/* The live region is always rendered (it must exist before its content changes to be
          announced); the box inside it appears only with a message, last in the section. */}
      <div role="status" className="moves__live">
        {done && (
          <p className="moves__done">
            <CheckIcon />
            <span>{done}</span>
          </p>
        )}
      </div>
    </section>
  );
}
