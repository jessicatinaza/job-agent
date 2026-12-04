import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { StatusCounts, Summary } from "../api/client";
import { headline, Hero, summarySentence } from "./Hero";

const counts = (o: Partial<StatusCounts> = {}): StatusCounts => ({
  found: 0, tailored: 0, approved: 0, applied: 0, interview: 0, offer: 0, rejected: 0, passed: 0, ...o,
});

// Deliberately inconsistent numbers: proves each figure is the API's, not recomputed.
const SUMMARY: Summary = {
  total: 16,
  active: 14,
  current: counts({ applied: 3, interview: 3, offer: 1 }),
  ever: counts({ applied: 8, interview: 4, offer: 2 }),
  interview_rate: 37,
};

const tile = (label: string) => screen.getByRole("button", { name: new RegExp(`^${label}:`) });
const renderHero = (summary = SUMMARY) => render(<Hero summary={summary} pressedTile={null} onToggleTile={vi.fn()} />);

describe("Hero", () => {
  it("shows the headline from summary.active", () => {
    renderHero();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("14 roles in motion");
  });

  it("uses ever-reached counts for Applied and Interviews, and the current count for Offers", () => {
    renderHero();
    expect(within(tile("Applied")).getByText("8")).toBeTruthy();
    expect(within(tile("Interviews")).getByText("4")).toBeTruthy();
    expect(within(tile("Offers")).getByText("1")).toBeTruthy();
    expect(within(tile("Applied")).getByText("ever reached")).toBeTruthy();
    expect(within(tile("Offers")).getByText("right now")).toBeTruthy();
  });

  it("shows the API's interview rate as-is", () => {
    renderHero();
    expect(screen.getByText("Tracking 16 roles. 8 applications so far, and 37% reached an interview.")).toBeTruthy();
  });

  it("words the edge cases", () => {
    expect(headline(1)).toBe("1 role in motion");
    expect(headline(0)).toBe("0 roles in motion");
    const none = { ...SUMMARY, total: 3, interview_rate: null, ever: counts() };
    expect(summarySentence(none)).toBe("Tracking 3 roles. No applications sent yet.");
    expect(summarySentence({ ...none, total: 0 })).toBe("Nothing tracked yet.");
    const one = { ...SUMMARY, total: 1, ever: counts({ applied: 1 }), interview_rate: 0 };
    expect(summarySentence(one)).toBe("Tracking 1 role. 1 application so far, and 0% reached an interview.");
  });

  it("tiles are toggle buttons named with the visible label first", () => {
    const onToggleTile = vi.fn();
    render(<Hero summary={SUMMARY} pressedTile="applied" onToggleTile={onToggleTile} />);
    const applied = screen.getByRole("button", { name: "Applied: 8 roles. Show the roles that reached Applied." });
    expect(applied.getAttribute("aria-pressed")).toBe("true");
    expect(applied.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true"); // check icon on the active tile only
    expect(tile("Offers").querySelector("svg")).toBeNull();
    fireEvent.click(tile("Interviews"));
    expect(onToggleTile).toHaveBeenCalledWith("interview");
    expect(screen.getByRole("group", { name: "Filter the board" })).toBeTruthy();
  });

  it("a tile at 0 is aria-disabled, focusable, and does nothing; an active tile at 0 is not disabled", () => {
    const onToggleTile = vi.fn();
    const zero = { ...SUMMARY, current: counts({ offer: 0 }) };
    const { rerender } = render(<Hero summary={zero} pressedTile={null} onToggleTile={onToggleTile} />);
    expect(tile("Offers").getAttribute("aria-disabled")).toBe("true");
    expect(tile("Offers")).toHaveProperty("disabled", false);
    fireEvent.click(tile("Offers"));
    expect(onToggleTile).not.toHaveBeenCalled();
    rerender(<Hero summary={zero} pressedTile="offer" onToggleTile={onToggleTile} />);
    expect(tile("Offers").getAttribute("aria-disabled")).toBeNull();
    fireEvent.click(tile("Offers"));
    expect(onToggleTile).toHaveBeenCalledWith("offer");
  });
});
