import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ClampedText } from "./ClampedText";

// jsdom has no layout: every height is 0. These tests give elements the heights a browser
// would report: scrollHeight is the full text, clientHeight the visible (clamped) box. They
// sit on HTMLElement.prototype, in front of jsdom's own on Element.prototype, and are
// deleted after each test, which brings jsdom's back.
function fakeHeights(full: number, visible: number) {
  Object.defineProperty(HTMLElement.prototype, "scrollHeight", { configurable: true, get: () => full });
  Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => visible });
}
afterEach(() => {
  Reflect.deleteProperty(HTMLElement.prototype, "scrollHeight");
  Reflect.deleteProperty(HTMLElement.prototype, "clientHeight");
});

const LONG = "About the role\nWorking with the founders\n\n" + "More about the team and the product. ".repeat(40);
const paragraph = () => document.querySelector<HTMLElement>(".clamped")!;
const collapsed = () => paragraph().classList.contains("clamped--collapsed");

describe("ClampedText", () => {
  it.each([[120, 120], [121, 120]])("shows no button when the text fits (full %ipx, visible %ipx)", (full, visible) => {
    fakeHeights(full, visible);
    render(<ClampedText text="Short and sweet" label="Description" />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("gives cut-off text a Show more button that names the field and points at the text", () => {
    fakeHeights(300, 120);
    render(<ClampedText text={LONG} label="Description" />);
    expect(screen.queryByRole("button", { name: "Show more of the description" })).not.toBeNull();
    const button = screen.getByRole("button", { name: "Show more of the description" });
    expect(button.textContent).toBe("Show more");
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(paragraph().id).not.toBe("");
    expect(button.getAttribute("aria-controls")).toBe(paragraph().id);
    expect(collapsed()).toBe(true);
  });

  it("keeps the whole text in the page while collapsed, line breaks included", () => {
    fakeHeights(300, 120);
    render(<ClampedText text={LONG} label="Description" />);
    expect(paragraph().textContent).toBe(LONG);
  });

  it("Show more removes the clamp and becomes Show less, with focus staying on the button", () => {
    fakeHeights(300, 120);
    render(<ClampedText text={LONG} label="Description" />);
    const button = screen.getByRole("button", { name: "Show more of the description" });
    button.focus();
    fireEvent.click(button);
    expect(collapsed()).toBe(false);
    expect(screen.getByRole("button", { name: "Show less of the description" })).toBe(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(document.activeElement).toBe(button);
    fireEvent.click(button);
    expect(collapsed()).toBe(true);
    expect(screen.getByRole("button", { name: "Show more of the description" })).toBe(button);
    expect(document.activeElement).toBe(button);
  });

  it("is a real button in the tab order (Enter and Space are checked in a real browser)", () => {
    fakeHeights(300, 120);
    render(<ClampedText text={LONG} label="Notes" />);
    const button = screen.getByRole("button", { name: "Show more of the notes" });
    expect(button.tagName).toBe("BUTTON");
    expect(button.getAttribute("type")).toBe("button");
    expect(button.tabIndex).toBe(0);
  });

  it("new text starts collapsed again and is measured again", () => {
    fakeHeights(300, 120);
    const { rerender } = render(<ClampedText text={LONG} label="Description" />);
    fireEvent.click(screen.getByRole("button", { name: "Show more of the description" }));
    rerender(<ClampedText text={`${LONG}Updated.`} label="Description" />);
    expect(collapsed()).toBe(true);
    expect(screen.getByRole("button", { name: "Show more of the description" }).getAttribute("aria-expanded")).toBe("false");
    fakeHeights(120, 120); // the next text fits
    rerender(<ClampedText text="Now short" label="Description" />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("gives Notes and Description each their own text to control", () => {
    fakeHeights(300, 120);
    render(<><ClampedText text={LONG} label="Notes" /><ClampedText text={`${LONG}!`} label="Description" /></>);
    const [notes, description] = [...document.querySelectorAll<HTMLElement>(".clamped")];
    expect(screen.getByRole("button", { name: "Show more of the notes" }).getAttribute("aria-controls")).toBe(notes!.id);
    expect(screen.getByRole("button", { name: "Show more of the description" }).getAttribute("aria-controls")).toBe(description!.id);
    expect(notes!.id).not.toBe(description!.id);
  });
});
