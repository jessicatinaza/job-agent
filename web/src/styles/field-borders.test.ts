import { describe, expect, it } from "vitest";

import addFormCss from "../components/AddJobForm.css?raw";
import headerCss from "../components/Header.css?raw";
import nextMovesCss from "../components/NextMoves.css?raw";
import { rule, value } from "../test/css";

// WCAG 1.4.11: a field's fill is nearly the panel's, so its border is what shows where it is.
// Every text field uses --border-field, which contrast.test.ts checks is at least 3:1 on every
// surface. jsdom has no layout, so this checks the CSS source.
const FIELDS = [
  { label: "Add job fields", selector: ".field__input", css: addFormCss },
  { label: "search", selector: ".search-input", css: headerCss },
  { label: "move note", selector: ".moves__note", css: nextMovesCss },
];

describe("field borders", () => {
  it.each(FIELDS)("$label ($selector) use the 3:1 field border", ({ selector, css }) => {
    expect(value(rule(css, selector), "border")).toBe("1px solid var(--border-field)");
  });
});
