import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Header } from "./Header";

describe("Header", () => {
  it("shows the name with a decorative logo", () => {
    const { container } = render(<Header demo={false} />);
    expect(screen.getByText("Pipeline")).toBeTruthy();
    expect(container.querySelector("svg.logo-mark")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("shows the Demo data pill when the session says demo", () => {
    render(<Header demo={true} />);
    expect(screen.getByText("Demo data")).toBeTruthy();
  });

  it("hides the pill otherwise", () => {
    render(<Header demo={false} />);
    expect(screen.queryByText("Demo data")).toBeNull();
  });
});
