import { useCallback, useEffect, useState } from "react";

import { api, errorMessage, type ApiClient, type Job, type Summary } from "./api/client";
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

type Client = Pick<ApiClient, "getSession" | "getSummary" | "getJobs" | "getJob" | "moveJob" | "undoJob">;

export function App({ client = api }: { client?: Client }) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  // The selection is an id, kept apart from the data, so it survives every refresh.
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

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
      <Header demo={load.state === "ready" && load.data.demo} />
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
                onSelect={setSelectedId}
              />
              <DetailPanel client={client} jobId={selectedId} refreshKey={version} onChanged={refresh} />
            </div>
          </>
        )}
      </main>
    </div>
  );
}
