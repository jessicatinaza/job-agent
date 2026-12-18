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
    getJobs: vi.fn((_reached?: Status) => jobs()),
    getJob: vi.fn((id: number) => Promise.resolve(detailFor(JOBS.find((j) => j.id === id)!))),
    moveJob: vi.fn((_id: number, _status: Status, _note: string | null): Promise<Job> =>
      Promise.reject(new Error("moveJob not expected in this test"))),
    undoJob: vi.fn((_id: number): Promise<Job> => Promise.reject(new Error("undoJob not expected in this test"))),
    addJob: vi.fn((_fields: JobCreate): Promise<Job> => Promise.reject(new Error("addJob not expected in this test"))),
  };
}

const NEW_ID = 3; // the id the fake server gives an added job

// Fictional history for the fake server's ?reached=: which statuses each job ever reached
// besides Found (every job starts there) and its current status.
const SERVER_JOBS: Job[] = [
  ...JOBS, // 1 Northwind Labs and 2 Bluefin Studio: Found, never applied
  makeJob({ id: 11, company: "Pinecone Health", status: "interview" }),
  makeJob({ id: 12, company: "Harborlight Supply", title: "Partner Manager", status: "rejected" }),
  makeJob({ id: 13, company: "Copperleaf Partners", status: "offer" }),
];
const EVER: Record<number, Status[]> = {
  11: ["applied", "interview"],
  12: ["applied"],
  13: ["applied", "interview", "offer"],
};
const reachedBy = (job: Job): Status[] => ["found", ...(EVER[job.id] ?? []), job.status];

/** A fake server with a mutable job list. Jobs, details and the summary follow it: current
 *  counts from each job's status, ever counts from the same EVER history that answers
 *  ?reached= (so Applied is 3 and Interviews 2, never 0). addJob puts the new job first in Found. */
function fakeServer() {
  let jobs = [...SERVER_JOBS];
  const client = fakeClient({ jobs: () => Promise.resolve(jobs) });
  client.getJobs.mockImplementation((reached?: Status) =>
    Promise.resolve(reached ? jobs.filter((j) => EVER[j.id]?.includes(reached)) : jobs),
  );
  client.getSummary.mockImplementation(() => {
    const current = counts();
    const ever = counts();
    for (const job of jobs) {
      current[job.status] += 1;
      for (const status of new Set(reachedBy(job))) ever[status] += 1;
    }
    return Promise.resolve({ ...SUMMARY, current, ever });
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

const tileButton = (label: string) =>
  screen.findByRole<HTMLButtonElement>("button", { name: new RegExp(`^${label}:`) });
const bar = () => document.querySelector(".filter-bar__text")?.textContent ?? null; // null: no bar
const header = (label: string) =>
  within(screen.getByRole("region", { name: new RegExp(`^${label}`) })).getByRole("heading", { level: 3 }).textContent;
const board = () => screen.getByRole("region", { name: "Board" });
const searchbox = () => screen.getByRole<HTMLInputElement>("searchbox", { name: "Search roles" });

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
  it("renders the header, hero and board from the API, with no status legend", async () => {
    render(<App client={fakeClient()} />);
    expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("4 roles in motion");
    // The status legend is gone; Rejected and Skipped are counted on the Closed row instead.
    expect(screen.queryByRole("heading", { name: "Current status" })).toBeNull();
    const closedCounts = screen.getByRole("list", { name: "Closed counts" });
    expect(within(closedCounts).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Rejected1", "Skipped0"]);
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

  it("shows the session's database file name in the header", async () => {
    const { unmount } = render(<App client={fakeClient({ demo: true })} />);
    await screen.findByRole("heading", { level: 1 });
    expect(document.querySelector(".header__db")?.textContent).toBe("Database: demo.db");
    unmount();
    render(<App client={fakeClient({ demo: false })} />);
    await screen.findByRole("heading", { level: 1 });
    expect(document.querySelector(".header__db")?.textContent).toBe("Database: jobs.db");
  });

  it("with nothing tracked, every part of the page says so plainly", async () => {
    const empty: Summary = { total: 0, active: 0, interview_rate: null, current: counts(), ever: counts() };
    render(<App client={fakeClient({ summary: Promise.resolve(empty), jobs: () => Promise.resolve([]) })} />);
    expect((await screen.findByRole("heading", { level: 1 })).textContent).toBe("0 roles in motion");
    expect(screen.getByText("Nothing tracked yet.")).toBeTruthy();
    expect(screen.getAllByText("Nothing here")).toHaveLength(6);
    expect(screen.getByText("Nothing closed yet")).toBeTruthy();
    expect(screen.queryByText("No roles yet. Use Add job to save your first one.")).not.toBeNull();
    expect(screen.queryByText(/Select a role/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/\b(None|null|undefined|NaN)\b/);
  });

  it("a search that matches nothing, while jobs exist, keeps 'Select a role…'", async () => {
    render(<App client={fakeServer().client} />);
    await screen.findByRole("button", { name: /Northwind Labs/ }); // the board has loaded
    fireEvent.change(searchbox(), { target: { value: "no such company" } });
    expect(bar()).toBe("No roles match these filters.");
    expect(screen.queryByText("Select a role to see its history and what you can do next.")).not.toBeNull();
    expect(screen.queryByText(/No roles yet/)).toBeNull();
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

  it("the fake server's tiles come from its history: Applied 3, Interviews 2, Offers 1", async () => {
    render(<App client={fakeServer().client} />);
    expect((await tileButton("Applied")).getAttribute("aria-label")).toBe("Applied: 3 roles. Show the roles that reached Applied.");
    expect((await tileButton("Interviews")).getAttribute("aria-label")).toBe("Interviews: 2 roles. Show the roles that reached Interview.");
    expect((await tileButton("Offers")).getAttribute("aria-label")).toBe("Offers: 1 role. Show the roles in Offer right now.");
  });

  it("Applied asks the API for ?reached=applied, filters the board, and shows 'x of y'; pressing again resets", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    fireEvent.click(await tileButton("Applied"));
    await waitFor(() => expect(bar()).toBe("Showing 3 roles that reached Applied."));
    expect(client.getJobs).toHaveBeenLastCalledWith("applied");
    expect(header("Found")).toBe("Found0 of 2 shown");
    expect(header("Interview")).toBe("Interview1 of 1 shown");
    expect(screen.queryByRole("button", { name: /Northwind Labs/ })).toBeNull();
    fireEvent.click(await tileButton("Applied"));
    await waitFor(() => expect(bar()).toBeNull());
    expect(client.getJobs).toHaveBeenLastCalledWith(undefined);
    expect(header("Found")).toBe("Found2");
  });

  it("Offers filters the loaded list by current status, without asking for ?reached=", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    fireEvent.click(await tileButton("Offers"));
    await waitFor(() => expect(bar()).toBe("Showing 1 role in Offer right now."));
    expect(client.getJobs.mock.calls.every(([reached]) => reached === undefined)).toBe(true);
    expect(screen.getByRole("button", { name: /Copperleaf Partners/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Pinecone Health/ })).toBeNull();
    expect(header("Offer")).toBe("Offer1 of 1 shown");
  });

  it("search combines with a tile; Clear filters resets both and focuses search", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    fireEvent.click(await tileButton("Interviews"));
    await waitFor(() => expect(bar()).toBe("Showing 2 roles that reached Interview."));
    fireEvent.change(searchbox(), { target: { value: "  PINE " } });
    expect(bar()).toBe('Showing 1 role that reached Interview, matching "PINE".');
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(document.activeElement).toBe(searchbox());
    expect(searchbox().value).toBe("");
    await waitFor(() => expect(bar()).toBeNull());
    expect((await tileButton("Interviews")).getAttribute("aria-pressed")).toBe("false");
    expect(client.getJobs).toHaveBeenLastCalledWith(undefined);
  });

  it("with search only, 'Showing N roles' counts cards in the columns and the Closed row", async () => {
    render(<App client={fakeServer().client} />);
    await screen.findByRole("button", { name: /Northwind Labs/ }); // the board has loaded
    fireEvent.change(searchbox(), { target: { value: "partner" } }); // a title in Closed, a company in Offer
    expect(bar()).toBe('Showing 2 roles, matching "partner".');
    expect(within(screen.getByRole("region", { name: "Closed" })).getByRole("button", { name: /Harborlight Supply/ })).toBeTruthy();
    expect(within(screen.getByRole("region", { name: /^Offer/ })).getByRole("button", { name: /Copperleaf Partners/ })).toBeTruthy();
  });

  it("while a tile's list loads, the board and filter bar keep describing the loaded list", async () => {
    const { client } = fakeServer();
    const gate = deferred<Job[]>();
    const serve = client.getJobs.getMockImplementation()!;
    client.getJobs.mockImplementation((reached?: Status) => (reached === "applied" ? gate.promise : serve(reached)));
    render(<App client={client} />);
    const applied = await tileButton("Applied");
    fireEvent.click(applied);
    expect(applied.getAttribute("aria-pressed")).toBe("true"); // what the person pressed
    expect(board().getAttribute("aria-busy")).toBe("true");
    expect(bar()).toBeNull(); // no claim about a list that hasn't arrived
    expect(header("Found")).toBe("Found2");
    await act(async () => gate.resolve(SERVER_JOBS.filter((j) => EVER[j.id]?.includes("applied"))));
    await waitFor(() => expect(bar()).toBe("Showing 3 roles that reached Applied."));
    expect(board().getAttribute("aria-busy")).toBeNull();
  });

  it("a tile press whose request fails reverts the tile and the filter bar, with the refresh notice", async () => {
    const { client } = fakeServer();
    const serve = client.getJobs.getMockImplementation()!;
    client.getJobs.mockImplementation((reached?: Status) =>
      reached === "applied" ? Promise.reject(new ApiError(503, "database_busy", "Busy.")) : serve(reached),
    );
    render(<App client={client} />);
    const applied = await tileButton("Applied");
    fireEvent.click(applied);
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't refresh");
    await waitFor(() => expect(applied.getAttribute("aria-pressed")).toBe("false"));
    expect(bar()).toBeNull();
    expect(header("Found")).toBe("Found2");
    expect(board().getAttribute("aria-busy")).toBeNull();
    await act(async () => {});
    expect(screen.getByRole("alert")).toBeTruthy(); // the revert didn't start a load that clears the notice
  });

  it("a refresh while Applied is active asks for ?reached=applied again and keeps the filter", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    fireEvent.click(await tileButton("Applied"));
    await waitFor(() => expect(bar()).toBe("Showing 3 roles that reached Applied."));
    const calls = client.getJobs.mock.calls.length;
    showTab();
    await waitFor(() => expect(client.getJobs.mock.calls.length).toBe(calls + 1));
    expect(client.getJobs).toHaveBeenLastCalledWith("applied");
    await act(async () => {});
    expect(bar()).toBe("Showing 3 roles that reached Applied.");
  });

  it("a late response for an earlier tile doesn't overwrite a newer one", async () => {
    const { client } = fakeServer();
    const held = deferred<Job[]>();
    const serve = client.getJobs.getMockImplementation()!;
    client.getJobs.mockImplementation((reached?: Status) => (reached === "applied" ? held.promise : serve(reached)));
    render(<App client={client} />);
    fireEvent.click(await tileButton("Applied"));
    fireEvent.click(await tileButton("Interviews"));
    await waitFor(() => expect(bar()).toBe("Showing 2 roles that reached Interview."));
    await act(async () => held.resolve(SERVER_JOBS)); // the older Applied request answers last
    expect(bar()).toBe("Showing 2 roles that reached Interview.");
    expect(screen.queryByRole("button", { name: /Northwind Labs/ })).toBeNull();
  });

  it("keeps a selected job selected while a filter hides its card", async () => {
    render(<App client={fakeServer().client} />);
    fireEvent.click(await screen.findByRole("button", { name: /Northwind Labs/ }));
    await screen.findByRole("heading", { level: 2, name: "Northwind Labs" });
    fireEvent.change(searchbox(), { target: { value: "pine" } });
    expect(screen.queryByRole("button", { name: /Northwind Labs/ })).toBeNull();
    expect(screen.getByRole("heading", { level: 2, name: "Northwind Labs" })).toBeTruthy(); // still in the panel
    fireEvent.change(searchbox(), { target: { value: "" } });
    expect(screen.getByRole("button", { name: /Northwind Labs/ }).getAttribute("aria-pressed")).toBe("true");
  });

  it("an add while Applied is active clears filters and leaves exactly one visible, selected, focused new card", async () => {
    const { client } = fakeServer();
    render(<App client={client} />);
    fireEvent.click(await tileButton("Applied"));
    await waitFor(() => expect(bar()).toBe("Showing 3 roles that reached Applied."));
    fireEvent.change(searchbox(), { target: { value: "north" } });
    await addRole("Acme Robotics", "Account Executive"); // reloads twice: the filter clears and the list refreshes
    const heading = await screen.findByRole("heading", { level: 2, name: "Acme Robotics" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    await waitFor(() => expect(bar()).toBeNull());
    const cards = await screen.findAllByRole("button", { name: /Acme Robotics/ });
    expect(cards).toHaveLength(1);
    expect(cards[0]!.getAttribute("aria-pressed")).toBe("true");
    expect(searchbox().value).toBe("");
    expect((await tileButton("Applied")).getAttribute("aria-pressed")).toBe("false");
    expect(client.getJobs).toHaveBeenLastCalledWith(undefined);
  });

  it("'Show the saved role' while filtering clears the filters and selects the existing job", async () => {
    const { client } = fakeServer();
    client.addJob.mockRejectedValue(new ApiError(409, "duplicate_url", "This URL is already saved as job #2: x", 2));
    render(<App client={client} />);
    fireEvent.click(await tileButton("Applied"));
    await waitFor(() => expect(bar()).toBe("Showing 3 roles that reached Applied."));
    fireEvent.click(await addJobButton());
    fireEvent.change(screen.getByLabelText(/^Company/), { target: { value: "Bluefin Again" } });
    fireEvent.change(screen.getByLabelText(/^Job title/), { target: { value: "Account Executive" } });
    fireEvent.change(screen.getByLabelText(/^Posting URL/), { target: { value: "https://example.com/jobs/2" } });
    fireEvent.click(screen.getByRole("button", { name: "Save role" }));
    fireEvent.click(await screen.findByRole("button", { name: "Show the saved role" }));
    const heading = await screen.findByRole("heading", { level: 2, name: "Bluefin Studio" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    await waitFor(() => expect(bar()).toBeNull());
    expect((await screen.findByRole("button", { name: /Bluefin Studio/ })).getAttribute("aria-pressed")).toBe("true");
  });

  it("shows the server's message when the first load fails", async () => {
    const failing = Promise.reject(new ApiError(503, "database_busy", "The database is busy. Try again."));
    render(<App client={fakeClient({ summary: failing })} />);
    expect((await screen.findByRole("alert")).textContent).toContain("The database is busy. Try again.");
  });
});
