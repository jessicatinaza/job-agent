import { ApiError, type JobCreate, type WorkArrangement } from "./api/client";

/** Everything the form holds, as typed, so a draft survives closing the form. */
export type Draft = {
  company: string;
  title: string;
  url: string;
  location: string;
  work_arrangement: WorkArrangement | "";
  salary_min: string;
  salary_max: string;
  notes: string;
  source: string;
  contact_name: string;
  contact_email: string;
  description: string;
};
export type Field = keyof Draft;
export type Errors = Partial<Record<Field, string>>;

export const EMPTY_DRAFT: Draft = {
  company: "", title: "", url: "", location: "", work_arrangement: "", salary_min: "",
  salary_max: "", notes: "", source: "", contact_name: "", contact_email: "", description: "",
};

/** On-screen order: always visible, then under "More details". Errors are focused in this order. */
export const MAIN_FIELDS = ["company", "title", "url"] as const;
export const DETAIL_FIELDS = [
  "location", "work_arrangement", "salary_min", "salary_max", "notes",
  "source", "contact_name", "contact_email", "description",
] as const;

type TextField = Exclude<Field, "work_arrangement" | "salary_min" | "salary_max">;

/** JobCreate's max_length per text field (a test checks each against web/openapi.json). */
export const LIMITS: Record<TextField, number> = {
  company: 200, title: 200, url: 2000, location: 200, source: 200,
  contact_name: 200, contact_email: 320, description: 20_000, notes: 5_000,
};
export const SALARY_MAX_DIGITS = 9;

/** Every sentence the form shows, in one place. */
export const TEXT = {
  heading: "Add a role",
  company: "Company",
  title: "Job title",
  url: "Posting URL",
  required: "(required)",
  moreDetails: "More details",
  location: "Location",
  workArrangement: "Work arrangement",
  notSpecified: "Not specified",
  salaryMin: "Salary min",
  salaryMax: "Salary max",
  notes: "Notes",
  source: "Source",
  contactName: "Contact name",
  contactEmail: "Contact email",
  description: "Description",
  save: "Save role",
  saving: "Saving…",
  cancel: "Cancel",
  companyRequired: "Enter the company name.",
  titleRequired: "Enter the job title.",
  urlInvalid: "Enter the full web address, starting with https:// or http://.",
  salaryInvalid: "Enter the salary as a whole number, like 55000.",
  salaryTooLarge: "That salary looks too large. Enter it as a whole number of dollars.",
  salaryOrder: "The minimum salary can't be more than the maximum.",
  emailInvalid: "Enter an email address like name@example.com.",
  duplicate: "You've already saved this posting.",
  showExisting: "Show the saved role",
  invalid: "Some details couldn't be saved. Check the fields and try again.",
  busy: "The database is busy right now. Try again in a moment.",
  failed: "Couldn't add this role. Try again.",
  added: (company: string, title: string) => `Added ${company} — ${title}.`,
} as const;

/** A salary as typed: null when blank; commas and spaces are allowed ("55,000"). */
export function parseSalary(text: string): number | null | "invalid" | "too_large" {
  const digits = text.replace(/[\s,]/g, "");
  if (digits === "") return null;
  if (!/^\d+$/.test(digits)) return "invalid";
  if (digits.replace(/^0+(?=\d)/, "").length > SALARY_MAX_DIGITS) return "too_large";
  return Number(digits);
}

/** An absolute http(s) address with a host. javascript:, data:, ftp: and "example.com" are refused. */
export function isWebAddress(text: string): boolean {
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return false;
  }
  return (url.protocol === "https:" || url.protocol === "http:") && url.hostname !== "";
}

export function isEmail(text: string): boolean {
  return /^[^\s@]+@[^\s@]+$/.test(text);
}

const OPTIONAL_TEXT = ["url", "location", "notes", "source", "contact_name", "contact_email", "description"] as const;

/**
 * The request body, or the errors to show. Text is trimmed and blank optional fields are
 * left out (the API keeps its defaults). The URL is sent as typed (trimmed), not
 * normalized, because the API's duplicate check compares the exact text.
 */
export function validate(draft: Draft): { ok: true; body: JobCreate } | { ok: false; errors: Errors } {
  const errors: Errors = {};
  const body: JobCreate = { company: draft.company.trim(), title: draft.title.trim() };
  if (!body.company) errors.company = TEXT.companyRequired;
  if (!body.title) errors.title = TEXT.titleRequired;
  for (const field of OPTIONAL_TEXT) {
    const value = draft[field].trim();
    if (value) body[field] = value;
  }
  if (body.url != null && !isWebAddress(body.url)) errors.url = TEXT.urlInvalid;
  if (body.contact_email != null && !isEmail(body.contact_email)) errors.contact_email = TEXT.emailInvalid;
  if (draft.work_arrangement) body.work_arrangement = draft.work_arrangement;
  for (const field of ["salary_min", "salary_max"] as const) {
    const value = parseSalary(draft[field]);
    if (value === "invalid") errors[field] = TEXT.salaryInvalid;
    else if (value === "too_large") errors[field] = TEXT.salaryTooLarge;
    else if (value !== null) body[field] = value;
  }
  if (body.salary_min != null && body.salary_max != null && body.salary_min > body.salary_max) {
    errors.salary_min = TEXT.salaryOrder;
  }
  return Object.keys(errors).length > 0 ? { ok: false, errors } : { ok: true, body };
}

export function firstError(errors: Errors): Field | null {
  return [...MAIN_FIELDS, ...DETAIL_FIELDS].find((field) => errors[field]) ?? null;
}

export type SaveFailure =
  | { kind: "duplicate"; existingId: number | null }
  | { kind: "message"; text: string };

/** What to show when saving fails: the UI's own words for every code, never the server's text. */
export function saveFailure(error: unknown): SaveFailure {
  if (error instanceof ApiError) {
    switch (error.code) {
      case "duplicate_url":
        return { kind: "duplicate", existingId: error.existingJobId ?? null };
      case "invalid_data":
      case "invalid_request":
        return { kind: "message", text: TEXT.invalid };
      case "database_busy":
        return { kind: "message", text: TEXT.busy };
    }
  }
  return { kind: "message", text: TEXT.failed };
}
