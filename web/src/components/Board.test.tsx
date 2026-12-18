import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { rule, value } from "../test/css";
import { counts, makeJob, NOW } from "../test/fixtures";
import boardCss from "./Board.css?raw";
import { Board } from "./Board";

const JOBS = [
  makeJob({ id: 1, company: "Northwind Labs", status: "found", work_arrangement: "remote", salary_min: 50_000, salary_max: 65_000 }),
  makeJob({ id: 2, company: "Bluefin Studio", status: "found" }),
  makeJob({ id: 3, company: "Pinecone Health", status: "interview" }),
  makeJob({ id: 4, company: "Harborlight Supply", status: "rejected" }),
];
// Deliberately not the card counts: the headers must show the API's numbers.
const COUNTS = counts({ found: 9, interview: 5, rejected: 1 });

const renderBoard = (selectedId: number | null = null, onSelect = vi.fn()) =>
  render(<Board jobs={JOBS} counts={COUNTS} now={NOW} selectedId={selectedId} onSelect={onSelect} />);

const column = (label: string) => screen.getByRole("region", { name: new RegExp(`^${label}`) });
// The Rejected and Skipped counts beside the Closed heading (a list, outside the heading).
const closedCounts = () => within(column("Closed")).getByRole("list", { name: "Closed counts" });

describe("Board", () => {
  it("shows six columns in order, with counts from the API summary", () => {
    renderBoard();
    const headers = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headers).toEqual(["Found9", "Tailored0", "Approved0", "Applied0", "Interview5", "Offer0", "Closed"]);
  });

  it("puts each card in its status column, and closed jobs in the Closed row", () => {
    renderBoard();
    expect(within(column("Found")).getAllByRole("button").map((b) => b.textContent)).toEqual([
      expect.stringContaining("Northwind Labs"),
      expect.stringContaining("Bluefin Studio"),
    ]);
    expect(within(column("Interview")).getByRole("button").textContent).toContain("Pinecone Health");
    const closed = within(column("Closed")).getByRole("button");
    expect(closed.textContent).toContain("Harborlight Supply");
    expect(closed.textContent).toContain("Rejected");
  });

  it("while filtering, headers show cards on screen of the API's count, and empty texts say so", () => {
    render(<Board jobs={[JOBS[0]!]} counts={COUNTS} now={NOW} selectedId={null} onSelect={vi.fn()} filtering />);
    const headers = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headers).toEqual([
      "Found1 of 9 shown", "Tailored0 of 0 shown", "Approved0 of 0 shown", "Applied0 of 0 shown",
      "Interview0 of 5 shown", "Offer0 of 0 shown", "Closed",
    ]);
    expect(within(column("Interview")).getByText("No matches")).toBeTruthy();
    expect(screen.getByText("No closed roles match")).toBeTruthy();
  });

  it("shows 'Nothing here' in empty columns", () => {
    renderBoard();
    expect(within(column("Tailored")).getByText("Nothing here")).toBeTruthy();
  });

  it("shows the card meta and age, with a spoken version of the age", () => {
    renderBoard();
    const card = within(column("Found")).getAllByRole("button")[0]!;
    expect(card.textContent).toContain("Remote · $50K–$65K");
    expect(card.textContent).toContain("26d");
    expect(card.textContent).toContain("added 26 days ago");
  });

  it("shows no age, not 'NaNd', for an unreadable timestamp", () => {
    const odd = makeJob({ id: 9, company: "Odd Timestamp Ltd", created_at: "2026-11-07 12:00:00" });
    render(<Board jobs={[odd]} counts={counts({ found: 1 })} now={NOW} selectedId={null} onSelect={vi.fn()} />);
    const card = screen.getByRole("button", { name: /Odd Timestamp Ltd/ });
    expect(card.textContent).not.toMatch(/NaN|\dd$|added/);
  });

  it("uses real, focusable buttons for every card (keyboard works natively)", () => {
    renderBoard();
    for (const button of screen.getAllByRole("button")) {
      expect(button).toBeInstanceOf(HTMLButtonElement);
      expect(button.getAttribute("type")).toBe("button");
      button.focus();
      expect(document.activeElement).toBe(button);
    }
  });

  it("marks the selected card and reports clicks by id", () => {
    const onSelect = vi.fn();
    renderBoard(3, onSelect);
    const pressed = screen.getAllByRole("button").filter((b) => b.getAttribute("aria-pressed") === "true");
    expect(pressed.map((b) => b.textContent)).toEqual([expect.stringContaining("Pinecone Health")]);
    fireEvent.click(within(column("Closed")).getByRole("button"));
    expect(onSelect).toHaveBeenCalledWith(4);
  });

  it("shows Rejected and Skipped beside Closed with the API's counts, and keeps the heading 'Closed'", () => {
    // Deliberately not the card counts: one rejected card on screen, but the API says 7.
    render(
      <Board jobs={JOBS} counts={counts({ found: 9, interview: 5, rejected: 7, passed: 2 })}
        now={NOW} selectedId={null} onSelect={vi.fn()} />,
    );
    const items = within(closedCounts()).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(["Rejected7", "Skipped2"]);
    // Each count has its status dot, colored through data-status like the column headers.
    expect(items.map((li) => li.querySelector(".status-dot")?.getAttribute("data-status"))).toEqual(["rejected", "passed"]);
    // The counts sit outside the heading, so the region's name stays short.
    expect(screen.getByRole("region", { name: "Closed" })).toBeTruthy();
  });

  it("shows both closed counts even at 0, with nothing closed", () => {
    render(<Board jobs={[]} counts={counts()} now={NOW} selectedId={null} onSelect={vi.fn()} />);
    expect(within(closedCounts()).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Rejected0", "Skipped0"]);
    expect(screen.getByText("Nothing closed yet")).toBeTruthy();
  });

  it("while filtering, each closed count reads the cards shown out of the API's count", () => {
    // JOBS[0] is found and JOBS[3] is rejected: one rejected card and no skipped ones on screen.
    render(
      <Board jobs={[JOBS[0]!, JOBS[3]!]} counts={counts({ found: 9, rejected: 7, passed: 2 })}
        now={NOW} selectedId={null} onSelect={vi.fn()} filtering />,
    );
    expect(within(closedCounts()).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Rejected1 of 7 shown", "Skipped0 of 2 shown",
    ]);
  });
});

// jsdom has no layout, so this checks the CSS; the scratchpad overflow check confirms it
// in a real browser.
describe("Board CSS", () => {
  it("wraps a long unbroken word in a card title within its two lines", () => {
    expect(value(rule(boardCss, ".job-card__title"), "overflow-wrap")).toBe("anywhere");
  });

  it("lets the Closed heading's counts wrap instead of overflowing on narrow screens", () => {
    expect(value(rule(boardCss, ".closed__header"), "flex-wrap")).toBe("wrap");
    expect(value(rule(boardCss, ".closed__counts"), "flex-wrap")).toBe("wrap");
  });
});
