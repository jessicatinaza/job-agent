import { describe, expect, it } from "vitest";

// Every source file except tests and the generated schema, read as text.
const sources = import.meta.glob<string>(["./**/*.{ts,tsx}", "!./**/*.test.{ts,tsx}", "!./api/schema.d.ts"], {
  query: "?raw",
  import: "default",
  eager: true,
});

// Ways text could become HTML or a link. Links arrive in stage 7, with an http(s) check.
const FORBIDDEN = /dangerouslySetInnerHTML|\binnerHTML\b|\bouterHTML\b|insertAdjacentHTML|\bhref\b|<a[\s>]/;

describe("nothing typed can become HTML or a link", () => {
  it("found the source files (never passes on empty input)", () => {
    expect(Object.keys(sources).length).toBeGreaterThanOrEqual(15);
    expect(Object.keys(sources)).toContain("./components/AddJobForm.tsx");
  });

  it.each(Object.keys(sources))("%s renders text only", (path) => {
    expect(sources[path]).not.toMatch(FORBIDDEN);
  });
});
