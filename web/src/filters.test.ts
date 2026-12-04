import { describe, expect, it } from "vitest";

import { makeJob } from "./test/fixtures";
import { apiReached, filterSentence, isFiltering, matchesSearch, tileName, visibleJobs } from "./filters";

const ACME = makeJob({ id: 1, company: "Acme Robotics", title: "Account Executive", status: "found" });
const BLUE = makeJob({ id: 2, company: "Bluefin Studio", title: "Sales Lead", status: "offer" });
const GONE = makeJob({ id: 3, company: "Acme Labs", title: "Partner Manager", status: "rejected" });

describe("search", () => {
  it.each([["acme"], ["ACME"], ["  Acme  "], ["robot"], ["account exec"]])("matches %j by company or title", (q) => {
    expect(matchesSearch(ACME, q)).toBe(true);
  });

  it("matches the title on its own", () => {
    expect(matchesSearch(BLUE, "sales")).toBe(true);
  });

  it("doesn't match other text, and an empty search matches everything", () => {
    expect(matchesSearch(ACME, "bluefin")).toBe(false);
    expect(matchesSearch(ACME, "   ")).toBe(true);
  });
});

describe("tiles", () => {
  it("asks the API only for the ever-reached tiles", () => {
    expect([apiReached("applied"), apiReached("interview"), apiReached("offer"), apiReached(null)]).toEqual([
      "applied", "interview", undefined, undefined,
    ]);
  });

  it("Offers keeps only jobs whose status is offer; search applies on top, including closed jobs", () => {
    expect(visibleJobs([ACME, BLUE, GONE], "offer", "")).toEqual([BLUE]);
    expect(visibleJobs([ACME, BLUE, GONE], null, "acme")).toEqual([ACME, GONE]);
    expect(visibleJobs([ACME, BLUE, GONE], "applied", "")).toEqual([ACME, BLUE, GONE]); // the API already filtered
  });

  it("names tiles with the visible label first", () => {
    expect(tileName("applied", "Applied", 8)).toBe("Applied: 8 roles. Show the roles that reached Applied.");
    expect(tileName("interview", "Interviews", 1)).toBe("Interviews: 1 role. Show the roles that reached Interview.");
    expect(tileName("offer", "Offers", 0)).toBe("Offers: 0 roles. Show the roles in Offer right now.");
  });
});

describe("filterSentence", () => {
  it("words each combination", () => {
    expect(filterSentence("applied", "", 3)).toBe("Showing 3 roles that reached Applied.");
    expect(filterSentence("offer", "  acme ", 1)).toBe('Showing 1 role in Offer right now, matching "acme".');
    expect(filterSentence(null, "acme", 2)).toBe('Showing 2 roles, matching "acme".');
    expect(filterSentence("interview", "zzz", 0)).toBe("No roles match these filters.");
  });

  it("knows when anything is filtering", () => {
    expect(isFiltering(null, "  ")).toBe(false);
    expect(isFiltering(null, "a")).toBe(true);
    expect(isFiltering("offer", "")).toBe(true);
  });
});
