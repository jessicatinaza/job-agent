import { useCallback, useEffect, useRef, useState } from "react";

import { EMPTY_DRAFT, TEXT as ADD_TEXT, type Draft } from "./addJob";
import { api, errorMessage, type ApiClient, type Job, type Summary } from "./api/client";
import { AddJobForm } from "./components/AddJobForm";
import { Board } from "./components/Board";
import { DetailPanel } from "./components/DetailPanel";
import { FilterBar } from "./components/FilterBar";
import { Funnel } from "./components/Funnel";
import { Header } from "./components/Header";
import { Hero } from "./components/Hero";
import { apiReached, isFiltering, visibleJobs, type TileFilter } from "./filters";
import "./App.css";

// `demo` and `dbName` only: the token stays out of UI state. `tile`: the tile this list was fetched with.
// The board, headers and filter bar use it, never the tile just pressed, so they never claim
// a filter whose list hasn't arrived.
type Data = { demo: boolean; dbName: string; summary: Summary; jobs: Job[]; loadedAt: Date; tile: TileFilter | null };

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

  // The tile the person pressed. `seq` changes on every press, and that starts a load; a revert
  // after a failed load changes only `tile`, so it doesn't start another one.
  const [request, setRequest] = useState<{ tile: TileFilter | null; seq: number }>({ tile: null, seq: 0 });
  const loadedTile = useRef<TileFilter | null>(null); // the last successfully loaded tile
  const [search, setSearch] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);

  const toggleTile = (tile: TileFilter) =>
    setRequest((r) => ({ tile: r.tile === tile ? null : tile, seq: r.seq + 1 }));
  const clearFilters = () => {
    setSearch("");
    setRequest((r) => (r.tile === null ? r : { tile: null, seq: r.seq + 1 }));
  };
  const clearAndFocusSearch = () => {
    clearFilters();
    searchRef.current?.focus();
  };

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
    clearFilters(); // so the card is visible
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
    const { tile, seq } = request; // `tile` always changes together with `seq`
    Promise.all([client.getSession(), client.getSummary(), client.getJobs(apiReached(tile))]).then(
      ([session, summary, jobs]) => {
        if (!current) return;
        loadedTile.current = tile;
        setLoad({
          state: "ready",
          data: { demo: session.demo, dbName: session.db_name, summary, jobs, loadedAt: new Date(), tile },
          refreshError: null,
        });
      },
      (error: unknown) => {
        if (!current) return;
        setLoad((prev) =>
          prev.state === "ready" // keep the last good data on screen
            ? { ...prev, refreshError: errorMessage(error) }
            : { state: "error", message: errorMessage(error) },
        );
        // The pressed tile goes back to what's actually loaded (same seq: no new load).
        setRequest((r) => (r.seq === seq ? { ...r, tile: loadedTile.current } : r));
      },
    );
    return () => {
      current = false;
    };
  }, [client, version, request.seq]);

  // Pick up changes made elsewhere (another tab, a later agent stage) when the tab is shown again.
  useEffect(() => {
    const onVisibility = () => document.visibilityState === "visible" && refresh();
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [refresh]);

  // The cards on screen: columns and Closed row.
  const shown = load.state === "ready" ? visibleJobs(load.data.jobs, load.data.tile, search) : [];

  return (
    <div className="page">
      <Header
        demo={load.state === "ready" && load.data.demo}
        dbName={load.state === "ready" ? load.data.dbName : null}
        onAddJob={openForm}
        addDisabled={load.state !== "ready"}
        addButtonRef={addButtonRef}
        search={search}
        onSearchChange={setSearch}
        searchRef={searchRef}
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
            <Hero summary={load.data.summary} pressedTile={request.tile} onToggleTile={toggleTile} />
            <Funnel counts={load.data.summary.current} />
            {load.refreshError && (
              <p className="page__error" role="alert">
                Couldn't refresh: {load.refreshError} Showing the last loaded data.
              </p>
            )}
            <FilterBar tile={load.data.tile} search={search} shown={shown.length} onClear={clearAndFocusSearch} />
            <div className="workspace">
              <Board
                jobs={shown}
                counts={load.data.summary.current}
                now={load.data.loadedAt}
                selectedId={selectedId}
                onSelect={select}
                filtering={isFiltering(load.data.tile, search)}
                busy={request.tile !== load.data.tile}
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
                  noJobs={load.data.summary.total === 0} // the API's total, never the filtered board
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
