// 1.2.85: the manual clip editor, clicked through in a real browser (Easy mode, 1280x800, light and dark).
//   node frontend/scripts/manual-clip-check.mjs <app-url> <project-id> [screenshot-dir]
// Checks: the "Manual clip" button above the cards opens the editor without overlaps or sideways
// scroll; the full video plays (Space); arrows move the playhead 1 s, Shift+arrows one frame; I / O and
// "Start here / End here" set the range from the playhead; typed times work and a bad one is refused;
// the handles stop at 5 s (and at 3:00 when the video is long enough) with a short note; the other
// clips are drawn and an overlap is told; Esc with an unsaved range asks first; Save with "I'll write it
// myself" opens the texts step, where an over-long title is told (never cut); the card gets the
// "Manual" badge. Fails on any page error.
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { apiHeaders } from "./api-token.mjs";
import { boardAction, isolate } from "./fixture-state.mjs";

const req = createRequire(import.meta.url);
const { chromium } = req("playwright");
const [base, pid, shotsArg] = process.argv.slice(2);
if (!base || !pid) {
  console.error("usage: node scripts/manual-clip-check.mjs <app-url> <project-id> [screenshot-dir]");
  process.exit(2);
}
const shots = shotsArg || null;
if (shots) mkdirSync(shots, { recursive: true });
const H = await apiHeaders(base);
const P = encodeURIComponent(pid);
const say = (m) => console.log(`[manual-clip] ${m}`);
const failures = [];
const check = (ok, what) => {
  if (!ok) failures.push(what);
  say(`${ok ? "ok  " : "FAIL"} ${what}`);
};

const channel = process.env.LAYOUT_CHANNEL || (process.platform === "win32" ? "msedge" : undefined);
const browser = await chromium.launch({ ...(channel ? { channel } : {}), headless: true });
// 1.2.94: Easy mode, checked (it sent "ui_mode" before, which the server ignores: the check then ran in
// whatever mode the previous check left); the clips it makes and its edits are removed at the end
const fx = await isolate(base, H, { mode: "easy", project: pid });

for (const theme of ["light", "dark"]) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  await ctx.addInitScript((t) => {
    localStorage.setItem("cf-lang", "tr");
    localStorage.setItem("cf-lang-set", "1");
    localStorage.setItem("cf-theme", t);
    localStorage.setItem("sc-motion", "off");
    sessionStorage.setItem("sc-splash-shown", "1");
  }, theme);
  const page = await ctx.newPage();
  // slow text saves (0.6 s): an answer that arrives after you typed on must never bring back the old text
  // (CI 1.2.85: the long title's late answer replaced the new title in the field, and Done saved it)
  await page.route("**/api/publish/**", async (route) => {
    if (route.request().method() === "PUT") await new Promise((r) => setTimeout(r, 600));
    await route.continue();
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && !/favicon|ERR_ABORTED|net::|404/.test(m.text()) && errors.push(m.text()));
  const shot = async (name) => shots && page.screenshot({ path: `${shots}/manual-${theme}-${name}.png` });
  const text = async (sel) => ((await page.locator(sel).first().textContent()) ?? "").trim();
  // a value read right after a key press may be one frame early: wait a moment for it to settle
  const val = async (sel) => {
    await page.waitForTimeout(120);
    return page.locator(sel).inputValue();
  };
  const vt = () => page.evaluate(() => document.querySelector(".ce-src")?.currentTime ?? -1);
  say(`--- ${theme} theme, 1280x800`);

  await page.goto(`${base}/#/p/${P}`, { waitUntil: "load" });
  await page.waitForSelector(".share-grid", { timeout: 30000 });
  // 1.2.102: "Make a clip yourself" is in the board's "More" menu, above the clip cards
  const more = page.locator('[data-testid="share-more"]').first();
  const gridTop = (await page.locator(".share-grid").boundingBox())?.y ?? 0;
  const btnBox = await more.boundingBox();
  check(!!btnBox && btnBox.y < gridTop, '"More" (with "Manual clip") sits above the clip cards');
  await boardAction(page, "ce-new");
  await page.waitForSelector('[data-testid="ce-handle-end"]', { timeout: 20000 });
  await page.waitForFunction(() => (document.querySelector(".ce-src")?.readyState ?? 0) >= 1, null, { timeout: 30000 });
  const duration = await page.evaluate(async (id) => (await (await fetch(`/api/projects/${id}`)).json()).duration, P);
  await shot("open");

  // layout: nothing overlaps, no sideways scroll, the dialog fits the 13" screen
  const lay = await page.evaluate(() => {
    const r = (s) => document.querySelector(s)?.getBoundingClientRect();
    const a = r(".ce-phone");
    const b = r(".ce-side");
    const m = r(".modal-wide") ?? r(".modal");
    const overlap = a && b && !(a.right <= b.left + 1 || b.right <= a.left + 1 || a.bottom <= b.top + 1 || b.bottom <= a.top + 1);
    return { overlap: !!overlap, sideways: document.documentElement.scrollWidth > innerWidth + 1, modalW: m ? m.width : 0, inView: m ? m.left >= 0 && m.right <= innerWidth : false };
  });
  check(!lay.overlap, "the 9:16 preview and the side panel don't overlap");
  check(!lay.sideways && lay.inView, "no sideways scroll; the dialog fits 1280 px");

  // keys: arrows 1 s, Shift+arrow one frame, Space plays / pauses
  await page.locator(".ce-lede").click();
  for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
  check(Math.abs((await vt()) - 3) < 0.05, `→ ×3 moves the playhead to 3 s (${(await vt()).toFixed(3)})`);
  await page.keyboard.press("Shift+ArrowRight");
  const fr = (await vt()) - 3;
  check(fr > 0.02 && fr < 0.05, `Shift+→ moves one frame (${fr.toFixed(4)} s)`);
  await page.keyboard.press("Shift+ArrowLeft");
  check(Math.abs((await vt()) - 3) < 0.01, "Shift+← moves one frame back");
  await page.keyboard.press("i");
  check((await val('[data-testid="ce-start"]')) === "0:03.0", `I sets the start at the playhead (${await val('[data-testid="ce-start"]')})`);
  for (let i = 0; i < 10; i++) await page.keyboard.press("ArrowRight");
  await page.keyboard.press("o");
  check((await val('[data-testid="ce-end"]')) === "0:13.0", `O sets the end at the playhead (${await val('[data-testid="ce-end"]')})`);
  check((await text('[data-testid="ce-length"]')) === "0:10", `the length shows live (${await text('[data-testid="ce-length"]')})`);
  await page.keyboard.press(" ");
  await page.waitForTimeout(700);
  const playing = await page.evaluate(() => !document.querySelector(".ce-src").paused);
  await page.keyboard.press(" ");
  const paused = await page.evaluate(() => document.querySelector(".ce-src").paused);
  check(playing && paused, "Space plays and pauses the full video");

  // "Start here / End here" from the playhead
  await page.locator(".ce-lede").click();
  await page.evaluate(() => {
    document.querySelector(".ce-src").currentTime = 6;
  });
  await page.waitForTimeout(200);
  await page.locator('[data-testid="ce-here-start"]').click();
  check((await val('[data-testid="ce-start"]')) === "0:06.0", "Start here takes the playhead");
  await page.evaluate(() => {
    document.querySelector(".ce-src").currentTime = 16;
  });
  await page.waitForTimeout(200);
  await page.locator('[data-testid="ce-here-end"]').click();
  check((await val('[data-testid="ce-end"]')) === "0:16.0", "End here takes the playhead");

  // typed times; the 5 s minimum stops it with a note; a bad time is refused
  await page.locator('[data-testid="ce-end"]').fill("0:08");
  await page.keyboard.press("Enter");
  check((await val('[data-testid="ce-end"]')) === "0:11.0", `a typed end too close stops at 5 s (${await val('[data-testid="ce-end"]')})`);
  check((await page.locator('[data-testid="ce-note"]').getAttribute("data-kind")) === "min", "the 5 s note shows");
  await page.locator('[data-testid="ce-start"]').fill("abc");
  await page.keyboard.press("Enter");
  check((await page.locator('[data-testid="ce-note"]').getAttribute("data-kind")) === "typed" && (await val('[data-testid="ce-start"]')) === "0:06.0", "a bad typed time is refused with a note");
  check(!(await page.locator('[data-testid="ce-save"]').isDisabled()), "Save works inside the limits");

  // the other clips are drawn; an overlap is told
  await page.locator('[data-testid="ce-start"]').fill("0:00");
  await page.keyboard.press("Enter");
  await page.locator('[data-testid="ce-end"]').fill(String(Math.min(duration, 59)));
  await page.keyboard.press("Enter");
  check((await page.locator('[data-testid="ce-other"]').count()) > 0, "the found clips are drawn faintly on the timeline");
  check(await page.locator('[data-testid="ce-overlap"]').isVisible(), "an overlap with a found clip is told");
  await shot("range");

  // the 3:00 limit with the handle (only on a video longer than that)
  if (duration >= 200) {
    await page.locator('[data-testid="ce-handle-end"]').focus();
    for (let i = 0; i < 50; i++) await page.keyboard.press("Shift+ArrowRight");
    check((await text('[data-testid="ce-length"]')) === "3:00", `the end handle stops at 3:00 (${await text('[data-testid="ce-length"]')})`);
    check((await page.locator('[data-testid="ce-note"]').getAttribute("data-kind")) === "max", "the 3:00 note shows");
    await shot("limit");
  } else say(`skip: the 3:00 handle check needs a video over 200 s (this one: ${duration} s)`);

  // Esc with an unsaved range asks first
  await page.locator(".ce-lede").click();
  await page.keyboard.press("Escape");
  check(await page.locator('[data-testid="ce-stay"]').isVisible(), "closing with an unsaved range asks first");
  await shot("leave");
  await page.locator('[data-testid="ce-stay"]').click();
  check(await page.locator('[data-testid="ce-handle-end"]').isVisible(), '"Keep editing" keeps the editor open');

  // save with your own texts -> the texts step; an over-long title is told, never cut
  await page.locator('[data-testid="ce-start"]').fill("0:20");
  await page.keyboard.press("Enter");
  await page.locator('[data-testid="ce-end"]').fill(theme === "light" ? "0:28.5" : "0:31");
  await page.keyboard.press("Enter");
  await page.locator('[data-testid="ce-texts-own"]').check();
  await page.locator('[data-testid="ce-save"]').click();
  await page.waitForSelector('[data-testid="mc-title"]', { timeout: 20000 });
  check((await val('[data-testid="mc-title"]')) === "", '"I\'ll write it myself" starts with an empty title');
  const long = "Ç".repeat(130);
  await page.locator('[data-testid="mc-title"]').fill(long);
  await page.locator('[data-testid="mc-desc"]').click();
  check(await page.locator('[data-testid="mc-over"]').isVisible(), "a title over 100 characters is told");
  check((await val('[data-testid="mc-title"]')) === long, "the over-long title is not cut");
  await shot("texts");
  await page.locator('[data-testid="mc-title"]').fill(`Benim başlığım ${theme} ĞÜŞİÖÇ`);
  await page.waitForTimeout(1200); // the long title's slow save answers meanwhile
  check((await val('[data-testid="mc-title"]')) === `Benim başlığım ${theme} ĞÜŞİÖÇ`, "a slow save never brings back the old title while you type");
  await page.locator('[data-testid="mc-done"]').click();
  await page.waitForSelector('[data-testid="mc-title"]', { state: "detached", timeout: 10000 });
  await page.waitForSelector('[data-testid="sh-manual-badge"]', { timeout: 20000 }).catch(() => {});
  check((await page.locator('[data-testid="sh-manual-badge"]').count()) > 0, "the manual clip card shows the Manual badge");
  // the board may take a moment to show the saved texts (a slow CI runner): ask again for up to 10 s
  const want = `Benim başlığım ${theme} ĞÜŞİÖÇ`;
  let typed = [];
  for (let i = 0; i < 20 && !typed.includes(want); i++) {
    if (i) await page.waitForTimeout(500);
    typed = await page.evaluate(async (id) => (await (await fetch(`/api/share/${id}`)).json()).clips.filter((c) => c.manual).map((c) => c.title), P);
  }
  check(typed.includes(want), `the typed title is on the card exactly as typed (manual cards: ${JSON.stringify(typed)})`);
  await shot("card");

  check(!errors.length, `no page errors${errors.length ? ": " + errors.slice(0, 3).join(" | ") : ""}`);
  await ctx.close();
}

await browser.close();
if (failures.length) {
  console.log(`[manual-clip] ${failures.length} check(s) failed:\n - ${failures.join("\n - ")}`);
  await fx.done(1);
}
say("all checks passed");
await fx.done(0);
