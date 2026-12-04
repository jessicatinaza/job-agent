import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import openapiJson from "../../openapi.json?raw";
import { ApiError, type Job, type JobDetail } from "../api/client";
import { STATUS_ORDER } from "../status";
import { change, makeJob } from "../test/fixtures";
import { actionError, NextMoves, NOTE_MAX } from "./NextMoves";

const JOB = makeJob({ id: 7, company: "Northwind Labs", status: "approved" });
const FOUND = change(1, "found", null, "2026-11-07T12:00:00Z");
const TAILORED = change(2, "tailored", "found", "2026-11-12T12:00:00.204511Z");
const APPROVED = change(3, "approved", "tailored", "2026-11-20T12:00:00.731002Z");

const detail = (o: Partial<JobDetail> = {}): JobDetail => ({
  job: JOB,
  history: [FOUND, TAILORED, APPROVED],
  next_statuses: ["applied", "rejected", "passed"],
  undoable: APPROVED,
  ...o,
});
const moved = (status: Job["status"]): Job => ({ ...JOB, status });

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => (resolve = res));
  return { promise, resolve };
}

function setup(d = detail(), moveJob = vi.fn(), undoJob = vi.fn()) {
  const onChanged = vi.fn();
  const client = { moveJob, undoJob };
  const view = render(<NextMoves client={client} detail={d} loads={1} onChanged={onChanged} />);
  /** The panel's refresh finished: new details (or the same, after a failed refresh). */
  const settle = (next = d, loads = 2) =>
    view.rerender(<NextMoves client={client} detail={next} loads={loads} onChanged={onChanged} />);
  return { onChanged, moveJob, undoJob, settle };
}

const heading = () => screen.getByRole("heading", { name: "Next moves" });
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const undo = () => button(/^Undo last change/);
const noteField = () => screen.getByLabelText<HTMLInputElement>("Note (optional)");
const busy = (msg: string) => new ApiError(503, "database_busy", msg);

describe("NextMoves", () => {
  it("offers the API's moves in its order, labelled from status.ts", () => {
    setup();
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Move to Applied", "Move to Rejected", "Skip this role",
    ]);
  });

  it("shows the final-status sentence, and no moves or note, for a terminal status", () => {
    setup(detail({ job: moved("offer"), next_statuses: [] }));
    expect(screen.getByText("This is a final status. Use Undo to correct a mistake.")).toBeTruthy();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
    expect(screen.queryByLabelText("Note (optional)")).toBeNull();
  });

  it("disables Undo for a job whose only history entry is its first Found", () => {
    setup(detail({ job: makeJob({ id: 7 }), history: [FOUND], next_statuses: ["tailored", "passed"], undoable: null }));
    expect(undo()).toHaveProperty("disabled", true);
    expect(undo().textContent).not.toContain("Back to");
  });

  it("names the status Undo goes back to", () => {
    setup();
    expect(undo().textContent).toContain("Back to Tailored");
  });

  it("limits the note to the API's maximum", () => {
    const note = JSON.parse(openapiJson).components.schemas.StatusUpdate.properties.note;
    expect(JSON.stringify(note)).toContain(`"maxLength":${NOTE_MAX}`);
    setup();
    expect(noteField().maxLength).toBe(NOTE_MAX);
  });

  it.each([
    ["  resume v2  ", "resume v2"],
    ["", null],
    ["   ", null],
  ])("sends the note %j as %j", async (typed, sent) => {
    const { moveJob } = setup(detail(), vi.fn().mockResolvedValue(moved("applied")));
    fireEvent.change(noteField(), { target: { value: typed } });
    fireEvent.click(button("Move to Applied"));
    await screen.findByText("Moved to Applied.");
    expect(moveJob).toHaveBeenCalledWith(7, "applied", sent);
  });

  it("sends one request for a double click, and locks every action while it runs", () => {
    const pending = deferred<Job>();
    const { moveJob } = setup(detail(), vi.fn(() => pending.promise));
    fireEvent.click(button("Move to Applied"));
    fireEvent.click(button("Move to Applied"));
    expect(moveJob).toHaveBeenCalledTimes(1);
    for (const b of screen.getAllByRole("button")) expect(b).toHaveProperty("disabled", true);
    expect(noteField().disabled).toBe(true);
    expect(heading().closest("section")?.getAttribute("aria-busy")).toBe("true");
  });

  it("after a move: confirms it, clears the note, refreshes, focuses the heading, and unlocks on the next load", async () => {
    const { onChanged, settle } = setup(detail(), vi.fn().mockResolvedValue(moved("applied")));
    fireEvent.change(noteField(), { target: { value: "resume v2" } });
    fireEvent.click(button("Move to Applied"));
    await screen.findByText("Moved to Applied.");
    expect(screen.getByRole("status").textContent).toBe("Moved to Applied.");
    expect(noteField().value).toBe("");
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(heading());
    expect(button("Move to Rejected")).toHaveProperty("disabled", true); // stale until refreshed

    settle(detail({ job: moved("applied"), next_statuses: ["interview", "rejected", "passed"] }));
    expect(button("Move to Interview")).toHaveProperty("disabled", false);
  });

  it("keeps an empty live region last in the section, and shows the confirmation as a box inside it", async () => {
    setup(detail(), vi.fn().mockResolvedValue(moved("applied")));
    const live = screen.getByRole("status");
    expect(live.textContent).toBe("");
    expect(live.querySelector(".moves__done")).toBeNull();
    expect(live.parentElement?.lastElementChild).toBe(live); // below everything: nothing above it moves
    fireEvent.click(button("Move to Applied"));
    await screen.findByText("Moved to Applied.");
    expect(screen.getByRole("status")).toBe(live); // the same element, so it's announced politely
    expect(live.querySelector(".moves__done svg")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("after a failed move: keeps the note, shows the server's message, and returns focus to the button", async () => {
    const { onChanged } = setup(detail(), vi.fn().mockRejectedValue(busy("The database is busy.")));
    fireEvent.change(noteField(), { target: { value: "resume v2" } });
    fireEvent.click(button("Move to Applied"));
    expect((await screen.findByRole("alert")).textContent).toBe("The database is busy.");
    expect(noteField().value).toBe("resume v2");
    expect(onChanged).not.toHaveBeenCalled();
    await waitFor(() => expect(document.activeElement).toBe(button("Move to Applied")));
    expect(button("Move to Applied")).toHaveProperty("disabled", false);
  });

  const stale = () => new ApiError(409, "invalid_transition", "Cannot move from 'approved' to 'passed'. Allowed: applied");

  it("invalid_transition: the UI's message; reloads; focus back on the button if it's still there", async () => {
    const { onChanged, settle } = setup(detail(), vi.fn().mockRejectedValue(stale()));
    fireEvent.click(button("Skip this role"));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "That move isn't available anymore. This job has been refreshed to show what's possible now.",
    );
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(button("Skip this role")).toHaveProperty("disabled", true); // until the reload finishes
    settle();
    await waitFor(() => expect(document.activeElement).toBe(button("Skip this role")));
  });

  it("invalid_transition: focus goes to the heading when the reload removed the button", async () => {
    const { settle } = setup(detail(), vi.fn().mockRejectedValue(stale()));
    fireEvent.click(button("Skip this role"));
    await screen.findByRole("alert");
    settle(detail({ job: moved("rejected"), next_statuses: [] }));
    await waitFor(() => expect(document.activeElement).toBe(heading()));
  });

  it("undo: calls the API, says where the job went back to, and refreshes", async () => {
    const { undoJob, onChanged } = setup(detail(), vi.fn(), vi.fn().mockResolvedValue(moved("tailored")));
    fireEvent.click(undo());
    expect(await screen.findByText("Undone: back to Tailored.")).toBeTruthy();
    expect(undoJob).toHaveBeenCalledWith(7);
    expect(onChanged).toHaveBeenCalledTimes(1);
  });

  it("after a failed undo, focus returns to the Undo button", async () => {
    setup(detail(), vi.fn(), vi.fn().mockRejectedValue(busy("Busy.")));
    fireEvent.click(undo());
    await screen.findByRole("alert");
    await waitFor(() => expect(document.activeElement).toBe(undo()));
    expect(undo()).toHaveProperty("disabled", false);
  });
});

describe("actionError", () => {
  const SERVER = "Cannot move from 'interview' to 'passed'. Allowed: offer, rejected";

  it.each(["invalid_transition", "nothing_to_undo", "not_found", "tracker_error"])(
    "%s: the UI's own words, never the server's text or a stored status",
    (code) => {
      const { text } = actionError(new ApiError(409, code, SERVER));
      expect(text).not.toContain(SERVER);
      for (const status of STATUS_ORDER) {
        expect(text).not.toMatch(new RegExp(`\\b${status}\\b`, "i"));
      }
    },
  );

  it("nothing_to_undo: says so and reloads", () => {
    expect(actionError(new ApiError(409, "nothing_to_undo", SERVER))).toEqual({
      text: "There's nothing to undo. This job has been refreshed to show its latest state.",
      reload: true,
    });
  });

  it("passes other server messages through", () => {
    expect(actionError(busy("The database is busy. Try again."))).toEqual({
      text: "The database is busy. Try again.",
      reload: false,
    });
  });
});
