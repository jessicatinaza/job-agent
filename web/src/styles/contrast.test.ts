import { describe, expect, it } from "vitest";

import tokensCss from "./tokens.css?raw";

const tokens = Object.fromEntries(
  [...tokensCss.matchAll(/--([a-z-]+):\s*(#[0-9a-f]{6});/g)].map(([, name, hex]) => [name!, hex!]),
);

function luminance(hex: string): number {
  const channel = (i: number) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

const SURFACES = ["bg", "surface", "surface-inset", "selected-bg"];
const TEXT = ["text", "text-secondary", "text-muted"];
const STATUSES = ["found", "tailored", "approved", "applied", "interview", "offer", "rejected", "passed"];

describe("contrast (DESIGN.md: text 4.5:1; WCAG 1.4.11: graphics 3:1)", () => {
  it("parses the tokens it checks", () => {
    for (const name of [...SURFACES, ...TEXT, "accent", "on-accent", "demo-text", "demo-bg", "focus-ring", "danger"]) {
      expect(tokens[name], name).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it.each(TEXT.flatMap((fg) => SURFACES.map((bg) => [fg, bg])))("%s on %s is at least 4.5:1", (fg, bg) => {
    expect(contrast(tokens[fg]!, tokens[bg]!)).toBeGreaterThanOrEqual(4.5);
  });

  it.each([["demo-text", "demo-bg"], ["on-accent", "accent"]])("%s on %s is at least 4.5:1", (fg, bg) => {
    expect(contrast(tokens[fg]!, tokens[bg]!)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(["bg", "surface", "selected-bg"])("focus-ring on %s is at least 3:1", (bg) => {
    expect(contrast(tokens["focus-ring"]!, tokens[bg]!)).toBeGreaterThanOrEqual(3);
  });

  it.each(["surface", "surface-inset"])("danger on %s is at least 4.5:1", (bg) => {
    expect(contrast(tokens.danger!, tokens[bg]!)).toBeGreaterThanOrEqual(4.5);
  });

  // WCAG 1.4.11: a field's fill is nearly the panel's, so its border is what shows where it is.
  it.each(["bg", "surface", "surface-inset"])("border-field on %s is at least 3:1", (bg) => {
    expect(tokens["border-field"], "border-field").toBeDefined();
    expect(contrast(tokens["border-field"]!, tokens[bg]!)).toBeGreaterThanOrEqual(3);
  });

  it("focus-ring is not the accent (lime means selected)", () => {
    expect(tokens["focus-ring"]).not.toBe(tokens.accent);
  });

  it.each(STATUSES.flatMap((s) => ["bg", "surface"].map((bg) => [s, bg])))(
    "status %s on %s is at least 3:1",
    (status, bg) => {
      expect(contrast(tokens[`status-${status}`]!, tokens[bg]!)).toBeGreaterThanOrEqual(3);
    },
  );
});
