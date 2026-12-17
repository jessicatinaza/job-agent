import { describe, expect, it } from "vitest";

import boardCss from "../components/Board.css?raw";
import heroCss from "../components/Hero.css?raw";
import { value } from "../test/css";

// Forced colors (e.g. Windows High Contrast) replace the accent border and tint that mark a
// selected or pressed item, so the state would vanish. These rules bring it back with system
// colors, which that mode keeps. jsdom has no forced colors, so this checks the CSS source.

/** The declarations of the rule inside `@media (forced-colors: active)` whose selector list
 *  includes `selector`; "" if there is none, so a missing rule fails as an assertion. */
function forcedColorsRule(css: string, selector: string): string {
  const block = /@media \(forced-colors: active\)\s*\{([\s\S]*?)\n\}/.exec(css)?.[1] ?? "";
  const plain = block.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const [, selectors, declarations] of plain.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
    if (selectors!.split(",").map((s) => s.trim()).includes(selector)) return declarations!;
  }
  return "";
}

const CASES = [
  { label: "selected card", css: boardCss, selector: '.job-card[aria-pressed="true"]', property: "border-color", expected: "Highlight" },
  { label: "selected Closed item", css: boardCss, selector: '.closed-item[aria-pressed="true"]', property: "border-color", expected: "Highlight" },
  { label: "pressed stat tile", css: heroCss, selector: '.stat-tile[aria-pressed="true"]', property: "border-color", expected: "Highlight" },
  { label: "pressed tile's check icon", css: heroCss, selector: ".stat-tile__label .icon", property: "color", expected: "CanvasText" },
];

describe("forced colors keep the selected and pressed states", () => {
  it.each(CASES)("$label: $property is $expected", ({ css, selector, property, expected }) => {
    expect(value(forcedColorsRule(css, selector), property)).toBe(expected);
  });
});
