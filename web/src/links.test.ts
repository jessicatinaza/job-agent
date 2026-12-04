import { describe, expect, it } from "vitest";

import { isWebAddress, postingLink } from "./links";

// The server's examples (tests/test_repository.py), plus the forms only the browser repairs.
const ACCEPTED: [string, string, string][] = [ // text, address, host
  ["https://example.com/job", "https://example.com/job", "example.com"],
  ["http://example.com", "http://example.com/", "example.com"],
  ["HTTPS://Example.com/x", "https://example.com/x", "example.com"],
  ["https://example.com:8443/x", "https://example.com:8443/x", "example.com:8443"],
  ["https://例え.jp/x", "https://xn--r8jz45g.jp/x", "xn--r8jz45g.jp"], // shown as the ASCII the browser uses
];
const REFUSED = [
  "javascript:alert(1)", "data:text/html,hi", "ftp://example.com", "example.com", "https://",
  "javascript://example.com/%0Aalert(1)", // has a host, so only the scheme check refuses it
  "mailto:a@example.com", "https://exa mple.com", "https://example.com:99999", "https://example.com:abc",
  "http:example.com", "https:///x", // the browser would repair these; the server refuses them
  "https://\\x", "https://exa\\mple.com", // a backslash in the host: the browser reads it as a slash
  "https://exa\tmple.com", "https://example.com/a\nb", "https://example.com/a\rb",
  "https://example.com/\x00", "https://example.com/a\x1fb", "https://example.com/\x7f",
];

describe("the posting-URL rule", () => {
  it.each(ACCEPTED)("accepts %j: opens %s, shows %s", (text, address, host) => {
    expect(isWebAddress(text)).toBe(true);
    expect(postingLink(text)).toEqual({ address, host });
  });

  it.each(REFUSED)("refuses %j, as the server does", (text) => {
    expect(isWebAddress(text)).toBe(false);
    expect(postingLink(text)).toBeNull();
  });

  it("makes no link without a saved URL", () => {
    expect(postingLink(null)).toBeNull();
    expect(postingLink("")).toBeNull();
  });
});
