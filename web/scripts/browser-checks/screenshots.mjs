// Captures the three README screenshots (docs/screenshots/) from the fictional demo data in
// headless Chrome. README.md, "README screenshots", says how to run it.
//
// Unlike the checks, this reads the real data/demo.db: only that file shows the "Demo data"
// pill, and DESIGN.md asks for README screenshots in that mode. So its guard is the reverse
// of guardedSession(): it refuses unless the API reports demo: true and demo.db. It never
// saves anything: it selects a card, opens the Add job form and types, and never presses
// Save. The PNGs go to a folder you name outside the repo; copying them into
// docs/screenshots/ is a separate step, after you've looked at them.
import { existsSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { BASE, fail, run, withChrome } from "./lib.mjs";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const SCALE = 2; // 2x, as sharp as the original Retina screenshots
const HEIGHT = 1800; // a tall viewport, so each clip is on screen without scrolling
const GAP = 24; // CSS pixels kept around each clip

const outDir = process.argv[2] ? resolve(process.argv[2]) : null;
if (!outDir) fail("name a folder for the PNGs, outside the repo: node screenshots.mjs /path/to/folder");
if (!existsSync(outDir) || !statSync(outDir).isDirectory()) fail(`no such folder: ${outDir}`);
if (outDir === REPO || outDir.startsWith(REPO + sep)) {
  fail("refusing to write inside the repo; copy the PNGs into docs/screenshots/ after reviewing them");
}

/** Refuses unless the server is on the demo database. The token is read and dropped, never printed. */
async function demoSession() {
  let response;
  try {
    response = await fetch(`${BASE}/api/session`);
  } catch {
    fail(`no server on ${BASE}; start job-agent --dev and npm run dev first (see README.md)`);
  }
  if (!response.ok) fail(`GET /api/session returned ${response.status}`);
  const { demo, db_name: dbName } = await response.json();
  if (demo !== true || dbName !== "demo.db") {
    fail(`refusing to run: the server's database is ${dbName} (demo: ${demo}), not data/demo.db`);
  }
}

// Inside Chrome, errors are thrown (not fail()), so withChrome still stops Chrome and deletes its profile.
const settle = (page) =>
  page.evaluate("document.fonts.ready.then(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(true)))))");

/** Loads the dashboard at `width` and switches to 2x for the capture. */
async function open(page, width) {
  await page.load(width, HEIGHT);
  await page.send("Emulation.setDeviceMetricsOverride", { width, height: HEIGHT, deviceScaleFactor: SCALE, mobile: false });
  if (!(await page.evaluate(`!!document.querySelector('[aria-label="Closed counts"]')`))) {
    throw new Error("no Closed counts on the page: is the dev server serving the current source?");
  }
  await page.evaluate("document.activeElement?.blur(); true"); // no focus ring in the picture
  await settle(page);
}

/** The full-width band from `top` to `bottom` (CSS pixels, viewport coordinates), with a margin. */
const band = (top, bottom) =>
  `(() => { const t = Math.max(0, ${top} - ${GAP}); return { x: 0, y: t, width: document.documentElement.clientWidth, height: Math.ceil(${bottom} + ${GAP} - t) }; })()`;

async function shoot(page, name, rect) {
  const { data } = await page.send("Page.captureScreenshot", { format: "png", clip: { ...rect, scale: 1 } });
  writeFileSync(join(outDir, name), Buffer.from(data, "base64"));
  console.log(`  ${name.padEnd(12)} ${Math.round(rect.width * SCALE)}x${Math.round(rect.height * SCALE)}`);
}

const box = (selector) => `document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect()`;
const field = (label) =>
  `[...document.querySelectorAll("label")].find((l) => l.textContent.startsWith(${JSON.stringify(label)}))?.control`;

run(async () => {
  await demoSession();
  return withChrome(async (page) => {
    console.log(`demo database confirmed; writing to ${outDir}`);

    // 1. The board: nothing selected, from the top of the page to the end of the Closed row.
    await open(page, 1440);
    await shoot(page, "board.png", await page.evaluate(band("0", `${box(".closed")}.bottom`)));

    // 2. A closed role selected: from the column headers to the end of the panel or the Closed row.
    await open(page, 1440);
    await page.selectByCompany("Brindlecove Analytics");
    if (!(await page.evaluate(`!!document.querySelector('.closed-item[aria-pressed="true"]')`))) {
      throw new Error("Brindlecove Analytics isn't in the Closed row any more; pick another closed role");
    }
    await page.evaluate("document.activeElement?.blur(); true");
    await settle(page);
    await shoot(page, "detail.png", await page.evaluate(
      band(`${box(".board__columns")}.top`, `Math.max(${box(".closed")}.bottom, ${box(".workspace > .panel")}.bottom)`),
    ));

    // 3. The Add job form, filled in with fictional values and not saved, at 1360px as before.
    await open(page, 1360);
    await page.evaluate(`[...document.querySelectorAll("button")].find((b) => b.textContent.trim() === "Add job").click(); true`);
    await page.waitFor(`!!${field("Company")}`, "the Add job form");
    const values = [["Company", "Riverlark Software"], ["Job title", "Account Executive"], ["Posting URL", "https://careers.example.com/jobs/123"]];
    for (const [label, value] of values) {
      await page.evaluate(`${field(label)}.focus(); true`);
      await page.type(value);
      if ((await page.evaluate(`${field(label)}.value`)) !== value) throw new Error(`couldn't fill ${label}`);
    }
    await page.evaluate("document.activeElement?.blur(); true");
    await settle(page);
    await shoot(page, "add-job.png", await page.evaluate(band(`${box(".hero")}.top`, `${box(".workspace > .panel")}.bottom`)));

    return 0; // pictures, not findings
  });
});
