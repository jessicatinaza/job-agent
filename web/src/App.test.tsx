import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ApiError, type Session, type StatusCounts, type Summary } from "./api/client";
import { App } from "./App";

const counts = (o: Partial<StatusCounts> = {}): StatusCounts => ({
  found: 0, tailored: 0, approved: 0, applied: 0, interview: 0, offer: 0, rejected: 0, passed: 0, ...o,
});
const SUMMARY: Summary = {
  total: 6, active: 4, interview_rate: 67,
  current: counts({ found: 2, tailored: 1, interview: 1, offer: 1, rejected: 1 }),
  ever: counts({ found: 6, tailored: 4, applied: 3, interview: 2, offer: 1, rejected: 1 }),
};
const TOKEN = "s".repeat(43);
const session = (demo: boolean): Session => ({ token: TOKEN, demo, db_name: demo ? "demo.db" : "jobs.db" });

const client = (demo: boolean, summary: Promise<Summary> = Promise.resolve(SUMMARY)) => ({
  getSession: () => Promise.resolve(session(demo)),
  getSummary: () => summary,
});

describe("App", () => {
  it("renders the header, hero and funnel from the API", async () => {
    render(<App client={client(false)} />);
    expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("4 roles in motion");
    expect(screen.getByRole("heading", { name: "Current status" })).toBeTruthy();
    expect(screen.getByText("Pipeline")).toBeTruthy();
  });

  it("shows the Demo data pill only when the session says demo", async () => {
    const { unmount } = render(<App client={client(true)} />);
    expect(await screen.findByText("Demo data")).toBeTruthy();
    unmount();
    render(<App client={client(false)} />);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText("Demo data")).toBeNull();
  });

  it("never puts the token in the page", async () => {
    const { container } = render(<App client={client(true)} />);
    await screen.findByRole("heading", { level: 1 });
    expect(container.innerHTML).not.toContain(TOKEN);
  });

  it("shows the server's message when loading fails", async () => {
    const failing = Promise.reject(new ApiError(503, "database_busy", "The database is busy. Try again."));
    render(<App client={client(false, failing)} />);
    expect((await screen.findByRole("alert")).textContent).toContain("The database is busy. Try again.");
  });
});
