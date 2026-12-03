import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { StatusCounts } from "../api/client";
import { Funnel } from "./Funnel";

const COUNTS: StatusCounts = {
  found: 4, tailored: 2, approved: 0, applied: 3, interview: 3, offer: 1, rejected: 1, passed: 0,
};

describe("Funnel", () => {
  it("draws one segment per nonzero status, in display order, sized by count", () => {
    const { container } = render(<Funnel counts={COUNTS} />);
    const segments = [...container.querySelectorAll<HTMLElement>(".funnel__segment")];
    expect(segments.map((s) => s.dataset.status)).toEqual([
      "found", "tailored", "applied", "interview", "offer", "rejected",
    ]);
    expect(segments.map((s) => s.style.getPropertyValue("--count"))).toEqual(["4", "2", "3", "3", "1", "1"]);
  });

  it("hides the bar from screen readers; the legend carries the numbers", () => {
    const { container } = render(<Funnel counts={COUNTS} />);
    expect(container.querySelector(".funnel__bar")?.getAttribute("aria-hidden")).toBe("true");
    const items = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(items).toEqual([
      "Found4", "Tailored2", "Approved0", "Applied3", "Interview3", "Offer1", "Rejected1", "Skipped0",
    ]);
  });

  it("shows an empty track when nothing is tracked", () => {
    const zero = Object.fromEntries(Object.keys(COUNTS).map((k) => [k, 0])) as StatusCounts;
    const { container } = render(<Funnel counts={zero} />);
    expect(container.querySelectorAll(".funnel__segment")).toHaveLength(0);
    expect(screen.getAllByRole("listitem")).toHaveLength(8);
  });
});
