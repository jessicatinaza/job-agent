import { describe, expect, it } from "vitest";

import boardCss from "../components/Board.css?raw";
import globalCss from "./global.css?raw";

// Every stylesheet under src/, so a new one can't bring back a lime focus ring.
const stylesheets = import.meta.glob<string>("../**/*.css", { query: "?raw", import: "default", eager: true });

/** The declarations of the one rule whose selector list is exactly `selector`. */
function rule(css: string, selector: string): string {
  const normalize = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\s+/g, " ").trim();
  const matches = [...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^}]*)\}/g)].filter(
    ([, sel]) => normalize(sel!) === selector,
  );
  if (matches.length !== 1) throw new Error(`expected one rule for ${selector}, found ${matches.length}`);
  return matches[0]![2]!;
}

describe("selected vs keyboard focus (DESIGN.md: lime means selected)", () => {
  it("keyboard focus uses the focus-ring token, offset from the element", () => {
    const focus = rule(globalCss, ":focus-visible");
    expect(focus).toMatch(/outline:\s*2px solid var\(--focus-ring\)/);
    expect(focus).toMatch(/outline-offset:\s*2px/);
  });

  it.each(Object.keys(stylesheets))("%s never draws an outline in the accent", (path) => {
    expect(stylesheets[path]).not.toMatch(/outline(-color)?:[^;]*var\(--accent\)/);
  });

  it("a selected card or Closed item gets the tint and the accent border", () => {
    const selected = rule(boardCss, '.job-card[aria-pressed="true"], .closed-item[aria-pressed="true"]');
    expect(selected).toMatch(/border-color:\s*var\(--accent\)/);
    expect(selected).toMatch(/background:\s*var\(--selected-bg\)/);
  });

  it("the scrolling board leaves room for the 4px ring (overflow would clip it)", () => {
    const columns = rule(boardCss, ".board__columns");
    expect(columns).toMatch(/overflow-x:\s*auto/);
    expect(columns).toMatch(/(^|;)\s*padding:\s*4px;/);
  });
});
