import { describe, expect, it } from "vitest";

import appCss from "../App.css?raw";
import boardCss from "../components/Board.css?raw";
import tokensCss from "./tokens.css?raw";

/** The first captured number of `pattern` in `css`; fails loudly if the CSS changed shape. */
function num(css: string, pattern: RegExp, what: string): number {
  const match = css.match(pattern);
  if (!match) throw new Error(`couldn't find ${what}`);
  return Number(match[1]);
}

const COLUMN_MIN = num(boardCss, /\.board__columns\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\((\d+)px/, "the base column minimum");
const COLUMN_GAP = num(boardCss, /\.board__columns\s*\{[^}]*column-gap:\s*(\d+)px/, "column-gap");
const PANEL_MAX = num(appCss, /\.workspace\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s*minmax\(\d+px,\s*(\d+)px\)/, "the panel's maximum");
const WORKSPACE_GAP = num(appCss, /\.workspace\s*\{[^}]*\sgap:\s*(\d+)px/, "the workspace gap");
const PAGE_CAP = num(appCss, /\.page__main\s*\{[^}]*max-width:\s*(\d+)px/, "the page's max-width");
const STACK_BELOW = num(appCss, /@media \(max-width:\s*(\d+)px\)\s*\{\s*\.workspace/, "the stacking breakpoint");
const PADDING = num(tokensCss, /--page-padding:\s*(\d+)px/, "--page-padding");
const PHONE_PADDING = num(appCss, /@media \(max-width: 720px\)\s*\{\s*:root\s*\{\s*--page-padding:\s*(\d+)px/, "the phone padding");
const SCROLLBAR = 15; // a classic (always-visible) scrollbar; overlay scrollbars take none

/** Width n columns need: n × minimum + (n − 1) × gap. */
const needs = (n: number) => n * COLUMN_MIN + (n - 1) * COLUMN_GAP;

const rules = [
  ...boardCss.matchAll(
    /@container board \(min-width:\s*(\d+)px\)\s*\{\s*\.board__columns\s*\{\s*grid-template-columns:\s*repeat\((\d+),\s*minmax\((\d+)px/g,
  ),
].map(([, width, count, min]) => ({ width: Number(width), count: Number(count), min: Number(min) }));

describe("board layout arithmetic (jsdom has no layout, so this checks the numbers)", () => {
  it("reads the values it checks", () => {
    expect([COLUMN_MIN, COLUMN_GAP, PANEL_MAX, WORKSPACE_GAP, PAGE_CAP, STACK_BELOW, PADDING]).toEqual([
      150, 12, 360, 24, 1440, 1100, 40,
    ]);
  });

  it("switches to 3 and 6 columns exactly where they fit, with the same column minimum", () => {
    expect(rules).toEqual([
      { width: needs(3), count: 3, min: COLUMN_MIN },
      { width: needs(6), count: 6, min: COLUMN_MIN },
    ]);
  });

  it("fits six columns in one row beside the panel at the page cap", () => {
    expect(PAGE_CAP - 2 * PADDING - WORKSPACE_GAP - PANEL_MAX).toBeGreaterThanOrEqual(needs(6));
  });

  it("fits at least three columns beside the panel down to the stacking breakpoint", () => {
    const narrowestSideBySide = STACK_BELOW + 1 - SCROLLBAR - 2 * PADDING - WORKSPACE_GAP - PANEL_MAX;
    expect(narrowestSideBySide).toBeGreaterThanOrEqual(needs(3));
  });

  it("fits two columns on a 390px phone", () => {
    expect(390 - 2 * PHONE_PADDING).toBeGreaterThanOrEqual(needs(2));
  });
});
