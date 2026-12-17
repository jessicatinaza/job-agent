// Clamp check: the description's 6-line clamp and its "Show more" button in a real browser,
// which jsdom can't lay out. See README.md for how to run it.
//
// Usage: node web/scripts/browser-checks/clamp.mjs
// It adds one job whose description is cut off at 1440px (the panel beside the board) and fits
// at 1000px (the panel below the board, full width), then checks, in order:
//   1. the clamp: collapsed, the text shows exactly 6 lines and is cut off;
//   2. the button: its name, aria-expanded and aria-controls;
//   3. Enter expands and Space collapses, with focus staying on the button;
//   4. the resize remeasure: no button once the text fits, the button back once it's cut again;
//   5. the "Show less" focus case: expanded at 1440px, widened to 1000px, "Show less" pressed:
//      the button goes, focus moves to the text (not the page), and Tab moves on from there to
//      the next stop (the page's first, when the text is the last stop, as it is here).
import { addJobOnce, guardedSession, run, withChrome } from "./lib.mjs";

const BESIDE = 1440; // panel beside the board (about 360px): the description is cut off
const BELOW = 1000;  // panel below the board, full width: the same description fits
const COMPANY = "Clamp Check Co";
const DESCRIPTION = "Partner with product and design to plan and ship quarterly launches. ".repeat(7).trim();
const JOB = { company: COMPANY, title: "Launch Manager", work_arrangement: "hybrid", description: DESCRIPTION };

// The description's paragraph and its button, as plain values.
const STATE = `(() => {
  const p = [...document.querySelectorAll(".clamped")].find((el) => el.textContent === ${JSON.stringify(DESCRIPTION)});
  if (!p) return null;
  const button = [...document.querySelectorAll(".clamped__toggle")].find((b) => b.getAttribute("aria-controls") === p.id);
  const active = document.activeElement;
  return {
    collapsed: p.classList.contains("clamped--collapsed"),
    cut: p.scrollHeight > p.clientHeight + 1,
    lines: Math.round(p.clientHeight / parseFloat(getComputedStyle(p).lineHeight)),
    tabindex: p.getAttribute("tabindex"),
    button: button && { text: button.textContent, name: button.getAttribute("aria-label"), expanded: button.getAttribute("aria-expanded") },
    focus: active === button ? "button" : active === p ? "text" : active === document.body ? "page"
      : active.tagName.toLowerCase() + (active.id ? "#" + active.id : ""),
    // After a Tab from the text: is focus on the next stop? That's the first tabbable element
    // after the text, or the page's first when the text is the last stop (Tab wraps around).
    next: (() => {
      const stops = [...document.querySelectorAll('button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])')]
        .filter((el) => el.checkVisibility());
      return (stops.find((el) => p.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) ?? stops[0]) === active;
    })(),
  };
})()`;

await run(async () => {
  const session = await guardedSession();
  if (await addJobOnce(session, JOB)) console.log("added the clamp-check job");

  return withChrome(async (page) => {
    let failed = 0;
    const check = (name, ok, detail) => {
      if (!ok) failed++;
      console.log(`${(ok ? "ok" : "FAIL").padEnd(5)} ${name}${detail ? `  (${detail})` : ""}`);
    };
    const state = () => page.evaluate(STATE);
    const resize = (width) => page.send("Emulation.setDeviceMetricsOverride", { width, height: 900, deviceScaleFactor: 1, mobile: false });
    const focusButton = () => page.evaluate(`document.querySelector(".clamped__toggle").focus()`);
    const buttonShown = (shown) => page.waitFor(`!!document.querySelector(".clamped__toggle") === ${shown}`, shown ? "the Show more button" : "the button to go");

    // Preconditions: if the layout changes so that these stop holding, the check can't say
    // anything; that's a setup problem (exit 2), not a finding. Adjust DESCRIPTION's length.
    await page.load(BESIDE);
    await page.selectByCompany(COMPANY);
    try { await buttonShown(true); } catch { throw new Error(`the description isn't cut off at ${BESIDE}px; make DESCRIPTION longer`); }
    await page.load(BELOW);
    await page.selectByCompany(COMPANY);
    if ((await state()).cut) throw new Error(`the description is still cut off at ${BELOW}px; make DESCRIPTION shorter`);

    console.log(`\nclamp at ${BESIDE}px:`);
    await page.load(BESIDE);
    await page.selectByCompany(COMPANY);
    await buttonShown(true);
    let s = await state();
    check("1. collapsed text shows 6 lines and is cut off", s.collapsed && s.cut && s.lines === 6, `${s.lines} lines`);
    check('2. button named "Show more of the description", not expanded',
      s.button?.name === "Show more of the description" && s.button.text === "Show more" && s.button.expanded === "false",
      `name "${s.button?.name}", aria-expanded ${s.button?.expanded}`);

    await focusButton();
    await page.key("Enter");
    s = await state();
    check("3a. Enter expands: full text, Show less, focus on the button",
      !s.collapsed && !s.cut && s.button?.name === "Show less of the description" && s.button.expanded === "true" && s.focus === "button",
      `${s.lines} lines, focus on ${s.focus}`);
    await page.key("Space");
    s = await state();
    check("3b. Space collapses: 6 lines, Show more, focus on the button",
      s.collapsed && s.lines === 6 && s.button?.expanded === "false" && s.focus === "button", `${s.lines} lines, focus on ${s.focus}`);

    // 4 starts with nothing focused, so it tests only the remeasure, not the focus hand-off.
    await page.evaluate("document.activeElement.blur()");
    await resize(BELOW);
    await buttonShown(false);
    s = await state();
    check(`4a. at ${BELOW}px the text fits and the button goes`, !s.cut && !s.button, `${s.lines} lines`);
    await resize(BESIDE);
    await buttonShown(true);
    s = await state();
    check(`4b. back at ${BESIDE}px the button returns`, s.cut && s.lines === 6 && s.button?.text === "Show more", `${s.lines} lines`);

    await focusButton();
    await page.key("Enter");
    await resize(BELOW);
    s = await state();
    check(`5a. expanded, then widened to ${BELOW}px: Show less stays`, s.button?.text === "Show less" && s.focus === "button", `focus on ${s.focus}`);
    await page.key("Enter");
    await buttonShown(false);
    s = await state();
    check('5b. "Show less" with the text fitting: focus moves to the text, not the page',
      s.focus === "text" && s.tabindex === "-1", `focus on ${s.focus}, tabindex ${s.tabindex}`);
    await page.key("Tab");
    s = await state();
    check("5c. Tab moves on to the next stop, and the text leaves the tab order",
      s.focus !== "page" && s.next && s.tabindex === null, `focus on ${s.focus}, tabindex ${s.tabindex}`);

    console.log(failed ? `\n${failed} clamp check(s) failed` : "\nthe clamp works at both widths");
    return failed;
  });
});
