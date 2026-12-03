import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError, type JobDetail } from "../api/client";
import { change, detailFor, makeJob } from "../test/fixtures";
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
    expect(document.querySelectorAll(".timeline__note")).toHaveLength(1);
  });
});

describe("DetailPanel", () => {
  const job = makeJob({ id: 7, company: "Northwind Labs", status: "approved", work_arrangement: "hybrid", location: "Lisbon" });

  it("asks you to pick a job when nothing is selected", () => {
    render(<DetailPanel client={{ getJob: vi.fn() }} jobId={null} refreshKey={0} />);
    expect(screen.getByText("Select a role to see its history and what you can do next.")).toBeTruthy();
  });

  it("shows a loading state, then the job", async () => {
    const pending = deferred<JobDetail>();
    render(<DetailPanel client={{ getJob: () => pending.promise }} jobId={7} refreshKey={0} />);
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
    render(<DetailPanel client={{ getJob }} jobId={7} refreshKey={0} />);
    expect((await screen.findByRole("alert")).textContent).toContain("The database is busy.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect((await screen.findByRole("heading", { level: 2 })).textContent).toBe("Northwind Labs");
    expect(getJob).toHaveBeenCalledTimes(2);
  });

  it("ignores a late response for a job that is no longer selected", async () => {
    const first = deferred<JobDetail>();
    const second = deferred<JobDetail>();
    const getJob = vi.fn((id: number) => (id === 1 ? first.promise : second.promise));
    const { rerender } = render(<DetailPanel client={{ getJob }} jobId={1} refreshKey={0} />);
    rerender(<DetailPanel client={{ getJob }} jobId={2} refreshKey={0} />);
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
    const getJob = vi.fn().mockResolvedValueOnce(detailFor(job)).mockReturnValueOnce(later.promise);
    const { rerender } = render(<DetailPanel client={{ getJob }} jobId={7} refreshKey={0} />);
    await screen.findByRole("heading", { level: 2 });
    rerender(<DetailPanel client={{ getJob }} jobId={7} refreshKey={1} />);
    expect(screen.queryByRole("status")).toBeNull(); // still showing the job
    later.resolve(detailFor(job, [...HISTORY]));
    expect(await screen.findByText("Rewrote the summary")).toBeTruthy();
  });

  it("keeps the last loaded job on screen when a quiet refresh fails", async () => {
    const getJob = vi
      .fn()
      .mockResolvedValueOnce(detailFor(job, [...HISTORY]))
      .mockRejectedValueOnce(new ApiError(503, "database_busy", "The database is busy."))
      .mockResolvedValueOnce(detailFor(job, [...HISTORY]));
    const { rerender } = render(<DetailPanel client={{ getJob }} jobId={7} refreshKey={0} />);
    await screen.findByRole("heading", { level: 2 });

    rerender(<DetailPanel client={{ getJob }} jobId={7} refreshKey={1} />);
    expect((await screen.findByRole("alert")).textContent).toContain("Couldn't refresh this job: The database is busy.");
    expect(company()).toBe("Northwind Labs"); // still the job, not the error screen
    expect(screen.getByText("Rewrote the summary")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();

    rerender(<DetailPanel client={{ getJob }} jobId={7} refreshKey={2} />); // the next refresh works
    await act(async () => {
      await getJob.mock.results[2]!.value;
    });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(company()).toBe("Northwind Labs");
  });
});
