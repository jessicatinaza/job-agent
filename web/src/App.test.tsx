import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, type Job, type JobCreate, type Session, type Status, type Summary } from "./api/client";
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
    addJob: vi.fn((_fields: JobCreate): Promise<Job> => Promise.reject(new Error("addJob not expected in this test"))),
  };
}

const NEW_ID = 3; // the id the fake server gives an added job

/** A fake server with a mutable job list: jobs, details and current counts follow it,
 *  and addJob puts the new job first in Found. */
function fakeServer() {
  let jobs = [...JOBS];
  const client = fakeClient({ jobs: () => Promise.resolve(jobs) });
  client.getSummary.mockImplementation(() => {
    const current = counts();
    for (const job of jobs) current[job.status] += 1;
    return Promise.resolve({ ...SUMMARY, current });
  });
  client.getJob.mockImplementation((id: number) => Promise.resolve(detailFor(jobs.find((j) => j.id === id)!)));
  client.addJob.mockImplementation((fields: JobCreate) => {
    const job = makeJob({ ...fields, id: NEW_ID, status: "found" });
    jobs = [job, ...jobs];
    return Promise.resolve(job);
  });
  return { client };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => (resolve = res));
  return { promise, resolve };
}

/** The Add job button once it's enabled: it renders disabled while the pipeline loads. */
async function addJobButton() {
  const button = await screen.findByRole<HTMLButtonElement>("button", { name: "Add job" });
  await waitFor(() => expect(button).toHaveProperty("disabled", false));
  return button;
}

/** Opens the form, fills company and title, and saves. */
async function addRole(company: string, title: string) {
  fireEvent.click(await addJobButton());
  fireEvent.change(screen.getByLabelText(/^Company/), { target: { value: company } });
  fireEvent.change(screen.getByLabelText(/^Job title/), { target: { value: title } });
  fireEvent.click(screen.getByRole("button", { name: "Save role" }));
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

  it("adds a role: the new card is selected in Found, and focus lands on its panel heading", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    fireEvent.click(await addJobButton());
    expect(document.activeElement).toBe(screen.getByLabelText(/^Company/));
    fireEvent.change(screen.getByLabelText(/^Company/), { target: { value: "Acme Robotics" } });
    fireEvent.change(screen.getByLabelText(/^Job title/), { target: { value: "Account Executive" } });
    fireEvent.click(screen.getByRole("button", { name: "Save role" }));

    expect(await screen.findByText("Added Acme Robotics — Account Executive.")).toBeTruthy();
    expect(client.addJob).toHaveBeenCalledWith({ company: "Acme Robotics", title: "Account Executive" });
    const heading = await screen.findByRole("heading", { level: 2, name: "Acme Robotics" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    const found = screen.getByRole("region", { name: /^Found/ });
    const card = await within(found).findByRole("button", { name: /Acme Robotics/ });
    expect(card.getAttribute("aria-pressed")).toBe("true");
    expect(within(found).getByRole("heading", { level: 3 }).textContent).toBe("Found3"); // from the reloaded summary
  });

  it("keeps the draft when a card is picked, and Cancel returns focus to Add job", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    const addButton = await addJobButton();
    fireEvent.click(addButton);
    fireEvent.change(screen.getByLabelText(/^Company/), { target: { value: "Half typed" } });
    fireEvent.click(screen.getByRole("button", { name: /Northwind Labs/ }));
    await screen.findByRole("heading", { level: 2, name: "Northwind Labs" });
    fireEvent.click(addButton);
    expect((screen.getByLabelText(/^Company/) as HTMLInputElement).value).toBe("Half typed");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(document.activeElement).toBe(addButton);
    expect(await screen.findByRole("heading", { level: 2, name: "Northwind Labs" })).toBeTruthy();
  });

  it("'Show the saved role' selects the existing job and focuses it", async () => {
    const { client } = fakeServer();
    client.addJob.mockRejectedValue(new ApiError(409, "duplicate_url", "This URL is already saved as job #2: x", 2));
    render(<App client={client} />);
    fireEvent.click(await addJobButton());
    fireEvent.change(screen.getByLabelText(/^Company/), { target: { value: "Bluefin Again" } });
    fireEvent.change(screen.getByLabelText(/^Job title/), { target: { value: "Account Executive" } });
    fireEvent.change(screen.getByLabelText(/^Posting URL/), { target: { value: "https://example.com/jobs/2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save role" }));
    fireEvent.click(await screen.findByRole("button", { name: "Show the saved role" }));
    const heading = await screen.findByRole("heading", { level: 2, name: "Bluefin Studio" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(screen.getByRole("button", { name: /Bluefin Studio/ }).getAttribute("aria-pressed")).toBe("true");
  });

  it("shows typed markup and script-like text as plain text, never as HTML or a link", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    await addRole("<img src=x onerror=alert(1)>", "javascript:alert(1)");
    expect(await screen.findByRole("heading", { level: 2, name: "<img src=x onerror=alert(1)>" })).toBeTruthy();
    expect(screen.getAllByText("javascript:alert(1)").length).toBeGreaterThan(0);
    expect(document.querySelector("img")).toBeNull();
    expect(document.querySelectorAll("a")).toHaveLength(0);
  });

  it("after an add, reopening and cancelling the form leaves focus on Add job", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    const addButton = await addJobButton();
    await addRole("Acme Robotics", "Account Executive");
    const heading = await screen.findByRole("heading", { level: 2, name: "Acme Robotics" });
    await waitFor(() => expect(document.activeElement).toBe(heading));

    fireEvent.click(addButton);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await screen.findByRole("heading", { level: 2, name: "Acme Robotics" }); // the panel remounted
    await act(async () => {}); // let the panel's effects run after its load
    expect(document.activeElement).toBe(addButton);
  });

  it("pressing Add job while the form is open keeps what's there and where focus is", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    const addButton = await addJobButton();
    fireEvent.click(addButton);
    const company = screen.getByLabelText(/^Company/);
    fireEvent.change(company, { target: { value: "Half typed" } });
    fireEvent.click(screen.getByText("More details"));
    fireEvent.click(addButton);
    expect(screen.getByLabelText(/^Company/)).toBe(company); // the same element: not remounted
    expect(document.querySelector("details")?.open).toBe(true);
  });

  it("a pending focus request after an add is dropped when another card is picked first", async () => {
    const { client } = fakeServer();
    const gate = deferred<void>();
    const serve = client.getJob.getMockImplementation()!;
    client.getJob.mockImplementation(async (id: number) => {
      if (id === NEW_ID) await gate.promise; // the new job's details arrive late
      return serve(id);
    });
    render(<App client={client} />);
    await addRole("Acme Robotics", "Account Executive");
    const newCard = await screen.findByRole("button", { name: /Acme Robotics/ });

    const other = screen.getByRole("button", { name: /Northwind Labs/ });
    other.focus(); // as a real click would
    fireEvent.click(other);
    await screen.findByRole("heading", { level: 2, name: "Northwind Labs" });
    newCard.focus();
    fireEvent.click(newCard);
    gate.resolve();
    await screen.findByRole("heading", { level: 2, name: "Acme Robotics" });
    await act(async () => {});
    expect(document.activeElement).toBe(newCard); // not stolen by the panel heading
  });

  it("after an add, a later refresh doesn't take focus back to the heading", async () => {
    const { client } = fakeServer();
    const serve = client.getJob.getMockImplementation()!;
    client.getJob.mockImplementation(async (id: number) => ({ ...(await serve(id)), next_statuses: ["tailored", "passed"] }));
    render(<App client={client} />);
    await addRole("Acme Robotics", "Account Executive");
    const heading = await screen.findByRole("heading", { level: 2, name: "Acme Robotics" });
    await waitFor(() => expect(document.activeElement).toBe(heading));

    const note = await screen.findByLabelText("Note (optional)");
    note.focus();
    const loads = client.getJob.mock.calls.length;
    showTab(); // the tab becomes visible again: everything refreshes, including this job's details
    await waitFor(() => expect(client.getJob.mock.calls.length).toBeGreaterThan(loads));
    await act(async () => {}); // let the panel's effects run after the reload
    expect(document.activeElement).toBe(note);
  });

  it("shows the server's message when the first load fails", async () => {
    const failing = Promise.reject(new ApiError(503, "database_busy", "The database is busy. Try again."));
    render(<App client={fakeClient({ summary: failing })} />);
    expect((await screen.findByRole("alert")).textContent).toContain("The database is busy. Try again.");
  });
});
