import { describe, expect, it } from "vitest";

import { ageDays, cardMeta, detailMeta, formatDate, money, parseTimestamp, salaryText } from "./format";
import { makeJob, NOW } from "./test/fixtures";

describe("money and salaryText (same cases as tests/test_dashboard.py)", () => {
  it.each([
    [50_000, 65_000, "$50K–$65K"],
    [52_500, 1_200_000, "$52.5K–$1.2M"],
    [60_000, 60_000, "$60K"],
    [50_000, null, "$50K+"],
    [null, 65_000, "Up to $65K"],
    [null, null, null],
  ])("%s to %s → %s", (low, high, text) => {
    expect(salaryText(low, high)).toBe(text);
  });

  it("formats small amounts without a suffix", () => {
    expect(money(950)).toBe("$950");
  });
});

describe("meta lines", () => {
  const job = makeJob({ id: 1, work_arrangement: "remote", location: "Remote", salary_min: 55_000, salary_max: 65_000 });

  it("card: arrangement and salary", () => {
    expect(cardMeta(job)).toBe("Remote · $55K–$65K");
  });

  it("panel: drops a location that repeats the arrangement", () => {
    expect(detailMeta(job)).toBe("Remote · $55K–$65K");
    expect(detailMeta({ ...job, location: "Lisbon" })).toBe("Remote · Lisbon · $55K–$65K");
  });

  it("is empty, never 'null', when nothing is known", () => {
    expect(cardMeta(makeJob({ id: 2 }))).toBe("");
    expect(detailMeta(makeJob({ id: 2 }))).toBe("");
  });
});

describe("parseTimestamp (the API's real format)", () => {
  it("reads whole seconds and microseconds, in UTC", () => {
    expect(parseTimestamp("2026-11-03T17:00:00Z")?.toISOString()).toBe("2026-11-03T17:00:00.000Z");
    expect(parseTimestamp("2026-12-03T01:49:17.113246Z")?.toISOString()).toBe("2026-12-03T01:49:17.113Z");
  });

  it("honours an explicit offset", () => {
    expect(parseTimestamp("2026-11-03T17:00:00+02:00")?.toISOString()).toBe("2026-11-03T15:00:00.000Z");
  });

  it.each([
    "2026-11-07 12:00:00", // no "T", no zone: would be guessed as local time
    "2026-11-07T12:00:00", // no zone
    "2026-11-07",
    "not a date",
    "",
  ])("refuses to guess: %j → null", (text) => {
    expect(parseTimestamp(text)).toBeNull();
  });
});

describe("dates", () => {
  it("counts whole days since the job was added, never negative", () => {
    expect(ageDays("2026-11-07T12:00:00Z", NOW)).toBe(26);
    expect(ageDays("2026-12-03T11:00:00.999999Z", NOW)).toBe(0);
    expect(ageDays("2026-12-04T12:00:00Z", NOW)).toBe(0);
  });

  it("gives no age for an unreadable timestamp", () => {
    expect(ageDays("2026-11-07 12:00:00", NOW)).toBeNull();
  });

  it("formats a date for people, or a dash", () => {
    expect(formatDate("2026-11-07T12:00:00Z")).toBe("Nov 7, 2026"); // noon UTC: the same date in any common zone
    expect(formatDate("2026-11-21T12:14:03.482117Z")).toBe("Nov 21, 2026");
    expect(formatDate("garbage")).toBe("—");
  });
});
