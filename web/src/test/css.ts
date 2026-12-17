// Read CSS source as text, for tests of the CSS that does layout work: jsdom has no
// layout, so these check the rules themselves and the real-browser checks confirm the
// result. styles/focus.test.ts keeps its own stricter rule() (one exact selector list).

/** The declarations of the rule whose selector is exactly `selector`; fails loudly if it's missing. */
export function rule(css: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(`(?:^|\\n)${escaped}\\s*\\{([^}]*)\\}`));
  if (!match) throw new Error(`couldn't find the rule for ${selector}`);
  return match[1]!;
}

/** The value of `property` in a rule's declarations, ignoring comments; null if it isn't set. */
export function value(declarations: string, property: string): string | null {
  const plain = declarations.replace(/\/\*[\s\S]*?\*\//g, "");
  return plain.match(new RegExp(`(?:^|[;\\s])${property}:\\s*([^;]+);`))?.[1]!.trim() ?? null;
}
