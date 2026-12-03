import { describe, expect, it } from "vitest";

import funnelTsx from "../components/Funnel.tsx?raw";

// Every stylesheet under src/, found automatically, so new ones are checked too.
const stylesheets = import.meta.glob<string>("../**/*.css", { query: "?raw", import: "default", eager: true });

const definedIn = (text: string) => new Set([...text.matchAll(/(--[a-z0-9-]+)\s*:/gi)].map((m) => m[1]!));
const usedIn = (css: string) => [...new Set([...css.matchAll(/var\(\s*(--[a-z0-9-]+)/gi)].map((m) => m[1]!))];

const fileNamed = (name: string) => {
  const key = Object.keys(stylesheets).find((path) => path.endsWith(`/${name}`));
  if (!key) throw new Error(`${name} not found by the glob`);
  return stylesheets[key]!;
};

const tokens = definedIn(fileNamed("tokens.css"));

// Not design tokens: each is set in exactly one known place.
const ELSEWHERE: Record<string, { where: string; defined: boolean }> = {
  "--status-color": { where: "styles/status.css", defined: /--status-color\s*:/.test(fileNamed("status.css")) },
  "--count": { where: "components/Funnel.tsx", defined: /"--count"\s*:/.test(funnelTsx) },
};

/** The var() names in `css` that are neither tokens nor a known variable defined elsewhere. */
function undefinedVars(css: string): string[] {
  return usedIn(css).filter((name) => !tokens.has(name) && !ELSEWHERE[name]?.defined);
}

describe("CSS variables", () => {
  it("found the stylesheets and tokens to check (never passes on empty input)", () => {
    expect(Object.keys(stylesheets).length).toBeGreaterThanOrEqual(9);
    expect(tokens.size).toBeGreaterThanOrEqual(25);
    expect(tokens.has("--text-muted")).toBe(true);
  });

  it.each(Object.entries(ELSEWHERE).map(([name, { where, defined }]) => [name, where, defined] as const))(
    "%s is defined in %s",
    (_name, _where, defined) => {
      expect(defined).toBe(true);
    },
  );

  it("positive control: flags a variable that doesn't exist", () => {
    expect(undefinedVars(".x { color: var(--text-mutd); background: var(--surface); }")).toEqual(["--text-mutd"]);
  });

  it.each(Object.keys(stylesheets))("%s uses only defined variables", (path) => {
    expect(undefinedVars(stylesheets[path]!)).toEqual([]);
  });
});
