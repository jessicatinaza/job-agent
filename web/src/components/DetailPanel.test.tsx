import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, type ApiClient, type JobDetail } from "../api/client";
import { rule, value } from "../test/css";
import { change, detailFor, makeJob } from "../test/fixtures";
import panelCss from "./DetailPanel.css?raw";
import { DetailPanel, Timeline } from "./DetailPanel";

const HISTORY = Object.freeze([
  change(1, "found", null, "2026-11-07T12:00:00Z"),
  change(2, "tailored", "found", "2026-11-12T12:00:00.204511Z", "Rewrote the summary"),
  change(3, "approved", "tailored", "2026-11-20T12:00:00.731002Z"),
]);

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => ((resolve = res), (reject = rej)));
  return { promise, resolve, reject };
}

/** The panel's client: getJob as given; moveJob and undoJob unused unless a test sets them. */
const panelClient = (
  getJob: ApiClient["getJob"],
  more: Partial<Pick<ApiClient, "moveJob" | "undoJob">> = {},
) => ({ getJob, moveJob: vi.fn(), undoJob: vi.fn(), ...more });
const noop = () => {};

const after = (a: Node, b: Node) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;

// jsdom has no layout; these are the heights a browser would report (see ClampedText.test.tsx).
function fakeHeights(full: number, visible: number) {
  Object.defineProperty(HTMLElement.prototype, "scrollHeight", { configurable: true, get: () => full });
  Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => visible });
}
afterEach(() => {
  Reflect.deleteProperty(HTMLElement.prototype, "scrollHeight");
  Reflect.deleteProperty(HTMLElement.prototype, "clientHeight");
});

const statuses = () => [...document.querySelectorAll(".timeline__status")].map((el) => el.textContent);
const company = () => screen.getByRole("heading", { level: 2 }).textContent;

describe("Timeline", () => {
  it("shows newest first and never changes the API's array", () => {
    const { unmount } = render(<Timeline history={HISTORY} />);
    const first = statuses();
    unmount();
    render(<Timeline history={HISTORY} />); // a second render must not see a reversed array
    expect(statuses()).toEqual(first);
    expect(first).toEqual(["Approved", "Tailored", "Found"]);
    expect(HISTORY.map((c) => c.id)).toEqual([1, 2, 3]); // still oldest first
  });

  it("shows the date and an optional note", () => {
    render(<Timeline history={HISTORY} />);
    expect(screen.getByText("Nov 12, 2026").getAttribute("datetime")).toBe("2026-11-12T12:00:00.204511Z");
    expect(screen.getByText("Rewrote the summary")).toBeTruthy();
    expect(document.querySelectorAll(".timeline__note")).toHaveLength(2);
  });

  it("labels the creation entry 'Added to tracker', and only that one", () => {
    render(<Timeline history={HISTORY} />); // entry 1: no from status, no note; entry 3: from tailored, no note
    const notes = [...document.querySelectorAll(".timeline__note")].map((el) => el.textContent);
    expect(notes).toEqual(["Rewrote the summary", "Added to tracker"]); // newest first
  });

  it("shows the creation entry's own note instead, when it has one", () => {
    render(<Timeline history={[change(1, "found", null, "2026-11-07T12:00:00Z", "Found on a referral")]} />);
    expect(screen.getByText("Found on a referral")).toBeTruthy();
    expect(screen.queryByText("Added to tracker")).toBeNull();
  });
});

describe("DetailPanel", () => {
  const job = makeJob({ id: 7, company: "Northwind Labs", status: "approved", work_arrangement: "hybrid", location: "Lisbon" });

  it("shows the posting link under the meta line, before Next moves", async () => {
    const withUrl = makeJob({ id: 7, company: "Acme", url: "https://careers.example.com/7", location: "Riverton" });
    render(<DetailPanel client={panelClient(() => Promise.resolve(detailFor(withUrl)))} jobId={7} refreshKey={0} onChanged={noop} />);
    const link = await screen.findByRole("link", { name: /^View posting on careers\.example\.com/ });
    expect(after(document.querySelector(".panel__meta")!, link)).toBe(true);
    expect(after(link, document.querySelector(".moves")!)).toBe(true);
  });

  it("shows Details after Next moves and before History", async () => {
    const withNotes = makeJob({ id: 7, notes: "Call Pat on Friday" });
    render(<DetailPanel client={panelClient(() => Promise.resolve(detailFor(withNotes)))} jobId={7} refreshKey={0} onChanged={noop} />);
    const details = await screen.findByRole("region", { name: "Details" });
    expect(after(document.querySelector(".moves")!, details)).toBe(true);
    expect(after(details, screen.getByRole("heading", { name: "History" }))).toBe(true);
  });

  it("starts another job's description collapsed, even when the text is the same", async () => {
    fakeHeights(300, 120); // cut off
    const description = "Same description on both postings.\n".repeat(20);
    const jobs = { 1: makeJob({ id: 1, company: "Acme", description }), 2: makeJob({ id: 2, company: "Bluefin Studio", description }) };
    const client = panelClient((id: number) => Promise.resolve(detailFor(jobs[id as 1 | 2])));
    const { rerender } = render(<DetailPanel client={client} jobId={1} refreshKey={0} onChanged={noop} />);
    fireEvent.click(await screen.findByRole("button", { name: "Show more of the description" }));
    expect(screen.getByRole("button", { name: "Show less of the description" })).toBeTruthy();
    rerender(<DetailPanel client={client} jobId={2} refreshKey={0} onChanged={noop} />);
    await screen.findByRole("heading", { level: 2, name: "Bluefin Studio" });
    const button = screen.getByRole("button", { name: "Show more of the description" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(document.querySelector(".clamped")!.classList.contains("clamped--collapsed")).toBe(true);
  });

  it("says there are no roles yet when the API has none", () => {
    render(<DetailPanel client={panelClient(vi.fn())} jobId={null} refreshKey={0} onChanged={noop} noJobs />);
    expect(screen.getByText("No roles yet. Use Add job to save your first one.")).toBeTruthy();
    expect(screen.queryByText(/Select a role/)).toBeNull();
  });

  it("asks you to pick a job when nothing is selected", () => {
    render(<DetailPanel client={panelClient(vi.fn())} jobId={null} refreshKey={0} onChanged={noop} />);
    expect(screen.getByText("Select a role to see its history and what you can do next.")).toBeTruthy();
  });

  it("shows a loading state, then the job", async () => {
    const pending = deferred<JobDetail>();
    render(<DetailPanel client={panelClient(() => pending.promise)} jobId={7} refreshKey={0} onChanged={noop} />);
    expect(screen.getByRole("status").textContent).toBe("Loading job details…");
    expect(screen.getByLabelText("Job details").getAttribute("aria-busy")).toBe("true");
    pending.resolve(detailFor(job, [...HISTORY]));
    expect((await screen.findByRole("heading", { level: 2 })).textContent).toBe("Northwind Labs");
    expect(screen.getByText("Hybrid · Lisbon")).toBeTruthy();
    expect(document.querySelector(".status-chip")?.getAttribute("data-status")).toBe("approved");
  });

  it("shows the server's error and can try again when there is nothing to show", async () => {
    const getJob = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(503, "database_busy", "The database is busy."))
      .mockResolvedValueOnce(detailFor(job));
    render(<DetailPanel client={panelClient(getJob)} jobId={7} refreshKey={0} onChanged={noop} />);
    expect((await screen.findByRole("alert")).textContent).toContain("The database is busy.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect((await screen.findByRole("heading", { level: 2 })).textContent).toBe("Northwind Labs");
    expect(getJob).toHaveBeenCalledTimes(2);
  });

  it("ignores a late response for a job that is no longer selected", async () => {
    const first = deferred<JobDetail>();
    const second = deferred<JobDetail>();
    const client = panelClient(vi.fn((id: number) => (id === 1 ? first.promise : second.promise)));
    const { rerender } = render(<DetailPanel client={client} jobId={1} refreshKey={0} onChanged={noop} />);
    rerender(<DetailPanel client={client} jobId={2} refreshKey={0} onChanged={noop} />);
    await act(async () => {
      second.resolve(detailFor(makeJob({ id: 2, company: "Bluefin Studio" })));
      await second.promise;
    });
    expect(company()).toBe("Bluefin Studio");
    // The stale response arrives last; act() flushes any state update it would cause.
    await act(async () => {
      first.resolve(detailFor(makeJob({ id: 1, company: "Old Selection Inc" })));
      await first.promise;
    });
    expect(company()).toBe("Bluefin Studio");
  });

  it("reloads the same job on refresh without flashing the loading state", async () => {
    const later = deferred<JobDetail>();
    const client = panelClient(vi.fn().mockResolvedValueOnce(detailFor(job)).mockReturnValueOnce(later.promise));
    const { rerender } = render(<DetailPanel client={client} jobId={7} refreshKey={0} onChanged={noop} />);
    await screen.findByRole("heading", { level: 2 });
    rerender(<DetailPanel client={client} jobId={7} refreshKey={1} onChanged={noop} />);
    expect(screen.queryByText("Loading job details…")).toBeNull(); // still showing the job
    later.resolve(detailFor(job, [...HISTORY]));
    expect(await screen.findByText("Rewrote the summary")).toBeTruthy();
  });

  it("keeps the last loaded job on screen when a quiet refresh fails", async () => {
    const getJob = vi
      .fn()
      .mockResolvedValueOnce(detailFor(job, [...HISTORY]))
      .mockRejectedValueOnce(new ApiError(503, "database_busy", "The database is busy."))
      .mockResolvedValueOnce(detailFor(job, [...HISTORY]));
    const client = panelClient(getJob);
    const { rerender } = render(<DetailPanel client={client} jobId={7} refreshKey={0} onChanged={noop} />);
    await screen.findByRole("heading", { level: 2 });

    rerender(<DetailPanel client={client} jobId={7} refreshKey={1} onChanged={noop} />);
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't refresh this job: The database is busy.");
    expect(company()).toBe("Northwind Labs"); // still the job, not the error screen
    expect(screen.getByText("Rewrote the summary")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();

    rerender(<DetailPanel client={client} jobId={7} refreshKey={2} onChanged={noop} />); // the next refresh works
    await act(async () => {
      await getJob.mock.results[2]!.value;
    });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(company()).toBe("Northwind Labs");
  });

  it("a failed refresh after a move still unlocks the buttons", async () => {
    const withMoves: JobDetail = {
      ...detailFor(job, [...HISTORY]),
      next_statuses: ["applied", "rejected"],
      undoable: HISTORY[2]!,
    };
    const getJob = vi
      .fn()
      .mockResolvedValueOnce(withMoves)
      .mockRejectedValueOnce(new ApiError(503, "database_busy", "The database is busy."));
    const moveJob = vi.fn().mockResolvedValue({ ...job, status: "applied" });
    const client = panelClient(getJob, { moveJob });
    const onChanged = vi.fn();
    const { rerender } = render(<DetailPanel client={client} jobId={7} refreshKey={0} onChanged={onChanged} />);

    fireEvent.click(await screen.findByRole("button", { name: "Move to Applied" }));
    await screen.findByText("Moved to Applied.");
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Move to Rejected" })).toHaveProperty("disabled", true);

    // What App does when onChanged is called: bump the refresh key. This refresh fails.
    rerender(<DetailPanel client={client} jobId={7} refreshKey={1} onChanged={onChanged} />);
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't refresh this job");
    expect(document.querySelectorAll(".moves")).toHaveLength(1); // one Next moves section, never two
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Move to Rejected" })).toHaveProperty("disabled", false),
    );
  });

  it("focuses the company heading when asked, and reports it handled", async () => {
    const onFocusHandled = vi.fn();
    render(
      <DetailPanel
        client={panelClient(vi.fn().mockResolvedValue(detailFor(job)))}
        jobId={7}
        refreshKey={0}
        onChanged={noop}
        focusHeadingId={7}
        onFocusHandled={onFocusHandled}
      />,
    );
    const heading = await screen.findByRole("heading", { level: 2, name: "Northwind Labs" });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    expect(onFocusHandled).toHaveBeenCalledTimes(1);
  });

  it("doesn't focus a heading for a different job", async () => {
    const onFocusHandled = vi.fn();
    render(
      <DetailPanel
        client={panelClient(vi.fn().mockResolvedValue(detailFor(job)))}
        jobId={7}
        refreshKey={0}
        onChanged={noop}
        focusHeadingId={8}
        onFocusHandled={onFocusHandled}
      />,
    );
    const heading = await screen.findByRole("heading", { level: 2, name: "Northwind Labs" });
    expect(document.activeElement).not.toBe(heading);
    expect(onFocusHandled).not.toHaveBeenCalled();
  });
});

// jsdom has no layout, so this checks the CSS; the scratchpad overflow check confirms it
// in a real browser.
describe("DetailPanel CSS", () => {
  it.each([".panel__company", ".panel__title", ".panel__meta"])(
    "wraps a long unbroken word in %s instead of widening the page",
    (selector) => {
      expect(value(rule(panelCss, selector), "overflow-wrap")).toBe("anywhere");
    },
  );
});
