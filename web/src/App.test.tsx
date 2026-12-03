import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ApiError, type Summary } from "./api/client";
import { App } from "./App";

const counts = (overrides: Partial<Summary["current"]> = {}): Summary["current"] => ({
  found: 0, tailored: 0, approved: 0, applied: 0, interview: 0, offer: 0, rejected: 0, passed: 0,
  ...overrides,
});

const SUMMARY: Summary = {
  total: 6,
  active: 4,
  current: counts({ found: 2, tailored: 1, interview: 1, offer: 1, rejected: 1 }),
  ever: counts({ found: 6, tailored: 4, applied: 3, interview: 2, offer: 1, rejected: 1 }),
  interview_rate: 67,
};

const fake = (result: Promise<Summary>) => ({ getSummary: () => result });

describe("App (plumbing check)", () => {
  it("shows the summary numbers from the API", async () => {
    render(<App client={fake(Promise.resolve(SUMMARY))} />);
    expect(await screen.findByText(/4 roles in motion · 6 tracked · interview rate 67%/)).toBeTruthy();
    const interviewRow = screen.getByRole("rowheader", { name: /Interview/ }).closest("tr")!;
    expect([...interviewRow.querySelectorAll("td")].map((td) => td.textContent)).toEqual(["1", "2"]);
  });

  it("lists all eight statuses in display order", async () => {
    render(<App client={fake(Promise.resolve(SUMMARY))} />);
    const rows = await screen.findAllByRole("rowheader");
    expect(rows.map((r) => r.textContent?.replace("● ", ""))).toEqual([
      "Found", "Tailored", "Approved", "Applied", "Interview", "Offer", "Rejected", "Passed",
    ]);
  });

  it("shows a dash when there's no interview rate yet", async () => {
    render(<App client={fake(Promise.resolve({ ...SUMMARY, interview_rate: null }))} />);
    expect(await screen.findByText(/interview rate —/)).toBeTruthy();
  });

  it("shows the server's message when loading fails", async () => {
    const error = new ApiError(503, "database_busy", "The database is busy. Try again.");
    render(<App client={fake(Promise.reject(error))} />);
    expect((await screen.findByRole("alert")).textContent).toContain("The database is busy. Try again.");
  });
});
