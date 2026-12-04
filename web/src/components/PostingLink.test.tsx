import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PostingLink } from "./PostingLink";

const anchors = () => document.querySelectorAll("a");

describe("PostingLink", () => {
  it("links a web address in a new tab, with no opener and no referrer", () => {
    render(<PostingLink url="https://careers.example.com/jobs/42" />);
    const link = screen.getByRole("link", { name: "View posting on careers.example.com, opens in a new tab" });
    expect(link.getAttribute("href")).toBe("https://careers.example.com/jobs/42");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
  });

  it("opens the parsed address, so what was checked is what the browser opens", () => {
    render(<PostingLink url="HTTPS://Example.com/a b" />);
    expect(screen.getByRole("link").getAttribute("href")).toBe("https://example.com/a%20b");
  });

  it.each(["javascript:alert(1)", "javascript://example.com/%0Aalert(1)", "data:text/html,hi", "http:example.com", "Acme careers page", "https://exa\tmple.com"])(
    "shows saved text that isn't a web address as plain text, never a link: %j",
    (url) => {
      render(<PostingLink url={url} />);
      expect(anchors()).toHaveLength(0);
      expect(screen.getByText("Saved link (not a web address):", { exact: false })).toBeTruthy();
      expect(document.querySelector(".posting__text")?.textContent).toBe(url);
    },
  );

  it("shows nothing when there's no saved URL", () => {
    const { container } = render(<PostingLink url={null} />);
    expect(container.childElementCount).toBe(0);
  });
});
