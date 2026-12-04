import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Header } from "./Header";

describe("Header", () => {
  it("shows the name with a decorative logo", () => {
    const { container } = render(<Header demo={false} onAddJob={vi.fn()} />);
    expect(screen.getByText("Pipeline")).toBeTruthy();
    expect(container.querySelector("svg.logo-mark")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("shows the Demo data pill when the session says demo", () => {
    render(<Header demo={true} onAddJob={vi.fn()} />);
    expect(screen.getByText("Demo data")).toBeTruthy();
  });

  it("hides the pill otherwise", () => {
    render(<Header demo={false} onAddJob={vi.fn()} />);
    expect(screen.queryByText("Demo data")).toBeNull();
  });

  it("has an Add job button that calls back, and can be disabled", () => {
    const onAddJob = vi.fn();
    const { rerender } = render(<Header demo={false} onAddJob={onAddJob} />);
    fireEvent.click(screen.getByRole("button", { name: "Add job" }));
    expect(onAddJob).toHaveBeenCalledTimes(1);
    rerender(<Header demo={false} onAddJob={onAddJob} addDisabled />);
    expect(screen.getByRole("button", { name: "Add job" })).toHaveProperty("disabled", true);
  });
});
