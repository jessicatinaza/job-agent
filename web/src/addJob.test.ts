import { describe, expect, it } from "vitest";

import openapiJson from "../openapi.json?raw";
import { ApiError } from "./api/client";
import {
  EMPTY_DRAFT, firstError, isWebAddress, LIMITS, parseSalary, saveFailure, TEXT, validate, type Draft,
} from "./addJob";
import { STATUS_ORDER } from "./status";

const API_FIELDS = JSON.parse(openapiJson).components.schemas.JobCreate.properties as Record<string, unknown>;
const draft = (o: Partial<Draft> = {}): Draft => ({ ...EMPTY_DRAFT, company: "Acme Robotics", title: "Account Executive", ...o });

describe("the form matches the API contract", () => {
  it("has exactly the API's fields", () => {
    expect(Object.keys(EMPTY_DRAFT).sort()).toEqual(Object.keys(API_FIELDS).sort());
  });

  it("limits exactly the fields the API limits, to the same lengths", () => {
    const limited = Object.keys(API_FIELDS).filter((f) => JSON.stringify(API_FIELDS[f]).includes("maxLength"));
    expect(Object.keys(LIMITS).sort()).toEqual(limited.sort());
    for (const [field, limit] of Object.entries(LIMITS)) {
      expect(JSON.stringify(API_FIELDS[field]), field).toContain(`"maxLength":${limit}`);
    }
  });
});

describe("validate", () => {
  it("requires company and title, after trimming", () => {
    expect(validate({ ...EMPTY_DRAFT, company: "   " })).toEqual({
      ok: false,
      errors: { company: TEXT.companyRequired, title: TEXT.titleRequired },
    });
  });

  it("trims text, leaves out blank optional fields, and sends salaries as numbers", () => {
    const result = validate(
      draft({ company: "  Acme Robotics ", location: "  ", salary_min: "55,000", salary_max: " 65 000 ", work_arrangement: "remote" }),
    );
    expect(result).toEqual({
      ok: true,
      body: { company: "Acme Robotics", title: "Account Executive", work_arrangement: "remote", salary_min: 55000, salary_max: 65000 },
    });
  });

  it("sends the URL as typed (trimmed), because duplicates are matched on the exact text", () => {
    expect(validate(draft({ url: " https://example.com/Jobs/7 " }))).toMatchObject({
      ok: true,
      body: { url: "https://example.com/Jobs/7" },
    });
  });

  it.each(["https://example.com/job", "http://example.com"])("accepts the web address %s", (url) => {
    expect(isWebAddress(url)).toBe(true);
  });

  it.each(["javascript:alert(1)", "data:text/html,hi", "ftp://example.com", "example.com", "https://", "mailto:a@example.com"])(
    "refuses %s",
    (url) => {
      expect(isWebAddress(url)).toBe(false);
      expect(validate(draft({ url }))).toEqual({ ok: false, errors: { url: TEXT.urlInvalid } });
    },
  );

  it.each([
    ["55000", 55000],
    ["55,000", 55000],
    ["", null],
    ["55k", "invalid"],
    ["-5", "invalid"],
    ["1.5", "invalid"],
    ["1234567890", "too_large"],
    ["000055000", 55000],
  ])("parses the salary %j as %j", (text, parsed) => {
    expect(parseSalary(text)).toBe(parsed);
  });

  it("explains salary problems in plain words", () => {
    expect(validate(draft({ salary_min: "55k", salary_max: "1234567890" }))).toEqual({
      ok: false,
      errors: { salary_min: TEXT.salaryInvalid, salary_max: TEXT.salaryTooLarge },
    });
    expect(validate(draft({ salary_min: "70000", salary_max: "60000" }))).toEqual({
      ok: false,
      errors: { salary_min: TEXT.salaryOrder },
    });
  });

  it("checks the contact email loosely", () => {
    expect(validate(draft({ contact_email: "sam@example.com" })).ok).toBe(true);
    expect(validate(draft({ contact_email: "sam at example" }))).toEqual({
      ok: false,
      errors: { contact_email: TEXT.emailInvalid },
    });
  });

  it("orders errors as they appear on screen", () => {
    expect(firstError({ salary_min: "x", title: "y" })).toBe("title");
    expect(firstError({ contact_email: "x", salary_max: "y" })).toBe("salary_max");
    expect(firstError({})).toBeNull();
  });
});

describe("saveFailure", () => {
  const SERVER = "salary_min: Input should be a valid integer; status 'passed' from 'interview'";

  it.each(["invalid_data", "invalid_request", "database_busy", "http_error"])(
    "%s: the UI's own words, never the server's text or a stored status",
    (code) => {
      const failure = saveFailure(new ApiError(422, code, SERVER));
      expect(failure.kind).toBe("message");
      const text = failure.kind === "message" ? failure.text : "";
      expect(text).not.toContain(SERVER);
      expect(text).not.toMatch(/salary_min|Input should/);
      for (const status of STATUS_ORDER) expect(text).not.toMatch(new RegExp(`\\b${status}\\b`, "i"));
    },
  );

  it("maps each code to its sentence", () => {
    expect(saveFailure(new ApiError(422, "invalid_data", SERVER))).toEqual({ kind: "message", text: TEXT.invalid });
    expect(saveFailure(new ApiError(503, "database_busy", SERVER))).toEqual({ kind: "message", text: TEXT.busy });
    expect(saveFailure(new TypeError("Failed to fetch"))).toEqual({ kind: "message", text: TEXT.failed });
  });

  it("passes the existing job's id through for duplicates, including when the API has none", () => {
    expect(saveFailure(new ApiError(409, "duplicate_url", SERVER, 4))).toEqual({ kind: "duplicate", existingId: 4 });
    expect(saveFailure(new ApiError(409, "duplicate_url", SERVER, null))).toEqual({ kind: "duplicate", existingId: null });
    expect(saveFailure(new ApiError(409, "duplicate_url", SERVER))).toEqual({ kind: "duplicate", existingId: null });
  });
});
