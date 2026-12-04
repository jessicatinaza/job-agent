import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { makeJob, WORST_CASE } from "../test/fixtures";
import detailsCss from "./JobDetails.css?raw";
import { JobDetails } from "./JobDetails";

const region = () => screen.getByRole("region", { name: "Details" });
const rows = () =>
  [...region().querySelectorAll(".details__row")].map((row) => [
    row.querySelector("dt")!.textContent,
    row.querySelector("dd")!.textContent,
  ]);

describe("JobDetails", () => {
  it("shows every set field as a label and its value, in order, under a Details heading", () => {
    render(<JobDetails job={WORST_CASE} />);
    expect(within(region()).getByRole("heading", { level: 3 }).textContent).toBe("Details");
    expect(rows()).toEqual([
      ["Source", WORST_CASE.source],
      ["Contact", WORST_CASE.contact_name],
      ["Email", WORST_CASE.contact_email],
      ["Notes", WORST_CASE.notes],
      ["Description", WORST_CASE.description],
    ]);
  });

  it("shows the email as plain text, never a link", () => {
    render(<JobDetails job={makeJob({ id: 1, contact_email: "pat@example.com" })} />);
    expect(rows()).toEqual([["Email", "pat@example.com"]]);
    expect(region().querySelector("a, [href]")).toBeNull();
  });

  it("keeps line breaks and blank lines as text", () => {
    const notes = "First call went well\n\nNext: send the deck\n  - pricing\n  - case study";
    render(<JobDetails job={makeJob({ id: 1, notes })} />);
    expect(region().querySelector("dd")!.textContent).toBe(notes);
    expect(region().querySelector("br")).toBeNull();
  });

  it("shows text that looks like HTML as text, never as markup", () => {
    const description = '<b>Bold</b> <img src="x" onerror="alert(1)"> <a href="https://example.com">link</a>';
    render(<JobDetails job={makeJob({ id: 1, description })} />);
    expect(region().querySelector("dd")!.textContent).toBe(description);
    expect(region().querySelector("b, img, a")).toBeNull();
  });

  it("never shows None, null, undefined or NaN when only some fields are set", () => {
    render(<JobDetails job={makeJob({ id: 1, source: "Referral", contact_name: "   ", notes: "" })} />);
    expect(rows()).toEqual([["Source", "Referral"]]);
    expect(region().textContent).not.toMatch(/\b(None|null|undefined|NaN)\b/);
  });

  it("renders nothing at all, not even the heading, when no field is set", () => {
    const { container } = render(
      <JobDetails job={makeJob({ id: 1, source: "", contact_name: " ", contact_email: null, notes: "\n", description: null })} />,
    );
    expect(container.innerHTML).toBe("");
    expect(screen.queryByText("Details")).toBeNull();
  });
});

// jsdom has no layout, so these check the CSS that does the work. The real-browser check
// confirms what it looks like.
function rule(css: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(`(?:^|\\n)${escaped}\\s*\\{([^}]*)\\}`));
  if (!match) throw new Error(`couldn't find the rule for ${selector}`);
  return match[1]!;
}
function value(declarations: string, property: string): string | null {
  const plain = declarations.replace(/\/\*[\s\S]*?\*\//g, "");
  return plain.match(new RegExp(`(?:^|[;\\s])${property}:\\s*([^;]+);`))?.[1]!.trim() ?? null;
}
const CLAMP_RECIPE = {
  display: "-webkit-box",
  "-webkit-box-orient": "vertical",
  "-webkit-line-clamp": "6",
  overflow: "hidden",
};

describe("JobDetails CSS", () => {
  it("keeps line breaks and wraps long unbroken text in every value", () => {
    const values = rule(detailsCss, ".details__value");
    expect(value(values, "white-space")).toBe("pre-wrap");
    expect(value(values, "overflow-wrap")).toBe("anywhere");
  });

  it("clamps collapsed text to 6 lines with the full recipe", () => {
    const collapsed = rule(detailsCss, ".clamped--collapsed");
    for (const [property, expected] of Object.entries(CLAMP_RECIPE)) expect(value(collapsed, property)).toBe(expected);
  });

  it("clamps only the collapsed class: expanded text is never clamped", () => {
    const plain = rule(detailsCss, ".clamped");
    for (const property of Object.keys(CLAMP_RECIPE)) expect(value(plain, property)).toBeNull();
    expect(detailsCss.match(/line-clamp/g)).toHaveLength(1);
  });

  it("gives Show more a target at least 24px tall", () => {
    expect(value(rule(detailsCss, ".clamped__toggle"), "min-height")).toBe("24px");
  });
});
