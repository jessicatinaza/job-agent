/**
 * The only code that talks to the API. Types come from the generated schema
 * (src/api/schema.d.ts, produced by `npm run gen:api` from web/openapi.json).
 *
 * The per-launch token is fetched once from /api/session and kept in memory only:
 * never in localStorage, never in a URL. It is sent as X-Job-Agent-Token on every
 * request except GET and HEAD, matching the server's rule.
 */
import type { components } from "./schema";

type Schemas = components["schemas"];
export type Session = Schemas["Session"];
export type Summary = Schemas["Summary"];
export type Status = Schemas["Status"];
export type StatusCounts = Schemas["StatusCounts"];
export type Job = Schemas["JobOut"];
export type JobDetail = Schemas["JobDetail"];
export type StatusChange = Schemas["StatusChangeOut"];
export type WorkArrangement = Schemas["WorkArrangement"];
export type StatusUpdate = Schemas["StatusUpdate"];
export type JobCreate = Schemas["JobCreate"];
export type BoardKind = Schemas["BoardKind"];
export type Company = Schemas["CompanyOut"];
export type CompanyCreate = Schemas["CompanyCreate"];
export type BoardPreviewRequest = Schemas["BoardPreviewRequest"];
export type BoardPreview = Schemas["BoardPreviewOut"];
export type CheckResult = Schemas["CheckResultOut"];
export type Posting = Schemas["PostingOut"];

export const TOKEN_HEADER = "X-Job-Agent-Token";
const SAFE_METHODS = new Set(["GET", "HEAD"]);

/** An API failure, carrying the server's ErrorOut fields. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly existingJobId: number | null;

  constructor(status: number, code: string, message: string, existingJobId: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.existingJobId = existingJobId;
  }
}

/** A readable message from anything thrown (ApiError carries the server's message). */
export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isErrorOut(value: unknown): value is Schemas["ErrorOut"] {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as Record<string, unknown>).error === "string" &&
    typeof (value as Record<string, unknown>).message === "string"
  );
}

async function toApiError(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null);
  if (isErrorOut(body)) {
    return new ApiError(response.status, body.error, body.message, body.existing_job_id ?? null);
  }
  return new ApiError(response.status, "http_error", `The server answered ${response.status}.`);
}

export function createClient(fetchImpl: typeof fetch = (...args) => fetch(...args)) {
  let session: Promise<Session> | null = null;

  async function send<T>(method: string, path: string, body?: unknown, retried = false): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (!SAFE_METHODS.has(method)) {
      headers[TOKEN_HEADER] = (await getSession()).token;
    }
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    const response = await fetchImpl(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      cache: "no-store",
    });
    if (response.ok) {
      return (await response.json()) as T;
    }
    const error = await toApiError(response);
    if (error.code === "invalid_token" && !retried) {
      // The server restarted and issued a new token. The rejected request never reached
      // the API (the token is checked before routing), so retrying once is safe.
      session = null;
      return send<T>(method, path, body, true);
    }
    throw error;
  }

  function getSession(): Promise<Session> {
    if (session === null) {
      session = send<Session>("GET", "/api/session").catch((error: unknown) => {
        session = null; // don't cache a failure; the next call tries again
        throw error;
      });
    }
    return session;
  }

  return {
    getSession,
    getSummary: () => send<Summary>("GET", "/api/summary"),
    // `reached`: only jobs that ever reached this status (from their history; the API decides).
    getJobs: (reached?: Status) =>
      send<Job[]>("GET", reached ? `/api/jobs?${new URLSearchParams({ reached })}` : "/api/jobs"),
    getJob: (id: number) => send<JobDetail>("GET", `/api/jobs/${id}`),
    moveJob: (id: number, status: Status, note: string | null) =>
      send<Job>("POST", `/api/jobs/${id}/status`, { status, note } satisfies StatusUpdate),
    undoJob: (id: number) => send<Job>("POST", `/api/jobs/${id}/undo`),
    addJob: (fields: JobCreate) => send<Job>("POST", "/api/jobs", fields),
    // Company watch. The POSTs that read a job board (preview, check, add to board) can fail
    // with 502 source_error; adding a posting the board dropped fails with 409 no_longer_listed.
    getCompanies: () => send<Company[]>("GET", "/api/companies"),
    previewBoard: (board_kind: BoardKind, board: string) =>
      send<BoardPreview>("POST", "/api/companies/preview", { board_kind, board } satisfies BoardPreviewRequest),
    addCompany: (fields: CompanyCreate) => send<Company>("POST", "/api/companies", fields),
    checkCompany: (id: number) => send<CheckResult>("POST", `/api/companies/${id}/check`),
    getPostings: (companyId: number) => send<Posting[]>("GET", `/api/companies/${companyId}/postings`),
    addPostingToBoard: (postingId: number) => send<Job>("POST", `/api/postings/${postingId}/add`),
    get: <T>(path: string) => send<T>("GET", path),
    post: <T>(path: string, body?: unknown) => send<T>("POST", path, body),
  };
}

export type ApiClient = ReturnType<typeof createClient>;

export const api = createClient();
