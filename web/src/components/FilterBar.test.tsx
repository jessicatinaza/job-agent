import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FilterBar } from "./FilterBar";

const live = () => document.querySelector<HTMLElement>(".filter-bar__live")!;
const visible = () => document.querySelector(".filter-bar__text")?.textContent ?? null; // the bar only, never the live region

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("FilterBar", () => {
  it("has the live region from the first render, and announces nothing on mount", () => {
    render(<FilterBar tile={null} search="" shown={6} onClear={vi.fn()} />);
    expect(live().getAttribute("role")).toBe("status");
    act(() => vi.advanceTimersByTime(2000));
    expect(live().textContent).toBe("");
    expect(screen.queryByRole("button", { name: "Clear filters" })).toBeNull();
  });

  it("mounting with a filter active announces nothing until the sentence changes", () => {
    const { rerender } = render(<FilterBar tile="applied" search="" shown={3} onClear={vi.fn()} />);
    expect(visible()).toBe("Showing 3 roles that reached Applied."); // shown, not announced
    act(() => vi.advanceTimersByTime(2000));
    expect(live().textContent).toBe("");
    rerender(<FilterBar tile="applied" search="" shown={2} onClear={vi.fn()} />);
    act(() => vi.advanceTimersByTime(500));
    expect(live().textContent).toBe("Showing 2 roles that reached Applied.");
  });

  it("shows the sentence at once, but announces a change only after a 500ms pause", () => {
    // Mounts with a filter active: per the test above, that alone announces nothing.
    const { rerender } = render(<FilterBar tile={null} search="a" shown={4} onClear={vi.fn()} />);
    expect(visible()).toBe('Showing 4 roles, matching "a".');
    rerender(<FilterBar tile={null} search="ac" shown={2} onClear={vi.fn()} />);
    expect(visible()).toBe('Showing 2 roles, matching "ac".'); // the visible bar: at once
    act(() => vi.advanceTimersByTime(499));
    expect(live().textContent).toBe("");
    act(() => vi.advanceTimersByTime(1));
    expect(live().textContent).toBe('Showing 2 roles, matching "ac".');
  });

  it("each keystroke restarts the pause, so only where typing stops is announced", () => {
    const { rerender } = render(<FilterBar tile={null} search="" shown={6} onClear={vi.fn()} />);
    for (const [search, shown] of [["a", 4], ["ac", 2], ["acm", 1]] as const) {
      rerender(<FilterBar tile={null} search={search} shown={shown} onClear={vi.fn()} />);
      act(() => vi.advanceTimersByTime(300));
      expect(live().textContent).toBe("");
    }
    act(() => vi.advanceTimersByTime(200));
    expect(live().textContent).toBe('Showing 1 role, matching "acm".');
  });

  it("announces 'Filters cleared.' when the settled sentence goes from something to nothing", () => {
    const { rerender } = render(<FilterBar tile={null} search="" shown={6} onClear={vi.fn()} />);
    rerender(<FilterBar tile="applied" search="" shown={3} onClear={vi.fn()} />);
    act(() => vi.advanceTimersByTime(500));
    expect(live().textContent).toBe("Showing 3 roles that reached Applied.");
    rerender(<FilterBar tile={null} search="" shown={6} onClear={vi.fn()} />);
    act(() => vi.advanceTimersByTime(500));
    expect(live().textContent).toBe("Filters cleared.");
  });

  it("a filter that comes and goes within the pause announces nothing", () => {
    const { rerender } = render(<FilterBar tile={null} search="" shown={6} onClear={vi.fn()} />);
    rerender(<FilterBar tile={null} search="x" shown={0} onClear={vi.fn()} />);
    act(() => vi.advanceTimersByTime(200));
    rerender(<FilterBar tile={null} search="" shown={6} onClear={vi.fn()} />);
    act(() => vi.advanceTimersByTime(1000));
    expect(live().textContent).toBe(""); // never settled on a filter, so no "Filters cleared." either
  });

  it("says when nothing matches, and Clear calls back", () => {
    const onClear = vi.fn();
    render(<FilterBar tile="interview" search="zzz" shown={0} onClear={onClear} />);
    expect(visible()).toBe("No roles match these filters.");
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});
