// Overflow check: no sideways scrolling at 320, 390, 720, 1100 and 1440px with the worst-case
// job open (every field at its longest, long unbroken words). See README.md for how to run it.
//
// Usage: node web/scripts/browser-checks/overflow.mjs [label]
// The label only names the run in the output (for example "before" and "after").
import { addJobOnce, guardedSession, run, withChrome } from "./lib.mjs";

const WIDTHS = [320, 390, 720, 1100, 1440];
const label = process.argv[2] ?? "run";

// The worst-case job; mirrors WORST_CASE in web/src/test/fixtures.ts (a .ts file this script
// can't import). Added through the API, once per database copy.
const unbroken = (seed, n) => seed.repeat(Math.ceil(n / seed.length)).slice(0, n);
const longText = (n) =>
  ("Own the full sales cycle with mid-market customers and work closely with product.\n\n".repeat(400)
    .slice(0, n - 300) + unbroken("Northwind", 300)).slice(0, n);
const COMPANY = unbroken("Northwind", 200);
const PREFIX = "https://careers.example.com/jobs/";
const WORST_CASE = {
  company: COMPANY,
  title: unbroken("AccountExecutive", 200),
  url: PREFIX + unbroken("account-executive-", 2000 - PREFIX.length),
  location: unbroken("Lisbon", 200),
  work_arrangement: "hybrid",
  salary_min: 1_200_000,
  salary_max: 999_999_999,
  source: unbroken("Referral", 200),
  contact_name: unbroken("Alexandra-Marie-", 200),
  contact_email: unbroken("pat.rivera", 320 - "@example.com".length) + "@example.com",
  notes: longText(5000),
  description: longText(20000),
};

// How far the page, the board and the panel scroll sideways (0 is good), the elements past the
// right edge, and the innermost elements whose content is wider than their box. That last list
// is context, not a failure: the intended ellipses and clamps (.job-card__company, for
// example) show up there while the page itself doesn't scroll.
const MEASURE = `(() => {
  const doc = document.documentElement;
  const columns = document.querySelector(".board__columns");
  const panel = document.querySelector(".panel");
  const name = (el) => el.tagName.toLowerCase() +
    (typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\\s+/).join(".") : "");
  const off = [...document.querySelectorAll("body *")]
    .map((el) => ({ el, right: el.getBoundingClientRect().right }))
    .filter((x) => x.right > doc.clientWidth + 1)
    .sort((a, b) => b.right - a.right).slice(0, 3)
    .map((x) => name(x.el) + " @" + Math.round(x.right));
  const wide = [...document.querySelectorAll("body *")].filter((el) => el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 1);
  const culprits = wide
    .filter((el) => !wide.some((other) => other !== el && el.contains(other)))
    .sort((a, b) => (b.scrollWidth - b.clientWidth) - (a.scrollWidth - a.clientWidth)).slice(0, 5)
    .map((el) => name(el) + " +" + (el.scrollWidth - el.clientWidth));
  return {
    page: doc.scrollWidth - doc.clientWidth,
    board: columns.scrollWidth - columns.clientWidth,
    panel: panel.scrollWidth - panel.clientWidth,
    columns: getComputedStyle(columns).gridTemplateColumns.split(" ").length,
    off,
    culprits,
  };
})()`;

await run(async () => {
  const session = await guardedSession();
  if (await addJobOnce(session, WORST_CASE)) console.log("added the worst-case job");

  return withChrome(async (page) => {
    let failed = 0;
    console.log(`\n${label}:`);
    console.log("width  columns  page  board  panel  result    off-screen (up to 3)");
    for (const width of WIDTHS) {
      await page.load(width);
      await page.selectByCompany(COMPANY);
      const m = await page.evaluate(MEASURE);
      const ok = m.page <= 0 && m.board <= 0 && m.panel <= 0;
      if (!ok) failed++;
      console.log(
        `${String(width).padEnd(6)} ${String(m.columns).padEnd(8)} ${String(m.page).padEnd(5)} ` +
        `${String(m.board).padEnd(6)} ${String(m.panel).padEnd(6)} ${(ok ? "ok" : "OVERFLOW").padEnd(9)} ${m.off.join(", ")}`,
      );
      if (m.culprits.length) console.log(`       wider than their box: ${m.culprits.join(", ")}`);
    }
    console.log(failed ? `\n${failed} width(s) overflow` : "\nno sideways overflow at any width");
    return failed;
  });
});
