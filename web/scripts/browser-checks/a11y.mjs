// Keyboard and measurement pass: what jsdom can't see. See README.md for how to run it.
//
// Usage: node web/scripts/browser-checks/a11y.mjs [walk|flows|measure|structure|fields|forced|all]
//   walk       Tab through the whole page and back with Shift+Tab, at 1440 and 390px: every stop
//              shows a focus ring (3:1 against what's behind it), is in view and isn't covered
//   flows      keyboard flows at 1440px, checking where focus lands: select a card, Show more,
//              Add job (open, Escape, empty save, duplicate URL), a move with a note and Undo,
//              search and Escape, a stat tile filter and Clear
//   measure    target sizes (24px, WCAG 2.5.8) and text spacing (WCAG 1.4.12) at 1440 and 390px
//   structure  landmarks and headings, from Chrome's accessibility tree
//   fields     form field borders against their real backgrounds (3:1, WCAG 1.4.11)
//   forced     emulated forced colors: the selected card, the selected Closed item and the
//              pressed tile still look different from the rest
// Lines marked << or CHECK are findings; the run ends with their count and exits 1 if any.
// Reported but never counted: targets below 44px (the project's own bar; see BACKLOG.md),
// placeholder contrast, and the structure section (Chrome lists headings in its own node
// order, so a "skips" note there can be a false alarm).
//
// The flows move a job, undo it and try a duplicate add, so start from a fresh copy of
// data/demo.db (see README.md).
import { BASE, SHIFT, fail, guardedSession, run, sleep, withChrome } from "./lib.mjs";

const SECTIONS = ["walk", "flows", "measure", "structure", "fields", "forced"];
const only = process.argv[2] ?? "all";
if (only !== "all" && !SECTIONS.includes(only)) fail(`unknown section ${only}; use one of ${SECTIONS.join(", ")} or all`);
const runs = (section) => only === "all" || only === section;

// Helpers that run in the page (defined again after every load).
const HELPERS = `window.__a = (() => {
  const rgba = (s) => {
    const m = /rgba?\\(([^)]+)\\)/.exec(s);
    if (!m) return null;
    const p = m[1].split(/[\\s,\\/]+/).filter(Boolean).map(Number);
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const lum = ({ r, g, b }) => {
    const c = [r, g, b].map((v) => v / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const ratio = (x, y) => {
    const [h, l] = [lum(x), lum(y)].sort((p, q) => q - p);
    return Math.round(((h + 0.05) / (l + 0.05)) * 100) / 100;
  };
  // The first opaque background at or above el (no alpha blending; the theme's colors are opaque).
  const bgOf = (el) => {
    for (let e = el; e; e = e.parentElement) {
      const c = rgba(getComputedStyle(e).backgroundColor);
      if (c && c.a > 0) return c;
    }
    return { r: 255, g: 255, b: 255, a: 1 };
  };
  // A readable name: aria-label, then the label, then the text, then the placeholder.
  const name = (el) => {
    if (!el || el === document.body || el === document.documentElement) return "(page)";
    const text = el.getAttribute("aria-label") || el.labels?.[0]?.textContent || el.textContent || el.getAttribute("placeholder") || "";
    return el.tagName.toLowerCase() + ' "' + text.replace(/\\s+/g, " ").trim().slice(0, 48) + '"';
  };
  let seq = 0;
  const focus = () => {
    const el = document.activeElement;
    if (!el || el === document.body || el === document.documentElement) return { page: true, name: "(page)" };
    if (!el.dataset.a11yId) el.dataset.a11yId = String(++seq);
    const s = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const x = Math.min(Math.max(r.left + r.width / 2, 0), innerWidth - 1);
    const y = Math.min(Math.max(r.top + r.height / 2, 0), innerHeight - 1);
    const hit = document.elementFromPoint(x, y);
    const ring = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0;
    const ringColor = rgba(s.outlineColor);
    return {
      id: el.dataset.a11yId,
      name: name(el),
      focusVisible: el.matches(":focus-visible"),
      ring: ring ? s.outlineWidth + " " + s.outlineStyle : "none",
      ringContrast: ring && ringColor ? ratio(ringColor, bgOf(el.parentElement ?? el)) : null,
      inView: r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth,
      coveredBy: hit && hit !== el && !el.contains(hit) ? name(hit) : null,
    };
  };
  const domOrder = () => [...document.querySelectorAll("[data-a11y-id]")].map((el) => el.dataset.a11yId);
  const tabbable = () =>
    [...document.querySelectorAll('button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])')]
      .filter((el) => el.checkVisibility()).length;
  return { rgba, ratio, bgOf, name, focus, domOrder, tabbable };
})(); true`;

const TARGETS = `[...document.querySelectorAll("button, a[href], input, select, textarea, summary")]
  .filter((el) => el.checkVisibility())
  .map((el) => {
    const r = el.getBoundingClientRect();
    return { name: window.__a.name(el), w: Math.round(r.width), h: Math.round(r.height), inText: el.tagName === "A" && !!el.closest("p, li, dd") };
  })`;

// WCAG 1.4.12's test values, set through the CSSOM (the page's CSP blocks injected <style>).
const SPACING = `(() => {
  for (const el of document.querySelectorAll("body *")) {
    el.style.setProperty("line-height", "1.5", "important");
    el.style.setProperty("letter-spacing", "0.12em", "important");
    el.style.setProperty("word-spacing", "0.16em", "important");
    if (el.tagName === "P") el.style.setProperty("margin-bottom", "2em", "important");
  }
  return true;
})()`;

// Boxes that clip or scroll their content; the deliberate clamps and truncations are marked.
const CLIPPED = `(() => {
  const intended = ["job-card__company", "job-card__title", "clamped--collapsed", "closed-item__company", "closed-item__title", "visually-hidden"];
  const doc = document.documentElement;
  const clipped = [...document.querySelectorAll("body *")]
    .filter((el) => {
      if (el.matches("input, select, textarea")) return false;
      const s = getComputedStyle(el);
      return (s.overflowX !== "visible" || s.overflowY !== "visible") && el.clientWidth > 0 &&
        (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1);
    })
    .map((el) => ({
      name: window.__a.name(el),
      dims: el.scrollWidth + "x" + el.scrollHeight + " in " + el.clientWidth + "x" + el.clientHeight,
      intended: typeof el.className === "string" && intended.some((c) => el.className.includes(c)),
    }));
  return { page: doc.scrollWidth - doc.clientWidth, clipped };
})()`;

const FIELDS = `[...document.querySelectorAll("input, select, textarea")]
  .filter((el) => el.checkVisibility())
  .map((el) => {
    const a = window.__a;
    const s = getComputedStyle(el);
    const border = a.rgba(s.borderTopColor);
    const own = a.rgba(s.backgroundColor);
    const fill = own && own.a > 0 ? own : null;
    const outside = a.bgOf(el.parentElement);
    const placeholder = a.rgba(getComputedStyle(el, "::placeholder").color);
    return {
      name: a.name(el),
      borderVsOutside: border ? a.ratio(border, outside) : null,
      borderVsFill: border && fill ? a.ratio(border, fill) : null,
      fillVsOutside: fill ? a.ratio(fill, outside) : null,
      placeholder: el.placeholder && placeholder ? a.ratio(placeholder, fill ?? outside) : null,
    };
  })`;

await run(async () => {
  await guardedSession();
  const jobs = await (await fetch(`${BASE}/api/jobs`)).json();
  const existingUrl = jobs.find((job) => job.url)?.url ?? null; // for the duplicate-URL flow

  return withChrome(async (page) => {
    const { send, evaluate, waitFor, key, type } = page;
    let flagged = 0;

    const load = async (width) => { await page.load(width); await evaluate(HELPERS); };
    const active = () => evaluate("window.__a.focus()");
    const focusName = async () => (await active()).name;
    const is = (test) => evaluate(`(() => { const el = document.activeElement; return !!(el && (${test})); })()`);
    const tabTo = async (test, max = 120) => {
      for (let i = 0; i < max; i++) { await key("Tab"); if (await is(test)) return true; }
      return false;
    };
    // Click a card (an index, or a JS test about `card`) and wait for its panel.
    const selectCard = async (pick) => {
      const finder = typeof pick === "number" ? `cards[${pick}]` : `cards.find((card) => ${pick})`;
      const company = await evaluate(`(() => {
        const cards = [...document.querySelectorAll(".job-card")];
        const card = ${finder};
        if (!card) return null;
        card.click();
        return card.querySelector(".job-card__company")?.textContent ?? "";
      })()`);
      if (company === null) return false;
      await waitFor(`document.querySelector("#panel-company")?.textContent === ${JSON.stringify(company)}`, "the panel");
      await sleep(150);
      return true;
    };
    const FIRST_COLUMN = `card.closest("section.column") === document.querySelector("section.column")`; // Found

    // A job whose description or notes is long enough for Show more (the richest panel).
    await load(1440);
    let cardIndex = 0;
    const cardCount = await evaluate(`document.querySelectorAll(".job-card").length`);
    for (let i = 0; i < cardCount; i++) {
      await selectCard(i);
      if (await evaluate(`!!document.querySelector(".clamped__toggle")`)) { cardIndex = i; break; }
      if (i === cardCount - 1) console.log("note: no job has a Show more button; using the first card (clamp.mjs covers Show more)");
    }

    // Tab walk: the whole cycle forwards, then Shift+Tab back, with a job selected.
    for (const width of runs("walk") ? [1440, 390] : []) {
      await load(width);
      await selectCard(cardIndex);
      const stops = [];
      const seen = new Set();
      for (let i = 0; i < 250; i++) {
        await key("Tab");
        const f = await active();
        if (f.page) continue;
        if (seen.has(f.id)) break; // back to a stop already seen: the cycle is complete
        seen.add(f.id);
        stops.push(f);
      }
      const again = (await active()).id;
      const at = stops.findIndex((s) => s.id === again);
      const back = [];
      for (let i = 0; back.length < stops.length && i < 250; i++) {
        await key("Tab", SHIFT);
        const f = await active();
        if (!f.page) back.push(f.id);
      }
      const expected = stops.map((_, i) => stops[(((at - 1 - i) % stops.length) + stops.length) % stops.length].id);
      const order = await evaluate("window.__a.domOrder()");
      const start = Math.max(0, stops.findIndex((s) => s.id === order[0]));
      const forward = [...stops.slice(start), ...stops.slice(0, start)];
      const outOfOrder = forward.filter((s, i) => order[i] !== s.id).map((s) => s.name);
      const retraces = back.every((id, i) => id === expected[i]);
      if (!retraces) flagged++;
      if (outOfOrder.length) flagged++;
      const tabbable = await evaluate("window.__a.tabbable()");
      console.log(`\n== Tab walk at ${width}px, a job selected: ${forward.length} stops, ${tabbable} tabbable elements on the page`);
      console.log(`   Shift+Tab ${retraces ? "retraces it exactly" : "<< DIFFERS from the reverse"}; ` +
        (outOfOrder.length ? `<< out of DOM order: ${outOfOrder.slice(0, 5).join(", ")}` : "follows DOM order"));
      forward.forEach((s, i) => {
        const flags = [
          !s.focusVisible && "not :focus-visible",
          s.ring === "none" && "NO RING",
          s.ringContrast !== null && s.ringContrast < 3 && `ring only ${s.ringContrast}:1`,
          !s.inView && "OUT OF VIEW",
          s.coveredBy && `covered by ${s.coveredBy}`,
        ].filter(Boolean);
        flagged += flags.length;
        console.log(`${String(i + 1).padStart(4)}  ${s.name.slice(0, 58).padEnd(58)} ${s.ring} ${s.ringContrast ?? "-"}:1  ${flags.length ? "<< " + flags.join("; ") : "ok"}`);
      });
    }

    // Flows, checking where focus lands.
    if (runs("flows")) {
      console.log("\n== Flows at 1440px");
      const step = async (what, ok) => {
        if (!ok) flagged++;
        console.log(`  ${ok ? "ok   " : "CHECK"}  ${what.padEnd(60)} focus: ${await focusName()}`);
      };

      await load(1440);
      await tabTo(`el.classList.contains("job-card")`);
      await key("Enter");
      await waitFor(`!!document.querySelector("#panel-company")`, "the panel");
      await step("Enter on the first card selects it", await is(`el.getAttribute("aria-pressed") === "true"`));

      await load(1440);
      await selectCard(cardIndex);
      if (await tabTo(`el.classList.contains("clamped__toggle")`)) {
        await key("Enter");
        await step("Enter on Show more expands it, focus stays", await is(`el.classList.contains("clamped__toggle") && el.getAttribute("aria-expanded") === "true"`));
        await key("Space");
        await step("Space on Show less collapses it, focus stays", await is(`el.classList.contains("clamped__toggle") && el.getAttribute("aria-expanded") === "false"`));
      } else console.log("  skip   no Show more button reachable");

      await load(1440);
      await tabTo(`el.classList.contains("header__add")`);
      await key("Enter");
      await sleep(200);
      await step("Enter on Add job opens the form at Company", await is(`el.id.endsWith("-company")`));
      await key("Escape");
      await sleep(200);
      await step("Escape closes it, focus back on Add job", await is(`el.classList.contains("header__add")`));
      await key("Enter");
      await sleep(200);
      await tabTo(`el.type === "submit"`);
      await key("Enter");
      await sleep(200);
      await step("Save with nothing filled in: focus on the invalid Company", await is(`el.id.endsWith("-company") && el.getAttribute("aria-invalid") === "true"`));
      if (existingUrl) {
        await type("Duplicate Check Co");
        await key("Tab");
        await type("Tester");
        await key("Tab");
        await type(existingUrl);
        await key("Enter");
        await waitFor(`!!document.querySelector(".add-form__alert")`, "the duplicate alert").catch(() => {});
        await step("A URL that's already saved: focus on the URL field", await is(`el.id.endsWith("-url") && el.getAttribute("aria-invalid") === "true"`));
        await key("Tab");
        await step("Tab from the URL field reaches the alert's button", await is(`!!el.closest(".add-form__alert")`));
        await key("Enter");
        await sleep(400);
        await step("Enter on it shows the saved job, focus on its heading", await is(`el.id === "panel-company"`));
      } else console.log("  skip   no job has a URL for the duplicate flow");

      await load(1440);
      if ((await selectCard(FIRST_COLUMN)) && (await tabTo(`el.classList.contains("moves__note")`))) {
        await type("a11y check");
        await key("Tab");
        await step("Tab from the note reaches the first move", await is(`el.classList.contains("move-button")`));
        await key("Enter");
        await waitFor(`document.querySelector(".moves__live")?.textContent.includes("Moved to")`, "the moved message").catch(() => {});
        await step("Enter moves the job, focus on 'Next moves'", await is(`el.tagName === "H3" && el.textContent.trim() === "Next moves"`));
        await tabTo(`el.classList.contains("undo-button")`, 40);
        await key("Enter");
        await waitFor(`document.querySelector(".moves__live")?.textContent.includes("Undone")`, "the undone message").catch(() => {});
        await step("Undo puts it back, focus on 'Next moves'", await is(`el.tagName === "H3" && el.textContent.trim() === "Next moves"`));
      } else console.log("  skip   no job in Found with a note field");

      await load(1440);
      await tabTo(`el.id === "search"`);
      await type("zzzz");
      await sleep(200);
      await step("Typing in search filters the board to nothing", await evaluate(`document.querySelectorAll(".job-card").length === 0`));
      await key("Escape");
      await sleep(200);
      await step("Escape clears the search, focus stays", await is(`el.id === "search" && el.value === ""`));
      await tabTo(`!!el.closest(".stat-tiles")`);
      await key("Enter");
      await waitFor(`!!document.querySelector('.stat-tiles [aria-pressed="true"]')`, "a pressed tile").catch(() => {});
      await step("Enter on a tile filters, focus stays on the tile", await is(`!!el.closest(".stat-tiles") && el.getAttribute("aria-pressed") === "true"`));
      const clearReached = await tabTo(`el.tagName === "BUTTON" && !!el.closest(".filter-bar")`, 40);
      await step("Tab reaches the filter bar's Clear button", clearReached);
      if (clearReached) {
        await key("Enter");
        await sleep(300);
        await step("Clear: no tile pressed, focus on search",
          (await is(`el.id === "search"`)) && (await evaluate(`!document.querySelector('.stat-tiles [aria-pressed="true"]')`)));
      }
    }

    // Measurements: target sizes in two states, then text spacing.
    for (const width of runs("measure") ? [1440, 390] : []) {
      console.log(`\n== Measurements at ${width}px`);
      for (const state of ["a job selected", "Add job form with More details open"]) {
        await load(width);
        if (state === "a job selected") await selectCard(cardIndex);
        else {
          await evaluate(`document.querySelector(".header__add").click(); true`);
          await sleep(200);
          await evaluate(`document.querySelector(".add-form__details summary")?.click(); true`);
          await sleep(200);
        }
        const targets = await evaluate(TARGETS);
        const below = (limit) =>
          [...new Map(targets.filter((t) => !t.inText && Math.min(t.w, t.h) < limit).map((t) => [`${t.name} ${t.w}x${t.h}`, t])).keys()];
        const tooSmall = below(24);
        flagged += tooSmall.length;
        console.log(`  target sizes, ${state} (${targets.length} controls):`);
        console.log(`    below 24px (WCAG 2.5.8): ${tooSmall.length ? "<< " + tooSmall.join(", ") : "none"}`);
        console.log(`    below 44px (--touch-target, not counted): ${below(44).join(", ") || "none"}`);
        console.log(`    links in running text (exempt): ${targets.filter((t) => t.inText).map((t) => `${t.name} ${t.w}x${t.h}`).join(", ") || "none"}`);
      }
      await load(width);
      await selectCard(cardIndex);
      await evaluate(SPACING);
      await sleep(300);
      const spaced = await evaluate(CLIPPED);
      if (spaced.page > 0) flagged++;
      console.log(`  text spacing (WCAG 1.4.12), a job selected: page overflow ${spaced.page}px${spaced.page > 0 ? "  << the page scrolls sideways" : ""}`);
      for (const c of spaced.clipped) {
        if (!c.intended) flagged++;
        console.log(`    ${c.intended ? "(intended)" : "CHECK     "} ${c.name} ${c.dims}`);
      }
    }

    // Landmarks and headings, from the accessibility tree (report only).
    if (runs("structure")) {
      await load(1440);
      await selectCard(cardIndex);
      const { nodes } = await send("Accessibility.getFullAXTree");
      const LANDMARKS = ["banner", "main", "complementary", "region", "navigation", "contentinfo", "search", "form"];
      const landmarks = [];
      const headings = [];
      for (const n of nodes) {
        if (n.ignored) continue;
        const role = n.role?.value;
        const label = n.name?.value ?? "";
        if (LANDMARKS.includes(role)) landmarks.push(`${role} ${label ? `"${label.slice(0, 40)}"` : "(no name)"}`);
        if (role === "heading") headings.push({ level: n.properties?.find((p) => p.name === "level")?.value?.value, name: label.slice(0, 40) });
      }
      console.log("\n== Landmarks and headings at 1440px, a job selected (report only, not counted)");
      console.log(`  landmarks: ${landmarks.join(", ")}`);
      console.log(`  an <aside> inside <main>: ${await evaluate(`!!document.querySelector("main aside")`)}`);
      console.log(`  h1 count: ${headings.filter((h) => h.level === 1).length}`);
      let previous = 0;
      for (const h of headings) {
        console.log(`  ${"  ".repeat(Math.max(0, h.level - 1))}h${h.level} "${h.name}"${h.level > previous + 1 ? `  (skips from h${previous})` : ""}`);
        previous = h.level;
      }
    }

    // Field borders and placeholders against their real backgrounds.
    if (runs("fields")) {
      await load(1440);
      await evaluate(`document.querySelector(".header__add").click(); true`);
      await sleep(200);
      await evaluate(`document.querySelector(".add-form__details summary")?.click(); true`);
      await sleep(200);
      const formFields = await evaluate(FIELDS);
      await load(1440);
      await selectCard(FIRST_COLUMN);
      const panelFields = await evaluate(FIELDS);
      console.log("\n== Field contrast at 1440px (WCAG 1.4.11 asks 3:1 for the edge that shows the field)");
      const fieldRows = new Map([...formFields, ...panelFields].map((f) => [f.name, f]));
      for (const f of fieldRows.values()) {
        const weak = [f.borderVsOutside, f.borderVsFill].some((r) => r !== null && r < 3);
        if (weak) flagged++;
        console.log(`  ${f.name.slice(0, 44).padEnd(44)} border ${f.borderVsOutside}:1 vs outside, ${f.borderVsFill ?? "-"}:1 vs fill; ` +
          `fill ${f.fillVsOutside ?? "-"}:1 vs outside; placeholder ${f.placeholder ?? "-"}:1${weak ? "  << border under 3:1" : ""}`);
      }
    }

    // Forced colors (emulated): does selection still show, and does the focus ring survive?
    if (runs("forced")) console.log("\n== Forced colors (emulated) at 1440px");
    for (const mode of runs("forced") ? ["none", "active"] : []) {
      await send("Emulation.setEmulatedMedia", { features: [{ name: "forced-colors", value: mode }] });
      await load(1440);
      await selectCard(cardIndex);
      const look = await evaluate(`(() => {
        const style = (el) => { const c = getComputedStyle(el); return c.borderColor + " / " + c.backgroundColor; };
        return {
          selected: style(document.querySelector('.job-card[aria-pressed="true"]')),
          other: style(document.querySelector('.job-card:not([aria-pressed="true"])')),
        };
      })()`);
      await tabTo(`el.classList.contains("job-card")`);
      const ring = await evaluate(`(() => { const c = getComputedStyle(document.activeElement); return c.outlineStyle + " " + c.outlineWidth + " " + c.outlineColor; })()`);
      // A selected Closed item, against an unselected one.
      const closedCompany = await evaluate(`(() => {
        const item = document.querySelector(".closed-item");
        if (!item) return null;
        item.click();
        return item.querySelector(".closed-item__company")?.textContent ?? "";
      })()`);
      let closed = null;
      if (closedCompany !== null) {
        await waitFor(`document.querySelector("#panel-company")?.textContent === ${JSON.stringify(closedCompany)}`, "the Closed item's panel");
        closed = await evaluate(`(() => {
          const style = (el) => { const c = getComputedStyle(el); return c.borderColor + " / " + c.backgroundColor; };
          return {
            selected: style(document.querySelector('.closed-item[aria-pressed="true"]')),
            other: style(document.querySelector('.closed-item:not([aria-pressed="true"])')),
          };
        })()`);
      }
      // A pressed stat tile, against an unpressed one, and whether its check icon is painted.
      await evaluate(`document.querySelector('.stat-tile:not([aria-disabled="true"])').click(); true`);
      await waitFor(`!!document.querySelector('.stat-tile[aria-pressed="true"]')`, "a pressed tile");
      const tile = await evaluate(`(() => {
        const a = window.__a;
        const style = (el) => { const c = getComputedStyle(el); return c.borderColor + " / " + c.backgroundColor; };
        const pressed = document.querySelector('.stat-tile[aria-pressed="true"]');
        const icon = pressed.querySelector("svg");
        const shape = icon?.querySelector("path, polyline, line, circle, rect");
        if (!icon || !shape) return { pressed: style(pressed), other: style(document.querySelector('.stat-tile:not([aria-pressed="true"])')), icon: "none" };
        const r = icon.getBoundingClientRect();
        const s = getComputedStyle(shape);
        const ink = s.stroke !== "none" ? s.stroke : s.fill;
        const inkColor = a.rgba(ink);
        return {
          pressed: style(pressed),
          other: style(document.querySelector('.stat-tile:not([aria-pressed="true"])')),
          icon: Math.round(r.width) + "x" + Math.round(r.height) + ", " + shape.tagName + " stroke " + s.stroke + ", fill " + s.fill +
            ", contrast " + (inkColor ? a.ratio(inkColor, a.bgOf(pressed)) : "?") + ":1",
        };
      })()`);
      const differs = (x, y) => {
        if (x === y) flagged++;
        return x !== y ? "differs: true" : "<< differs: false";
      };
      console.log(`  forced-colors ${mode}:`);
      console.log(`    selected card         ${look.selected}; other card ${look.other}; ${differs(look.selected, look.other)}; focus ring ${ring}`);
      console.log(`    selected Closed item  ${closed ? `${closed.selected}; other ${closed.other}; ${differs(closed.selected, closed.other)}` : "no Closed item in the data"}`);
      console.log(`    pressed tile          ${tile.pressed}; other tile ${tile.other}; ${differs(tile.pressed, tile.other)}; check icon ${tile.icon}`);
    }
    await send("Emulation.setEmulatedMedia", { features: [] });

    console.log(flagged ? `\n${flagged} flagged (the lines marked << or CHECK)` : "\n0 flagged");
    return flagged;
  });
});
