// Shared plumbing for the browser checks in this folder; README.md says how to run them.
// Nothing here is tied to one machine: Chrome comes from CHROME_PATH, the port from
// CHECK_PORT (default 8765), and the throwaway Chrome profile from the system's temp folder.
//
// Exit codes for every check: 0 clean, 1 findings, 2 a setup problem (no server, the wrong
// database, Chrome missing or not starting, a timeout).
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

/** The only database name the checks will run against: a scratch copy (see serve.py). */
export const DB_NAME = "browser-check.db";

const port = Number(process.env.CHECK_PORT ?? "8765");
if (!Number.isInteger(port) || port < 1 || port > 65535) fail(`CHECK_PORT must be a port number, not ${process.env.CHECK_PORT}`);
export const BASE = `http://127.0.0.1:${port}`;

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Stop before anything has started: a setup problem, not a finding. */
export function fail(message) {
  console.error(`browser-checks: ${message}`);
  process.exit(2);
}

/** Runs a check's `main`, which returns how many findings it printed: exit 0 for none,
 *  1 for any, 2 if it threw (a timeout, a missing element, Chrome not starting). */
export async function run(main) {
  try {
    const findings = await main();
    process.exitCode = findings > 0 ? 1 : 0;
  } catch (error) {
    console.error(`browser-checks: ${error instanceof Error ? error.message : String(error)}`);
    process.exitCode = 2;
  }
}

/**
 * Refuses to go on unless the server is serving a scratch copy: its database must be named
 * browser-check.db, and it must not be the real data/demo.db (the API reports demo: true only
 * for that file). serve.py refuses data/ itself; this is the second check. Returns the session;
 * its token stays in memory and is never printed.
 */
export async function guardedSession() {
  let response;
  try {
    response = await fetch(`${BASE}/api/session`);
  } catch {
    fail(`no server on ${BASE}; start serve.py first (see README.md)`);
  }
  if (!response.ok) fail(`GET /api/session returned ${response.status}`);
  const session = await response.json();
  if (session.db_name !== DB_NAME) fail(`refusing to run: the server's database is ${session.db_name}, not ${DB_NAME}`);
  if (session.demo !== false) fail("refusing to run: the server reports the real demo database");
  return session;
}

/** Adds a job through the API (so it goes through the repository), unless a job with the same
 *  company is already there. Returns true if it added one. */
export async function addJobOnce(session, body) {
  const jobs = await (await fetch(`${BASE}/api/jobs`)).json();
  if (jobs.some((job) => job.company === body.company)) return false;
  const response = await fetch(`${BASE}/api/jobs`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Job-Agent-Token": session.token },
    body: JSON.stringify(body),
  });
  if (response.status !== 201) throw new Error(`POST /api/jobs: ${response.status} ${await response.text()}`);
  return true;
}

/**
 * Starts headless Chrome with a throwaway profile in which every host except 127.0.0.1 fails to
 * resolve, connects to its page over the DevTools protocol, runs `body(page)` and always cleans
 * up: Chrome is stopped and the profile deleted, even after an error.
 */
export async function withChrome(body) {
  const binary = process.env.CHROME_PATH;
  if (!binary) fail("set CHROME_PATH to your Chrome or Chromium binary (see README.md)");
  if (!existsSync(binary)) fail(`CHROME_PATH does not exist: ${binary}`);

  const profile = mkdtempSync(join(tmpdir(), "job-agent-chrome-"));
  const chrome = spawn(binary, [
    "--headless=new", `--user-data-dir=${profile}`, "--remote-debugging-port=0",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
    "--disable-background-networking", "--disable-component-update", "about:blank",
  ], { stdio: "ignore" });

  let ws;
  try {
    const portFile = join(profile, "DevToolsActivePort");
    for (let i = 0; i < 100 && !existsSync(portFile); i++) await sleep(100);
    if (!existsSync(portFile)) throw new Error("Chrome didn't start within 10 seconds");
    const devtoolsPort = readFileSync(portFile, "utf8").split("\n")[0];
    const targets = await (await fetch(`http://127.0.0.1:${devtoolsPort}/json/list`)).json();
    ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
    await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
    const page = connect(ws);
    await page.send("Page.enable");
    await page.send("DOM.enable");
    await page.send("Accessibility.enable");
    return await body(page);
  } finally {
    ws?.close();
    chrome.kill();
    await sleep(300);
    rmSync(profile, { recursive: true, force: true }); // only the profile made above
  }
}

// Real key presses, so :focus-visible behaves as it does for a keyboard user.
const KEYS = { Tab: [9, "Tab", "Tab"], Enter: [13, "Enter", "Enter", "\r"], Escape: [27, "Escape", "Escape"], Space: [32, " ", "Space", " "] };
export const SHIFT = 8;

/** The page helpers every check uses: DevTools calls, evaluation, waiting, keys and loading. */
function connect(ws) {
  let nextId = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const message = JSON.parse(event.data);
    const call = pending.get(message.id);
    if (!call) return;
    pending.delete(message.id);
    message.error ? call.fail(new Error(message.error.message)) : call.ok(message.result);
  };
  const send = (method, params = {}) =>
    new Promise((ok, no) => { const id = ++nextId; pending.set(id, { ok, fail: no }); ws.send(JSON.stringify({ id, method, params })); });
  const evaluate = async (expression) => {
    const { result, exceptionDetails } = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  };
  const waitFor = async (expression, what) => {
    for (let i = 0; i < 100; i++) { if (await evaluate(expression)) return; await sleep(100); }
    throw new Error(`timed out waiting for ${what}`);
  };
  const key = async (name, modifiers = 0) => {
    const [code, k, keyCode, text] = KEYS[name];
    await send("Input.dispatchKeyEvent", { type: "keyDown", key: k, code: keyCode, windowsVirtualKeyCode: code, modifiers, ...(text ? { text } : {}) });
    await send("Input.dispatchKeyEvent", { type: "keyUp", key: k, code: keyCode, windowsVirtualKeyCode: code, modifiers });
    await sleep(80);
  };
  const type = async (text) => { await send("Input.insertText", { text }); await sleep(80); };
  /** Opens the dashboard at `width` and waits for a fresh page with cards and its fonts. */
  const load = async (width, height = 900) => {
    await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
    await send("Page.navigate", { url: `${BASE}/` });
    // The marker is set on the old page only, so this waits for the new one.
    await waitFor(`!window.__checkPage && document.readyState === "complete" && document.querySelectorAll(".job-card").length > 0`, "the board");
    await evaluate("window.__checkPage = true; document.fonts.ready.then(() => true)");
  };
  /** Clicks the card or Closed item for `company` and waits for its detail panel. */
  const selectByCompany = async (company) => {
    const clicked = await evaluate(`(() => {
      const items = [...document.querySelectorAll(".job-card, .closed-item")];
      const item = items.find((el) => el.querySelector(".job-card__company, .closed-item__company")?.textContent === ${JSON.stringify(company)});
      item?.click();
      return !!item;
    })()`);
    if (!clicked) throw new Error(`no card for ${company.slice(0, 40)}`);
    await waitFor(`document.querySelector("#panel-company")?.textContent === ${JSON.stringify(company)}`, "the detail panel");
  };
  return { send, evaluate, waitFor, key, type, load, selectByCompany };
}
