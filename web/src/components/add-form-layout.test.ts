import { describe, expect, it } from "vitest";

import formCss from "./AddJobForm.css?raw";

/** The declarations of the rule whose selector is exactly `selector`; fails loudly if it's missing. */
function rule(css: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(`(?:^|\\n)${escaped}\\s*\\{([^}]*)\\}`));
  if (!match) throw new Error(`couldn't find the rule for ${selector}`);
  return match[1]!;
}

/** The value of `property` in a rule's declarations, ignoring comments; null if it isn't set. */
function value(declarations: string, property: string): string | null {
  const plain = declarations.replace(/\/\*[\s\S]*?\*\//g, "");
  return plain.match(new RegExp(`(?:^|[;\\s])${property}:\\s*([^;]+);`))?.[1]!.trim() ?? null;
}

describe("Add job form layout (jsdom has no layout, so this checks the CSS that prevents overflow)", () => {
  it("lets the salary pair's two columns shrink below the inputs' intrinsic width", () => {
    expect(value(rule(formCss, ".add-form__pair"), "grid-template-columns")).toBe("repeat(2, minmax(0, 1fr))");
  });

  it("lets each field shrink inside a grid or flex row", () => {
    expect(value(rule(formCss, ".field"), "min-width")).toBe("0");
  });

  it("makes every input fill its field, border and padding included, and able to shrink", () => {
    const input = rule(formCss, ".field__input");
    expect(value(input, "width")).toBe("100%");
    expect(value(input, "min-width")).toBe("0");
    expect(value(input, "box-sizing")).toBe("border-box");
  });
});
