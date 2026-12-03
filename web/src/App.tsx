import { useEffect, useState } from "react";

import { api, type ApiClient, type Summary } from "./api/client";
import { STATUS_ORDER, STATUS_STYLE } from "./status";

type Load = { state: "loading" } | { state: "error"; message: string } | { state: "ready"; summary: Summary };

export function App({ client = api }: { client?: Pick<ApiClient, "getSummary"> }) {
  const [load, setLoad] = useState<Load>({ state: "loading" });

  useEffect(() => {
    let current = true; // ignore a response that arrives after unmount
    client.getSummary().then(
      (summary) => current && setLoad({ state: "ready", summary }),
      (error: unknown) =>
        current &&
        setLoad({ state: "error", message: error instanceof Error ? error.message : String(error) }),
    );
    return () => {
      current = false;
    };
  }, [client]);

  return (
    <main style={{ padding: "32px var(--page-padding)" }}>
      <h1>Pipeline</h1>
      {load.state === "loading" && <p>Loading…</p>}
      {load.state === "error" && <p role="alert">Couldn't load the summary: {load.message}</p>}
      {load.state === "ready" && <SummaryTable summary={load.summary} />}
    </main>
  );
}

function SummaryTable({ summary }: { summary: Summary }) {
  const rate = summary.interview_rate === null ? "—" : `${summary.interview_rate}%`;
  return (
    <>
      <p>
        {summary.active} roles in motion · {summary.total} tracked · interview rate {rate}
      </p>
      <table>
        <thead>
          <tr>
            <th scope="col">Status</th>
            <th scope="col">Now</th>
            <th scope="col">Ever reached</th>
          </tr>
        </thead>
        <tbody>
          {STATUS_ORDER.map((status) => (
            <tr key={status}>
              <th scope="row">
                <span aria-hidden="true" style={{ color: STATUS_STYLE[status].color }}>● </span>
                {STATUS_STYLE[status].label}
              </th>
              <td>{summary.current[status]}</td>
              <td>{summary.ever[status]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
