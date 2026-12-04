import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, type Job, type Session, type Status, type Summary } from "./api/client";
import { App } from "./App";
import { counts, detailFor, makeJob } from "./test/fixtures";

const SUMMARY: Summary = {
  total: 6, active: 4, interview_rate: 67,
  current: counts({ found: 2, tailored: 1, interview: 1, offer: 1, rejected: 1 }),
  ever: counts({ found: 6, tailored: 4, applied: 3, interview: 2, offer: 1, rejected: 1 }),
};
const TOKEN = "s".repeat(43);
const session = (demo: boolean): Session => ({ token: TOKEN, demo, db_name: demo ? "demo.db" : "jobs.db" });
const JOBS: Job[] = [
  makeJob({ id: 1, company: "Northwind Labs", status: "found" }),
  makeJob({ id: 2, company: "Bluefin Studio", status: "found" }),
];

function fakeClient({ demo = false, summary = Promise.resolve(SUMMARY), jobs = () => Promise.resolve(JOBS) } = {}) {
  return {
    getSession: () => Promise.resolve(session(demo)),
    getSummary: vi.fn(() => summary),
    getJobs: vi.fn(jobs),
    getJob: vi.fn((id: number) => Promise.resolve(detailFor(JOBS.find((j) => j.id === id)!))),
    moveJob: vi.fn((_id: number, _status: Status, _note: string | null): Promise<Job> =>
      Promise.reject(new Error("moveJob not expected in this test"))),
    undoJob: vi.fn((_id: number): Promise<Job> => Promise.reject(new Error("undoJob not expected in this test"))),
  };
}

function showTab() {
  act(() => {
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

afterEach(() => {
  Reflect.deleteProperty(document, "visibilityState");
});

describe("App", () => {
  it("renders the header, hero, funnel and board from the API", async () => {
    render(<App client={fakeClient()} />);
    expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("4 roles in motion");
    expect(screen.getByRole("heading", { name: "Current status" })).toBeTruthy();
    expect(screen.getByRole("region", { name: /^Found/ })).toBeTruthy();
    expect(screen.getByText("Select a role to see its history and what you can do next.")).toBeTruthy();
  });

  it("shows the Demo data pill only when the session says demo", async () => {
    const { unmount } = render(<App client={fakeClient({ demo: true })} />);
    expect(await screen.findByText("Demo data")).toBeTruthy();
    unmount();
    render(<App client={fakeClient({ demo: false })} />);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText("Demo data")).toBeNull();
  });

  it("never puts the token in the page", async () => {
    const { container } = render(<App client={fakeClient({ demo: true })} />);
    await screen.findByRole("heading", { level: 1 });
    expect(container.innerHTML).not.toContain(TOKEN);
  });

  it("selecting a card loads its details", async () => {
    const client = fakeClient();
    render(<App client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: /Northwind Labs/ }));
    expect((await screen.findByRole("heading", { level: 2, name: "Northwind Labs" })).textContent).toBe("Northwind Labs");
    expect(client.getJob).toHaveBeenCalledWith(1);
  });

  it("keeps the selected job selected when the board refreshes", async () => {
    let jobs = JOBS;
    const client = fakeClient({ jobs: () => Promise.resolve(jobs) });
    render(<App client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: /Northwind Labs/ }));
    await screen.findByRole("heading", { level: 2, name: "Northwind Labs" });

    jobs = [{ ...JOBS[0]!, status: "tailored" }, JOBS[1]!]; // the selected job moved column
    showTab();
    await waitFor(() => expect(client.getJobs).toHaveBeenCalledTimes(2));

    const tailored = screen.getByRole("region", { name: /^Tailored/ });
    const card = await within(tailored).findByRole("button", { name: /Northwind Labs/ });
    expect(card.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("heading", { level: 2, name: "Northwind Labs" })).toBeTruthy();
    await waitFor(() => expect(client.getJob).toHaveBeenCalledTimes(2)); // the panel reloaded the same job
  });

  it("moving a job refreshes the board and keeps it selected", async () => {
    let jobs = JOBS;
    const NEXT: Partial<Record<Status, Status[]>> = { found: ["tailored", "passed"], tailored: ["approved", "passed"] };
    const client = fakeClient({ jobs: () => Promise.resolve(jobs) });
    // The fake server's current counts come from its job list, so they change with a move.
    client.getSummary.mockImplementation(() => {
      const current = counts();
      for (const job of jobs) current[job.status] += 1;
      return Promise.resolve({ ...SUMMARY, current });
    });
    client.getJob.mockImplementation((id: number) => {
      const job = jobs.find((j) => j.id === id)!;
      return Promise.resolve({ ...detailFor(job), next_statuses: NEXT[job.status] ?? [] });
    });
    client.moveJob.mockImplementation((id: number, status: Status) => {
      jobs = jobs.map((j) => (j.id === id ? { ...j, status } : j)); // the "server" changes
      return Promise.resolve(jobs.find((j) => j.id === id)!);
    });
    const header = (label: string) =>
      within(screen.getByRole("region", { name: new RegExp(`^${label}`) })).getByRole("heading", { level: 3 })
        .textContent;
    render(<App client={client} />);

    fireEvent.click(await screen.findByRole("button", { name: /Northwind Labs/ }));
    expect(header("Found")).toBe("Found2");
    expect(header("Tailored")).toBe("Tailored0");
    fireEvent.click(await screen.findByRole("button", { name: "Move to Tailored" }));
    await screen.findByText("Moved to Tailored.");
    expect(client.moveJob).toHaveBeenCalledWith(1, "tailored", null);

    // The column counts on screen change, from the reloaded summary...
    await waitFor(() => expect(header("Tailored")).toBe("Tailored1"));
    expect(header("Found")).toBe("Found1");
    expect(client.getSummary).toHaveBeenCalledTimes(2);
    // ...the card moved column and is still selected...
    const tailored = screen.getByRole("region", { name: /^Tailored/ });
    const card = await within(tailored).findByRole("button", { name: /Northwind Labs/ });
    expect(card.getAttribute("aria-pressed")).toBe("true");
    // ...and the panel shows the new status with its new moves.
    await waitFor(() => expect(document.querySelector(".status-chip")?.textContent).toBe("Tailored"));
    expect(screen.getByRole("button", { name: "Move to Approved" })).toBeTruthy();
  });

  it("keeps the last data on screen when a refresh fails", async () => {
    let fail = false;
    const client = fakeClient({
      jobs: () => (fail ? Promise.reject(new ApiError(503, "database_busy", "Busy.")) : Promise.resolve(JOBS)),
    });
    render(<App client={client} />);
    await screen.findByRole("button", { name: /Northwind Labs/ });
    fail = true;
    showTab();
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't refresh: Busy.");
    expect(screen.getByRole("button", { name: /Northwind Labs/ })).toBeTruthy();
  });

  it("shows the server's message when the first load fails", async () => {
    const failing = Promise.reject(new ApiError(503, "database_busy", "The database is busy. Try again."));
    render(<App client={fakeClient({ summary: failing })} />);
    expect((await screen.findByRole("alert")).textContent).toContain("The database is busy. Try again.");
  });
});
