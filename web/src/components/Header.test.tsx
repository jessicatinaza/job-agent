import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Header } from "./Header";

describe("Header", () => {
  it("shows the name with a decorative logo", () => {
    const { container } = render(<Header demo={false} onAddJob={vi.fn()} search="" onSearchChange={vi.fn()} />);
    expect(screen.getByText("Pipeline")).toBeTruthy();
    expect(container.querySelector("svg.logo-mark")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("shows the Demo data pill when the session says demo", () => {
    render(<Header demo={true} onAddJob={vi.fn()} search="" onSearchChange={vi.fn()} />);
    expect(screen.getByText("Demo data")).toBeTruthy();
  });

  it("hides the pill otherwise", () => {
    render(<Header demo={false} onAddJob={vi.fn()} search="" onSearchChange={vi.fn()} />);
    expect(screen.queryByText("Demo data")).toBeNull();
  });

  it("has an Add job button that calls back, and can be disabled", () => {
    const onAddJob = vi.fn();
    const { rerender } = render(<Header demo={false} onAddJob={onAddJob} search="" onSearchChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Add job" }));
    expect(onAddJob).toHaveBeenCalledTimes(1);
    rerender(<Header demo={false} onAddJob={onAddJob} addDisabled search="" onSearchChange={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Add job" })).toHaveProperty("disabled", true);
  });

  it("has a labelled search field that reports typing, and Escape clears it", () => {
    const onSearchChange = vi.fn();
    const { rerender } = render(<Header demo={false} onAddJob={vi.fn()} search="" onSearchChange={onSearchChange} />);
    const field = screen.getByRole("searchbox", { name: "Search roles" });
    fireEvent.change(field, { target: { value: "acme" } });
    expect(onSearchChange).toHaveBeenLastCalledWith("acme");
    rerender(<Header demo={false} onAddJob={vi.fn()} search="acme" onSearchChange={onSearchChange} />);
    fireEvent.keyDown(field, { key: "Escape" });
    expect(onSearchChange).toHaveBeenLastCalledWith("");
  });

  it("shows the database file name, muted, with 'Database:' for screen readers", () => {
    render(<Header demo={false} dbName="demo.db" onAddJob={vi.fn()} search="" onSearchChange={vi.fn()} />);
    const db = document.querySelector(".header__db")!;
    expect(db.textContent).toBe("Database: demo.db");
    expect(db.querySelector(".visually-hidden")!.textContent).toBe("Database: ");
  });

  it("shows no database name until the session has loaded", () => {
    render(<Header demo={false} dbName={null} onAddJob={vi.fn()} search="" onSearchChange={vi.fn()} />);
    expect(document.querySelector(".header__db")).toBeNull();
  });

  it("shows only the file name, never a folder path", () => {
    for (const path of ["/home/pat/job-agent/data/jobs.db", "C:\\Users\\pat\\jobs.db"]) {
      const { unmount } = render(<Header demo={false} dbName={path} onAddJob={vi.fn()} search="" onSearchChange={vi.fn()} />);
      expect(document.querySelector(".header__db")!.textContent).toBe("Database: jobs.db");
      unmount();
    }
  });

  it("shows nothing, not 'Database: ', when a path has no file name", () => {
    render(<Header demo={false} dbName="/data/" onAddJob={vi.fn()} search="" onSearchChange={vi.fn()} />);
    expect(document.querySelector(".header__db")).toBeNull();
  });
});
