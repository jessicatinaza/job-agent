import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { EMPTY_DRAFT, TEXT, type Draft } from "../addJob";
import { ApiError, type Job } from "../api/client";
import { ESCAPES_ON_PURPOSE, nodeProcess } from "../test/expected-errors";
import { makeJob } from "../test/fixtures";
import { AddJobForm } from "./AddJobForm";

/** The form with App's draft state, so typing works as it does in the app. */
function Harness(props: { addJob: (f: unknown) => Promise<Job>; initial?: Draft; spies: Record<string, () => void> }) {
  const [draft, setDraft] = useState(props.initial ?? EMPTY_DRAFT);
  return (
    <AddJobForm
      client={{ addJob: props.addJob as never }}
      draft={draft}
      onDraftChange={setDraft}
      onAdded={props.spies.onAdded!}
      onCancel={props.spies.onCancel!}
      onShowExisting={props.spies.onShowExisting!}
    />
  );
}

function setup(addJob: (f: unknown) => Promise<Job> = vi.fn(), initial?: Draft) {
  const spies = { onAdded: vi.fn(), onCancel: vi.fn(), onShowExisting: vi.fn() };
  render(<Harness addJob={addJob} initial={initial} spies={spies} />);
  return { addJob, ...spies };
}

const field = (label: RegExp) => screen.getByLabelText<HTMLInputElement>(label);
const type = (label: RegExp, value: string) => fireEvent.change(field(label), { target: { value } });
const save = () => fireEvent.click(screen.getByRole("button", { name: "Save role" }));
const fillRequired = () => {
  type(/^Company/, "Acme Robotics");
  type(/^Job title/, "Account Executive");
};
const ACME = makeJob({ id: 9, company: "Acme Robotics" });

describe("AddJobForm", () => {
  it("focuses Company when it opens, with URL visible and the rest under More details", () => {
    setup();
    expect(document.activeElement).toBe(field(/^Company/));
    expect(field(/^Posting URL/)).toBeTruthy();
    expect(document.querySelector("details")?.open).toBe(false);
    expect(field(/^Company/).getAttribute("aria-required")).toBe("true");
  });

  it("shows plain messages for missing required fields, linked to the fields, and focuses the first", async () => {
    const { addJob } = setup();
    save();
    const company = field(/^Company/);
    expect(company.getAttribute("aria-invalid")).toBe("true");
    expect(document.getElementById(company.getAttribute("aria-describedby")!)?.textContent).toBe("Enter the company name.");
    expect(screen.getByText("Enter the job title.")).toBeTruthy();
    await waitFor(() => expect(document.activeElement).toBe(company));
    expect(addJob).not.toHaveBeenCalled();
  });

  it("opens More details and focuses the field when the first problem is inside it", async () => {
    setup();
    fillRequired();
    fireEvent.click(screen.getByText("More details"));
    type(/^Salary min/, "55k");
    fireEvent.click(screen.getByText("More details")); // close it again
    expect(document.querySelector("details")?.open).toBe(false);
    save();
    expect(document.querySelector("details")?.open).toBe(true);
    await waitFor(() => expect(document.activeElement).toBe(field(/^Salary min/)));
    expect(screen.getByText("Enter the salary as a whole number, like 55000.")).toBeTruthy();
  });

  it.each(["http:example.com", "https://exa\tmple.com"])(
    "shows the URL message for %j and doesn't send it (the server's rule)",
    (url) => {
      const addJob = vi.fn();
      setup(addJob);
      fillRequired();
      type(/^Posting URL/, url);
      save();
      expect(addJob).not.toHaveBeenCalled();
      const input = field(/^Posting URL/);
      expect(input.getAttribute("aria-invalid")).toBe("true");
      expect(document.getElementById(input.getAttribute("aria-describedby")!)?.textContent).toBe(TEXT.urlInvalid);
    },
  );

  it("clears a field's message when it's edited", () => {
    setup();
    save();
    type(/^Company/, "A");
    expect(screen.queryByText("Enter the company name.")).toBeNull();
  });

  it("sends the trimmed fields once, and locks Save while saving", () => {
    let finish!: (job: Job) => void;
    const addJob = vi.fn(() => new Promise<Job>((resolve) => (finish = resolve)));
    const { onAdded } = setup(addJob);
    type(/^Company/, "  Acme Robotics  ");
    type(/^Job title/, "Account Executive");
    const saveButton = screen.getByRole("button", { name: "Save role" });
    fireEvent.click(saveButton);
    fireEvent.click(saveButton); // the same button, now "Saving…" and disabled
    expect(addJob).toHaveBeenCalledTimes(1);
    expect(addJob).toHaveBeenCalledWith({ company: "Acme Robotics", title: "Account Executive" });
    expect(screen.getByRole("button", { name: "Saving…" })).toHaveProperty("disabled", true);
    expect(document.querySelector("form")?.getAttribute("aria-busy")).toBe("true");
    finish(ACME);
    return waitFor(() => expect(onAdded).toHaveBeenCalledWith(ACME));
  });

  it("refuses a second submit while the first is saving, even before a re-render", () => {
    const addJob = vi.fn(() => new Promise<Job>(() => {})); // never settles
    setup(addJob);
    fillRequired();
    const form = document.querySelector("form")!;
    // One act: React batches, so there's no re-render between the two and the `saving`
    // state is still false for both. Only the ref guard can refuse the second.
    act(() => {
      fireEvent.submit(form);
      fireEvent.submit(form);
    });
    expect(addJob).toHaveBeenCalledTimes(1);
  });

  it("an error after a successful save is not shown as 'Couldn't add'", async () => {
    // The error must escape (it's a bug elsewhere, not a failed save); the listener proves it did.
    const escaped = vi.fn();
    nodeProcess.on("unhandledRejection", escaped);
    try {
      const { onAdded } = setup(vi.fn().mockResolvedValue(ACME));
      onAdded.mockImplementation(() => {
        throw new Error(ESCAPES_ON_PURPOSE);
      });
      fillRequired();
      save();
      await waitFor(() => expect(escaped).toHaveBeenCalled());
      expect(onAdded).toHaveBeenCalledWith(ACME);
      expect(escaped.mock.calls[0]![0]).toHaveProperty("message", ESCAPES_ON_PURPOSE);
      expect(screen.queryByRole("alert")).toBeNull();
      expect(screen.queryByText(TEXT.failed)).toBeNull();
    } finally {
      nodeProcess.off("unhandledRejection", escaped);
    }
  });

  it("shows its own words for a server validation error and focuses Save", async () => {
    setup(vi.fn().mockRejectedValue(new ApiError(422, "invalid_data", "salary_min cannot be greater than salary_max")));
    fillRequired();
    save();
    expect((await screen.findByRole("alert")).textContent).toBe(TEXT.invalid);
    expect(screen.queryByText(/salary_min/)).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Save role" })));
  });

  it("duplicate URL: explains, marks the URL field, and offers the saved role", async () => {
    const { onShowExisting } = setup(
      vi.fn().mockRejectedValue(
        new ApiError(409, "duplicate_url", "This URL is already saved as job #4: https://example.com/jobs/4", 4),
      ),
    );
    fillRequired();
    type(/^Posting URL/, "https://example.com/jobs/4");
    save();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("You've already saved this posting.");
    expect(alert.textContent).not.toContain("job #4");
    const url = field(/^Posting URL/);
    expect(url.getAttribute("aria-invalid")).toBe("true");
    expect(url.getAttribute("aria-describedby")).toBe(alert.id);
    await waitFor(() => expect(document.activeElement).toBe(url));
    fireEvent.click(screen.getByRole("button", { name: "Show the saved role" }));
    expect(onShowExisting).toHaveBeenCalledWith(4);
  });

  it("duplicate URL without an id: explains, with no button", async () => {
    setup(vi.fn().mockRejectedValue(new ApiError(409, "duplicate_url", "This URL is already saved: x", null)));
    fillRequired();
    type(/^Posting URL/, "https://example.com/jobs/4");
    save();
    expect((await screen.findByRole("alert")).textContent).toBe("You've already saved this posting.");
    expect(screen.queryByRole("button", { name: "Show the saved role" })).toBeNull();
  });

  it("Escape and Cancel both cancel", () => {
    const { onCancel } = setup();
    fireEvent.keyDown(field(/^Company/), { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(2);
  });

  it("reopens with a draft that has details showing them", () => {
    setup(vi.fn(), { ...EMPTY_DRAFT, company: "Half typed", location: "Lisbon" });
    expect(field(/^Company/).value).toBe("Half typed");
    expect(document.querySelector("details")?.open).toBe(true);
  });
});
