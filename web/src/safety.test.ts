import { describe, expect, it } from "vitest";

// Every source file except tests and the generated schema, read as text.
const sources = import.meta.glob<string>(["./**/*.{ts,tsx}", "!./**/*.test.{ts,tsx}", "!./api/schema.d.ts"], {
  query: "?raw",
  import: "default",
  eager: true,
});
const paths = Object.keys(sources);

// The one file allowed to render a link; its exact shape is pinned below.
const LINK_FILE = "./components/PostingLink.tsx";

// Ways text could become HTML: forbidden everywhere.
const HTML = /dangerouslySetInnerHTML|\binnerHTML\b|\bouterHTML\b|insertAdjacentHTML/;
// An email link: forbidden everywhere, LINK_FILE included. Emails are shown as plain text.
// Case-insensitive, because browsers accept "MAILTO:" too.
const MAILTO = /mailto:/i;
// Ways to make a link: forbidden outside LINK_FILE.
const LINK = /\bhref\b|<a[\s>]/;
// Ways to navigate from script: forbidden everywhere, LINK_FILE included (its link is a real <a>).
// `location` counts on its own or on window, document, globalThis or self, never as a field
// (job.location) or a declaration (const location = ...).
const LOCATION = String.raw`(?:(?<![.\w$])|\b(?:window|document|globalThis|self)\s*\.\s*)location`;
const NAVIGATION: readonly RegExp[] = [
  /\bwindow\s*\.\s*open\s*\(/,
  new RegExp(String.raw`${LOCATION}\s*\.\s*(?:assign|replace)\s*\(`),
  new RegExp(String.raw`(?<!\b(?:const|let|var)\s+)${LOCATION}(?:\s*\.\s*href)?\s*=(?!=)`),
];
const navigates = (text: string) => NAVIGATION.some((pattern) => pattern.test(text));

describe("nothing typed can become HTML, a link, or a navigation", () => {
  it("found the source files, including the link file (never passes on empty input)", () => {
    expect(paths.length).toBeGreaterThanOrEqual(15);
    expect(paths).toContain("./components/AddJobForm.tsx");
    expect(paths).toContain("./components/JobDetails.tsx");
    expect(paths).toContain("./components/ClampedText.tsx");
    expect(paths).toContain(LINK_FILE);
  });

  it.each(paths)("%s renders no HTML, makes no email link, and doesn't navigate from script", (path) => {
    expect(sources[path]).not.toMatch(HTML);
    expect(sources[path]).not.toMatch(MAILTO);
    expect(navigates(sources[path]!)).toBe(false);
  });

  it.each(paths.filter((path) => path !== LINK_FILE))("%s makes no link", (path) => {
    expect(sources[path]).not.toMatch(LINK);
  });

  it("PostingLink.tsx makes exactly one link, from postingLink(), opening in a new tab safely", () => {
    const source = sources[LINK_FILE]!;
    expect(source.match(/<a[\s>]/g)).toHaveLength(1);
    expect(source.match(/\bhref\s*=\s*\S+/g)).toEqual(["href={link.address}"]);
    expect(source).toContain("const link = postingLink(url);");
    expect(source.match(/\btarget=/g)).toHaveLength(1);
    expect(source).toContain('target="_blank" rel="noopener noreferrer"');
  });
});

describe("the navigation patterns (positive control)", () => {
  it.each([
    "window.open(url)",
    'window .open( url, "_blank")',
    "location.assign(url)",
    "window.location.replace(url)",
    "location.href = url",
    "window.location = url",
    "document.location = url",
    "location = url",
  ])("catches %s", (text) => expect(navigates(text)).toBe(true));

  it.each([
    "const location =\n    job.location && x", // format.ts's detailMeta
    'job.location === "Remote"',
    "job.location !== arrangement",
    "{ location: null }",
    "location: string | null",
    'job.location = "Remote"',
    'job.location.replace(/,/g, "")',
  ])("allows %j", (text) => expect(navigates(text)).toBe(false));
});

describe("the email link pattern (positive control)", () => {
  it.each([
    "mailto:pat@example.com",
    "`MAILTO:${email}`",
    'href={"mailto:" + job.contact_email}',
    "new URL(`Mailto:${value}`)",
  ])("catches %j", (text) => expect(text).toMatch(MAILTO));

  it.each([
    "contact_email",
    '["contact_email", "Email", false]',
    "pat@example.com",
    "// Emails are shown as plain text",
  ])("allows %j", (text) => expect(text).not.toMatch(MAILTO));
});
