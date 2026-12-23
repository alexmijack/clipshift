// Accessibility check (axe-core, WCAG 2.1 A/AA + best practices) of the screens and dialogs, both
// themes, plus the 1.2.41 delete flow end to end (select a clip -> delete -> undo toast -> back).
// Same server as layout-check.mjs (python frontend/scripts/layout-fixture.py <dir>, then serve).
//   node scripts/axe-check.mjs http://127.0.0.1:8799 <project-id>
import { apiHeaders } from "./api-token.mjs";
import { boardAction, isolate, setMode as putState, tickAll } from "./fixture-state.mjs";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const req = createRequire(import.meta.url);
let chromium;
try {
  ({ chromium } = req("playwright"));
} catch {
  ({ chromium } = req("@playwright/test"));
}
const AXE = readFileSync(req.resolve("axe-core/axe.min.js"), "utf8");
/** Switch Easy / Pro on the server; a slow CI runner may stall one request: wait longer, try again. */
async function putMode(request, url, mode) {
  for (let i = 1; ; i++) {
    try {
      return await putState(base, H, mode); // 1.2.94: checked: a request the server ignores fails
    } catch (e) {
      if (i >= 3) throw e;
    }
  }
}

const [base, pid] = process.argv.slice(2);
const H = await apiHeaders(base); // 1.2.52: the API token for write requests
const fx = await isolate(base, H, { project: pid }); // 1.2.94: every view sets its mode; all is put back at the end
if (!base || !pid) throw new Error("usage: node axe-check.mjs <base-url> <project-id>");
const P = encodeURIComponent(pid);
const LANG = process.env.AXE_LANG || "tr";

// [name, mode, hash, ready selector, optional action that opens a dialog / state]
const SCREENS = [
  ["library", "pro", "#/", ".pcard-wrap"],
  ["library-delete-dialog", "pro", "#/", ".pcard-wrap", async (page) => {
    await page.locator(".pcard-wrap").first().hover();
    await page.locator(".pcard-del").first().click();
    await page.waitForSelector(".trash-dialog");
  }],
  ["project", "pro", `#/p/${P}`, ".side-tabs"],
  ["project-picking", "pro", `#/p/${P}`, ".side-tabs", async (page) => {
    await page.locator('[data-testid="pick-toggle"]').click();
    await page.waitForSelector(".pick-bar");
    await page.locator(".cand-pick input").nth(1).check();
  }],
  ["project-full-video", "pro", `#/p/${P}`, ".side-tabs", async (page) => {
    await page.locator('[data-testid="full-video"]').click();
    await page.waitForSelector(".full-alts");
  }],
  ["studio-brand", "pro", "#/studio/brand", "#channel-style"],
  ["trash", "pro", "#/trash", ".trash-usage"],
  ["trash-empty-dialog", "pro", "#/trash", ".trash-usage", async (page) => {
    await page.locator(".trash-page .page-head .btn-danger").click();
    await page.waitForSelector('[data-testid="trash-empty-confirm"]');
  }],
  ["settings", "pro", "#/settings", "main"],
  ["easy-home", "easy", "#/", ".ez-create"],
  ["easy-project", "easy", `#/p/${P}`, ".share-grid"],
  // 1.2.90 Swipe to pick: the deck, its title options and the summary (nothing is decided by these views)
  ["easy-swipe-deck", "easy", `#/p/${P}`, ".share-grid", async (page) => {
    await page.request.post(`${base}/api/deck/${P}/again`, { headers: H });
    await boardAction(page, "swipe-open");
    await page.waitForSelector('.swp-card.depth-0');
  }],
  ["easy-swipe-titles", "easy", `#/p/${P}`, ".share-grid", async (page) => {
    await boardAction(page, "swipe-open");
    await page.waitForSelector('.swp-card.depth-0');
    if (await page.locator('[data-testid="swipe-titles-btn"]:not([disabled])').count()) {
      await page.locator('[data-testid="swipe-titles-btn"]').click();
      await page.waitForSelector('[data-testid="swipe-titles"]');
    }
  }],
  // 1.2.68: Upload manually, Free up space, Upload history
  ["manual-upload", "easy", `#/p/${P}`, ".share-grid", async (page) => {
    // 1.2.102: Upload manually is in the card's Edit sheet
    await page.locator('[data-testid="sh-edit-open"]').first().click();
    await page.waitForSelector('[data-testid="clip-edit"]');
    await page.locator('[data-testid="sh-manual"]').first().click();
    await page.waitForSelector(".mu-tabs");
  }],
  // 1.2.102: the card's Edit sheet (title options, slow-motion replay, score, tools) and the board's "More" menu
  ["card-menu", "easy", `#/p/${P}`, ".share-grid", async (page) => {
    await page.locator('[data-testid="sh-edit-open"]').first().click();
    await page.waitForSelector('[data-testid="clip-edit"] [data-live="ready"], [data-testid="clip-edit"] .ces-nofile', { timeout: 20000 });
  }],
  ["board-more", "easy", `#/p/${P}`, ".share-grid", async (page) => {
    if (await page.locator('[data-testid="clip-edit"]').count()) await page.keyboard.press("Escape"); // same URL: no reload
    await page.locator('[data-testid="share-more"]').click();
    await page.waitForSelector(".share-more .sh-more-pop");
  }],
  ["clip-timeline", "easy", `#/p/${P}`, ".share-grid", async (page) => {
    if (await page.locator(".sh-more-pop").count()) await page.keyboard.press("Escape"); // same URL: no reload
    await page.locator('[data-testid="sh-edit-open"]').first().click();
    await page.locator('[data-testid="sh-edit"]').first().click();
    const h = page.locator('[data-testid="ce-handle-end"]');
    await h.waitFor();
    await h.focus();
    await page.keyboard.press("Shift+ArrowRight"); // a moved handle (Save enabled)
  }],
  ["clip-new", "easy", `#/p/${P}`, ".share-grid", async (page) => {
    await boardAction(page, "ce-new");
    await page.waitForSelector('[data-testid="ce-handle-end"]');
  }],
  // 1.2.85: the manual clip's "leave without saving?" question
  ["clip-leave", "easy", `#/p/${P}`, ".share-grid", async (page) => {
    await boardAction(page, "ce-new");
    const h = page.locator('[data-testid="ce-handle-end"]');
    await h.waitFor();
    await h.focus();
    await page.keyboard.press("Shift+ArrowRight");
    await page.locator(".ce-lede").click();
    await page.keyboard.press("Escape");
    await page.waitForSelector('[data-testid="ce-stay"]');
  }],
  // 1.2.109 the long video: its card, the sheet with a cut being looked at, the question at the end of a clip
  ["long-video", "easy", `#/p/${P}`, '[data-testid="long-card"]', async (page) => {
    await page.locator('[data-testid="lv-edit"]').click();
    await page.locator(".lvs-list summary").click();
    await page.locator(".lvs-list .lvs-row").nth(1).click();
    await page.waitForSelector('[data-testid="lvs-restore"]');
  }],
  ["free-space", "pro", `#/p/${P}/share`, ".share-space", async (page) => {
    await page.locator(".share-space .btn").click();
    await page.waitForSelector(".space-list");
  }],
  ["history", "pro", "#/history", ".history-tools"],
  ["easy-history", "easy", "#/history", ".history-tools"],
  // 1.2.75 Uploads stats: the tab, a picked number (details list with links) and a picked bar
  ["history-uploads", "pro", "#/history", ".history-tools", async (page) => {
    await page.locator("#history-tab-stats").click();
    await page.waitForSelector(".ups-tiles");
    await page.locator(".ups-num").nth(2).focus(); // Total: always has posts
    await page.waitForSelector(".ups-item");
  }],
  ["easy-history-uploads", "easy", "#/history", ".history-tools", async (page) => {
    await page.locator("#history-tab-stats").click();
    await page.waitForSelector(".ups-bars");
    await page.locator(".ups-bar").last().hover();
  }],
  ["easy-trash", "easy", "#/trash", ".trash-usage"],
  // 1.2.66 Share clips: the board, a selection, the platform step and the summary
  ["share", "pro", `#/p/${P}/share`, ".share-grid"],
  ["share-selected", "easy", `#/p/${P}/share`, ".share-grid", async (page) => {
    await tickAll(page); // Select all
    await page.waitForSelector(".sh-card.is-selected");
  }],
  // 1.2.79 the calm share sheet: compose (with More options open) and the 10-second undo countdown
  ["share-sheet", "pro", `#/p/${P}/share`, ".share-grid", async (page) => {
    await tickAll(page);
    await page.locator(".share-go").click();
    await page.waitForSelector(".shs-tiles");
    await page.locator(".shs-more-btn").click();
    await page.waitForSelector(".shs-more");
  }],
  ["easy-share-sheet", "easy", `#/p/${P}/share`, ".share-grid", async (page) => {
    // 1.2.102: one clip's share sheet opens from its Edit sheet ("Share only this clip")
    await page.locator('.sh-card:has([data-testid="sh-tick"]) [data-testid="sh-edit-open"]').first().click();
    await page.locator('[data-testid="ces-share"]').click();
    await page.waitForSelector(".shs-tiles");
  }],
  // 1.2.58 Updates page: the list, a search with no match, an older version opened
  ["updates", "pro", "#/updates", ".updates-item", async (page) => {
    await page.locator(".updates-item summary").nth(2).click();
  }],
  ["easy-updates", "easy", "#/updates", ".updates-item"],
  // 1.2.72 Photo slideshow
  ["slideshows", "pro", "#/slideshow", ".ss-recent"],
  ["slideshow", "easy", "#/slideshow/slideshow_layout-check-0001", ".ss-grid"],
  // 1.2.118: one photo chosen + all the other settings, and the business
  ["slideshow-picked", "easy", "#/slideshow/slideshow_layout-check-0001", ".ss-grid", async (page) => {
    await page.locator('[data-testid="sl-more"] summary').first().click();
    await page.locator('[data-testid="sl-pick"]').nth(2).click();
    await page.waitForSelector('[data-testid="sl-picked"]');
  }],
  ["slideshow-business", "easy", "#/slideshow/slideshow_layout-check-0001", ".ss-grid", async (page) => {
    await page.locator('[data-testid="sl-biz-open"]').click();
    await page.waitForSelector('[data-testid="sl-biz"]');
  }],
  ["slideshow-share", "easy", "#/slideshow/slideshow_layout-check-0002", '[data-testid="sl-share"]'],
];

// AXE_SCREENS=share-sheet,settings: only those screens (local use; CI checks all of them)
if (process.env.AXE_SCREENS) {
  const want = new Set(process.env.AXE_SCREENS.split(","));
  SCREENS.splice(0, SCREENS.length, ...SCREENS.filter((s) => want.has(s[0])));
}
const browser = await chromium.launch(process.env.AXE_CHANNEL ? { channel: process.env.AXE_CHANNEL } : {});
const failures = [];
// 1.2.69: every Personalization preset, light and dark (AXE_PRESETS=classic for one)
const PRESETS = process.env.AXE_PRESETS ? process.env.AXE_PRESETS.split(",") : ["classic", "ocean", "contrast"];
for (const preset of PRESETS)
for (const theme of ["dark", "light"]) {
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, bypassCSP: true }); // axe is injected as an inline script (1.2.52 CSP)
  await ctx.addInitScript(([l, t, pr]) => {
    localStorage.setItem("cf-lang", l);
    localStorage.setItem("cf-lang-set", "1");
    localStorage.setItem("cf-theme", t);
    localStorage.setItem("sc-personal", JSON.stringify({ p: { v: 1, preset: pr, mode: t, accent: null, titlebar: false, autofix: true, colors: { dark: {}, light: {} }, at: 0 } }));
    localStorage.setItem("sc-motion", "off");
    sessionStorage.setItem("sc-splash-shown", "1");
  }, [LANG, theme, preset]);
  const page = await ctx.newPage();
  let mode = null;
  for (const [name, m, hash, ready, act] of SCREENS) {
    if (m !== mode) {
      await putMode(page.request, `${base}/api/easy/settings`, m);
      await page.goto("about:blank");
      mode = m;
    }
    await page.goto(`${base}/${hash}`, { waitUntil: "load" });
    await page.waitForSelector(ready, { timeout: 20000 });
    await page.waitForTimeout(600);
    for (let k = 0; k < 3 && (await page.locator(".modal-backdrop, .swp").count()); k++) {
      // 1.2.90: the swipe deck (not a modal-backdrop) stays open when the next view has the same URL
      // 1.2.85: closing the clip editor with an unsaved range asks first: leave
      if (await page.locator('[data-testid="ce-leave"]').count()) await page.locator('[data-testid="ce-leave"]').click();
      else await page.keyboard.press("Escape");
    }
    if (act) await act(page);
    await page.waitForTimeout(300);
    await page.addScriptTag({ content: AXE });
    const res = await page.evaluate(async () => {
      // eslint-disable-next-line no-undef
      const r = await axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] } });
      return r.violations.map((v) => ({ id: v.id, impact: v.impact, n: v.nodes.length, target: v.nodes.slice(0, 3).map((x) => x.target.join(" ")), why: v.nodes[0]?.failureSummary?.slice(0, 300) }));
    });
    // region / landmark rules: toasts and dialogs live outside <main> by design (checked in 1.2.6 too)
    const bad = res.filter((v) => !["region"].includes(v.id));
    if (bad.length) failures.push({ screen: `${name} ${preset} ${theme}`, bad });
    process.stdout.write(bad.length ? "x" : ".");
  }
  await ctx.close();
}

// ---- the delete flow: pick a clip, delete it, undo from the toast
{
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, bypassCSP: true }); // axe is injected as an inline script (1.2.52 CSP)
  await ctx.addInitScript((l) => {
    localStorage.setItem("cf-lang", l);
    localStorage.setItem("cf-lang-set", "1");
    sessionStorage.setItem("sc-splash-shown", "1");
  }, LANG);
  const page = await ctx.newPage();
  await putMode(page.request, `${base}/api/easy/settings`, "pro");
  await page.goto(`${base}/#/p/${P}`, { waitUntil: "load" });
  await page.waitForSelector(".side-tabs", { timeout: 20000 });
  for (let k = 0; k < 3 && (await page.locator(".modal-backdrop").count()); k++) await page.keyboard.press("Escape");
  const before = await page.locator("[data-cand]").count();
  const last = await page.locator("[data-cand]").last().getAttribute("data-cand");
  await page.locator(`[data-cand="${last}"] .cand-accept .icon-btn`).click();
  await page.waitForSelector('[data-testid="trash-confirm"]:not([disabled])');
  await page.locator('[data-testid="trash-confirm"]').click();
  await page.waitForFunction((n) => document.querySelectorAll("[data-cand]").length === n - 1, before, { timeout: 10000 });
  const trash = await (await page.request.get(`${base}/api/trash`)).json();
  if (!trash.items.some((i) => i.clip_ids.includes(last))) failures.push({ screen: "flow", bad: ["deleted clip not in the trash"] });
  await page.locator(".toast .btn").last().click(); // Undo
  await page.waitForFunction((n) => document.querySelectorAll("[data-cand]").length === n, before, { timeout: 10000 }).catch(() => {
    failures.push({ screen: "flow", bad: ["undo did not bring the clip back"] });
  });
  process.stdout.write(".");
  await ctx.close();
}
await browser.close();
console.log("");
if (failures.length) {
  for (const f of failures) console.log(f.screen, JSON.stringify(f.bad, null, 1));
  console.log(`AXE PROBLEMS on ${failures.length} views`);
  await fx.done(1);
}
console.log(`Axe OK: ${SCREENS.length * 2 * PRESETS.length} views (${LANG}, dark/light, presets ${PRESETS.join("/")}) + the delete / undo flow.`);
await fx.done(0);
