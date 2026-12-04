import { useCallback, useEffect, useRef, useState } from "react";

import { EMPTY_DRAFT, TEXT as ADD_TEXT, type Draft } from "./addJob";
import { api, errorMessage, type ApiClient, type Job, type Summary } from "./api/client";
import { AddJobForm } from "./components/AddJobForm";
import { Board } from "./components/Board";
import { DetailPanel } from "./components/DetailPanel";
import { Funnel } from "./components/Funnel";
import { Header } from "./components/Header";
import { Hero } from "./components/Hero";
import "./App.css";

type Data = { demo: boolean; summary: Summary; jobs: Job[]; loadedAt: Date }; // `demo` only: the token stays out of UI state

type Load =
  | { state: "loading" }
  | { state: "error"; message: string }
  | { state: "ready"; data: Data; refreshError: string | null };

type Client = Pick<ApiClient, "getSession" | "getSummary" | "getJobs" | "getJob" | "moveJob" | "undoJob" | "addJob">;

export function App({ client = api }: { client?: Client }) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  // The selection is an id, kept apart from the data, so it survives every refresh.
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  // The Add job form replaces the detail panel. The draft lives here, so picking a card
  // (which closes the form) never loses what was typed; a successful add clears it.
  const [adding, setAdding] = useState(false);
  const [formKey, setFormKey] = useState(0); // a fresh mount (and Company focus) on each open
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [focusHeadingId, setFocusHeadingId] = useState<number | null>(null);
  const focusHandled = useCallback(() => setFocusHeadingId(null), []);
  const [announcement, setAnnouncement] = useState("");
  const addButtonRef = useRef<HTMLButtonElement>(null);

  const openForm = () => {
    if (adding) return; // already open: keep the form and its focus as they are
    setFocusHeadingId(null); // a pending "focus the new job" request must not fire later
    setAnnouncement("");
    setFormKey((k) => k + 1);
    setAdding(true);
  };
  const closeForm = () => {
    setAdding(false);
    addButtonRef.current?.focus();
  };
  const select = (id: number) => {
    setFocusHeadingId(null); // the person chose another job: drop any pending focus request
    setSelectedId(id);
    setAdding(false);
  };
  /** Select a job and focus its panel heading (after an add, or "Show the saved role"). */
  const showJob = (id: number) => {
    // Stage 6b: also clear any active search or tile filter here, so the card is visible.
    setAdding(false);
    setDraft(EMPTY_DRAFT);
    setSelectedId(id);
    setFocusHeadingId(id);
  };
  const added = (job: Job) => {
    setAnnouncement(ADD_TEXT.added(job.company, job.title));
    showJob(job.id);
    refresh();
  };

  useEffect(() => {
    let current = true; // ignore responses that arrive after a newer load or unmount
    Promise.all([client.getSession(), client.getSummary(), client.getJobs()]).then(
      ([session, summary, jobs]) =>
        current &&
        setLoad({
          state: "ready",
          data: { demo: session.demo, summary, jobs, loadedAt: new Date() },
          refreshError: null,
        }),
      (error: unknown) =>
        current &&
        setLoad((prev) =>
          prev.state === "ready" // keep the last good data on screen
            ? { ...prev, refreshError: errorMessage(error) }
            : { state: "error", message: errorMessage(error) },
        ),
    );
    return () => {
      current = false;
    };
  }, [client, version]);

  // Pick up changes made elsewhere (another tab, a later agent stage) when the tab is shown again.
  useEffect(() => {
    const onVisibility = () => document.visibilityState === "visible" && refresh();
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [refresh]);

  return (
    <div className="page">
      <Header
        demo={load.state === "ready" && load.data.demo}
        onAddJob={openForm}
        addDisabled={load.state !== "ready"}
        addButtonRef={addButtonRef}
      />
      <main className="page__main">
        {load.state === "loading" && <p className="page__status">Loading…</p>}
        {load.state === "error" && (
          <p className="page__error" role="alert">
            Couldn't load your pipeline: {load.message}
          </p>
        )}
        {load.state === "ready" && (
          <>
            <Hero summary={load.data.summary} />
            <Funnel counts={load.data.summary.current} />
            {load.refreshError && (
              <p className="page__error" role="alert">
                Couldn't refresh: {load.refreshError} Showing the last loaded data.
              </p>
            )}
            <div className="workspace">
              <Board
                jobs={load.data.jobs}
                counts={load.data.summary.current}
                now={load.data.loadedAt}
                selectedId={selectedId}
                onSelect={select}
              />
              {adding ? (
                <AddJobForm
                  key={formKey}
                  client={client}
                  draft={draft}
                  onDraftChange={setDraft}
                  onAdded={added}
                  onCancel={closeForm}
                  onShowExisting={showJob}
                />
              ) : (
                <DetailPanel
                  client={client}
                  jobId={selectedId}
                  refreshKey={version}
                  onChanged={refresh}
                  focusHeadingId={focusHeadingId}
                  onFocusHandled={focusHandled}
                />
              )}
            </div>
            {/* Polite announcement after an add; focus moves to the new job's heading. */}
            <p role="status" className="visually-hidden">
              {announcement}
            </p>
          </>
        )}
      </main>
    </div>
  );
}
