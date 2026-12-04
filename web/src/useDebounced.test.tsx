import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDebounced } from "./useDebounced";

function Show({ value }: { value: string }) {
  return <p>{useDebounced(value, 500)}</p>;
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("useDebounced", () => {
  it("starts with the first value, then changes only after 500ms without changes", () => {
    const { rerender } = render(<Show value="a" />);
    expect(screen.getByRole("paragraph").textContent).toBe("a");
    rerender(<Show value="b" />);
    act(() => vi.advanceTimersByTime(499));
    expect(screen.getByRole("paragraph").textContent).toBe("a");
    rerender(<Show value="c" />); // a newer value restarts the wait
    act(() => vi.advanceTimersByTime(499));
    expect(screen.getByRole("paragraph").textContent).toBe("a");
    act(() => vi.advanceTimersByTime(1));
    expect(screen.getByRole("paragraph").textContent).toBe("c");
  });
});
