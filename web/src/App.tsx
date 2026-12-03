import { useEffect, useState } from "react";

import { api, type ApiClient, type Summary } from "./api/client";
import { Funnel } from "./components/Funnel";
import { Header } from "./components/Header";
import { Hero } from "./components/Hero";
import "./App.css";

type Load =
  | { state: "loading" }
  | { state: "error"; message: string }
  | { state: "ready"; demo: boolean; summary: Summary }; // only `demo` from the session: the token stays out of UI state

type Client = Pick<ApiClient, "getSession" | "getSummary">;

export function App({ client = api }: { client?: Client }) {
  const [load, setLoad] = useState<Load>({ state: "loading" });

  useEffect(() => {
    let current = true; // ignore responses that arrive after unmount
    Promise.all([client.getSession(), client.getSummary()]).then(
      ([session, summary]) => current && setLoad({ state: "ready", demo: session.demo, summary }),
      (error: unknown) =>
        current &&
        setLoad({ state: "error", message: error instanceof Error ? error.message : String(error) }),
    );
    return () => {
      current = false;
    };
  }, [client]);

  return (
    <div className="page">
      <Header demo={load.state === "ready" && load.demo} />
      <main className="page__main">
        {load.state === "loading" && <p className="page__status">Loading…</p>}
        {load.state === "error" && (
          <p className="page__error" role="alert">
            Couldn't load your pipeline: {load.message}
          </p>
        )}
        {load.state === "ready" && (
          <>
            <Hero summary={load.summary} />
            <Funnel counts={load.summary.current} />
          </>
        )}
      </main>
    </div>
  );
}
