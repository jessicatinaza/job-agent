import { describe, expect, it, vi } from "vitest";

import { ApiError, createClient, TOKEN_HEADER } from "./client";

const SESSION = { token: "t".repeat(43), demo: true, db_name: "demo.db" };

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** A fake fetch: /api/session returns the next token in `tokens`; other paths use `handler`. */
function fakeFetch(handler: (path: string, init: RequestInit) => Response, tokens = [SESSION.token]) {
  let sessions = 0;
  return vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = String(input);
    if (path === "/api/session") {
      const token = tokens[Math.min(sessions++, tokens.length - 1)];
      return json(200, { ...SESSION, token });
    }
    return handler(path, init);
  });
}

const headersOf = (init: RequestInit) => init.headers as Record<string, string>;
const calls = (f: ReturnType<typeof fakeFetch>) => f.mock.calls.map(([path]) => String(path));

describe("API client", () => {
  it("sends GETs without a token and without fetching the session", async () => {
    const fetch = fakeFetch(() => json(200, { total: 0 }));
    await createClient(fetch).getSummary();
    expect(calls(fetch)).toEqual(["/api/summary"]);
    expect(headersOf(fetch.mock.calls[0]![1]!)).not.toHaveProperty(TOKEN_HEADER);
  });

  it("sends the session token on POSTs, fetching the session once", async () => {
    const fetch = fakeFetch(() => json(201, { id: 1 }));
    const client = createClient(fetch);
    await Promise.all([client.post("/api/jobs", { a: 1 }), client.post("/api/jobs", { a: 2 })]);
    expect(calls(fetch).filter((p) => p === "/api/session")).toHaveLength(1);
    for (const [path, init] of fetch.mock.calls) {
      if (String(path) === "/api/jobs") {
        expect(headersOf(init!)[TOKEN_HEADER]).toBe(SESSION.token);
        expect(headersOf(init!)["Content-Type"]).toBe("application/json");
      }
    }
  });

  it("loads one job's details with a GET and no token", async () => {
    const fetch = fakeFetch(() => json(200, { job: {}, history: [], next_statuses: [], undoable: null }));
    await createClient(fetch).getJob(7);
    expect(calls(fetch)).toEqual(["/api/jobs/7"]);
    expect(headersOf(fetch.mock.calls[0]![1]!)).not.toHaveProperty(TOKEN_HEADER);
  });

  it("moves a job with a POST carrying the token and {status, note}", async () => {
    const fetch = fakeFetch(() => json(200, { id: 7 }));
    await createClient(fetch).moveJob(7, "applied", "resume v2");
    const [path, init] = fetch.mock.calls.find(([p]) => String(p) !== "/api/session")!;
    expect(String(path)).toBe("/api/jobs/7/status");
    expect(init!.method).toBe("POST");
    expect(headersOf(init!)[TOKEN_HEADER]).toBe(SESSION.token);
    expect(JSON.parse(String(init!.body))).toEqual({ status: "applied", note: "resume v2" });
  });

  it("undoes with a POST carrying the token and no body", async () => {
    const fetch = fakeFetch(() => json(200, { id: 7 }));
    await createClient(fetch).undoJob(7);
    const [path, init] = fetch.mock.calls.find(([p]) => String(p) !== "/api/session")!;
    expect(String(path)).toBe("/api/jobs/7/undo");
    expect(init!.method).toBe("POST");
    expect(headersOf(init!)[TOKEN_HEADER]).toBe(SESSION.token);
    expect(init!.body).toBeUndefined();
  });

  it("never puts the token in a URL", async () => {
    const fetch = fakeFetch(() => json(200, {}));
    await createClient(fetch).post("/api/jobs/1/undo");
    expect(calls(fetch).some((p) => p.includes(SESSION.token))).toBe(false);
  });

  it("lists jobs, or only those that reached a status, without a token", async () => {
    const fetch = fakeFetch(() => json(200, []));
    const client = createClient(fetch);
    await client.getJobs();
    await client.getJobs("applied");
    expect(calls(fetch)).toEqual(["/api/jobs", "/api/jobs?reached=applied"]);
    for (const [, init] of fetch.mock.calls) expect(headersOf(init!)).not.toHaveProperty(TOKEN_HEADER);
  });

  it("adds a job with a POST carrying the token and the given fields", async () => {
    const fetch = fakeFetch(() => json(201, { id: 9 }));
    await createClient(fetch).addJob({ company: "Acme Robotics", title: "Account Executive" });
    const [path, init] = fetch.mock.calls.find(([p]) => String(p) !== "/api/session")!;
    expect(String(path)).toBe("/api/jobs");
    expect(init!.method).toBe("POST");
    expect(headersOf(init!)[TOKEN_HEADER]).toBe(SESSION.token);
    expect(JSON.parse(String(init!.body))).toEqual({ company: "Acme Robotics", title: "Account Executive" });
  });

  it("gives ApiError a null existingJobId when the body has none", async () => {
    const body = { error: "duplicate_url", message: "Already tracked." };
    const error = await createClient(fakeFetch(() => json(409, body)))
      .addJob({ company: "Acme Robotics", title: "Account Executive" })
      .catch((e: unknown) => e);
    expect(error).toMatchObject({ code: "duplicate_url", existingJobId: null });
  });

  it("turns an ErrorOut body into an ApiError", async () => {
    const body = { error: "duplicate_url", message: "Already tracked.", existing_job_id: 7 };
    const client = createClient(fakeFetch(() => json(409, body)));
    const error = await client.post("/api/jobs", {}).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: "duplicate_url", message: "Already tracked.", existingJobId: 7 });
  });

  it("gives a readable error when the body isn't ErrorOut", async () => {
    const client = createClient(fakeFetch(() => new Response("<html>oops</html>", { status: 502 })));
    await expect(client.getSummary()).rejects.toMatchObject({ status: 502, code: "http_error" });
  });

  it("refreshes the token and retries once after invalid_token", async () => {
    const newToken = "n".repeat(43);
    const fetch = fakeFetch(
      (_path, init) =>
        headersOf(init)[TOKEN_HEADER] === newToken
          ? json(200, { ok: true })
          : json(403, { error: "invalid_token", message: "Reload." }),
      [SESSION.token, newToken],
    );
    await expect(createClient(fetch).post("/api/jobs/1/undo")).resolves.toEqual({ ok: true });
    expect(calls(fetch)).toEqual(["/api/session", "/api/jobs/1/undo", "/api/session", "/api/jobs/1/undo"]);
  });

  it("retries only once", async () => {
    const fetch = fakeFetch(() => json(403, { error: "invalid_token", message: "Reload." }));
    await expect(createClient(fetch).post("/api/jobs")).rejects.toMatchObject({ code: "invalid_token" });
    expect(calls(fetch).filter((p) => p === "/api/jobs")).toHaveLength(2);
  });

  it("doesn't cache a failed session fetch", async () => {
    let first = true;
    const fetch = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input) === "/api/session") {
        if (first) {
          first = false;
          return json(503, { error: "database_busy", message: "Busy." });
        }
        return json(200, SESSION);
      }
      return json(200, {});
    });
    const client = createClient(fetch);
    await expect(client.getSession()).rejects.toMatchObject({ code: "database_busy" });
    await expect(client.getSession()).resolves.toEqual(SESSION);
  });
});

describe("API client: company watch", () => {
  /** The calls a client made, without the session fetch. */
  const apiCalls = (f: ReturnType<typeof fakeFetch>) =>
    f.mock.calls.filter(([p]) => String(p) !== "/api/session");

  it("lists companies and a company's postings with GETs, no token and no session fetch", async () => {
    const fetch = fakeFetch(() => json(200, []));
    const client = createClient(fetch);
    await client.getCompanies();
    await client.getPostings(3);
    expect(calls(fetch)).toEqual(["/api/companies", "/api/companies/3/postings"]);
    for (const [, init] of fetch.mock.calls) {
      expect(init!.method).toBe("GET");
      expect(headersOf(init!)).not.toHaveProperty(TOKEN_HEADER);
    }
  });

  it("sends the session token on all four POSTs", async () => {
    const fetch = fakeFetch(() => json(200, {}));
    const client = createClient(fetch);
    await client.previewBoard("greenhouse", "acmerobotics");
    await client.addCompany({ name: "Acme Robotics", board_kind: "greenhouse", board: "acmerobotics" });
    await client.checkCompany(3);
    await client.addPostingToBoard(12);
    const posts = apiCalls(fetch);
    expect(posts.map(([p]) => String(p))).toEqual([
      "/api/companies/preview",
      "/api/companies",
      "/api/companies/3/check",
      "/api/postings/12/add",
    ]);
    for (const [, init] of posts) {
      expect(init!.method).toBe("POST");
      expect(headersOf(init!)[TOKEN_HEADER]).toBe(SESSION.token);
    }
  });

  it("previews a board with {board_kind, board} as JSON", async () => {
    const fetch = fakeFetch(() => json(200, { board_kind: "greenhouse", board_token: "acmerobotics", open_postings: 23 }));
    await createClient(fetch).previewBoard("greenhouse", "https://boards.greenhouse.io/acmerobotics");
    const [, init] = apiCalls(fetch)[0]!;
    expect(headersOf(init!)["Content-Type"]).toBe("application/json");
    expect(JSON.parse(String(init!.body))).toEqual({
      board_kind: "greenhouse",
      board: "https://boards.greenhouse.io/acmerobotics",
    });
  });

  it("adds a company with the given fields as JSON", async () => {
    const fetch = fakeFetch(() => json(201, { id: 3 }));
    const fields = {
      name: "Acme Robotics",
      board_kind: "greenhouse",
      board: "acmerobotics",
      careers_url: "https://example.com/careers",
    } as const;
    await createClient(fetch).addCompany(fields);
    const [, init] = apiCalls(fetch)[0]!;
    expect(headersOf(init!)["Content-Type"]).toBe("application/json");
    expect(JSON.parse(String(init!.body))).toEqual(fields);
  });

  it("checks a company and adds a posting to the board with no body", async () => {
    const fetch = fakeFetch(() => json(200, {}));
    const client = createClient(fetch);
    await client.checkCompany(3);
    await client.addPostingToBoard(12);
    for (const [, init] of apiCalls(fetch)) {
      expect(init!.body).toBeUndefined();
      expect(headersOf(init!)).not.toHaveProperty("Content-Type");
    }
  });

  it("turns a 502 source_error into an ApiError", async () => {
    const body = { error: "source_error", message: "The job board couldn't be read." };
    const error = await createClient(fakeFetch(() => json(502, body)))
      .checkCompany(3)
      .catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 502, code: "source_error" });
  });

  it("turns a 409 no_longer_listed into an ApiError", async () => {
    const body = { error: "no_longer_listed", message: "The board no longer lists this posting." };
    const error = await createClient(fakeFetch(() => json(409, body)))
      .addPostingToBoard(12)
      .catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: "no_longer_listed" });
  });
});
