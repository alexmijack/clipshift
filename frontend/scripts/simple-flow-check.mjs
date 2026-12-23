// 1.2.102 phase 2: the one simple screen, the ticks, the per-clip slow-motion replay, the stuck-game note.
//   node frontend/scripts/simple-flow-check.mjs <app-url> <project-id> [screenshot-dir]
// On the layout fixture server (layout-fixture.py; its c11 has a 4-kill multikill, not shared):
//   * 1280x800, in all 3 looks (Classic / Ocean / High contrast) and light + dark: the project page shows the
//     title, Share and the first clip cards without scrolling; no Pro switch anywhere; the card has only
//     preview, score, title, tick box and Edit
//   * the best clips come ticked; "Select none" turns Share off (nothing goes by itself); "Select all" on again;
//     a reload keeps the ticks
//   * Edit: the slow-motion replay switch is off; switched on it is on for THAT clip only and the live preview
//     plays the replay (data-replaying); off again restores it; a clip without a big moment can't switch it on
//   * the stuck-game note shows while a video is worked on (the view is mocked: the server's rule is tested in
//     test_simple_flow.py) and not when it isn't
//   * Settings: the top has accounts, content language, app language, theme, folder; "Advanced" is closed and
//     opens; the full-tools view opens from it and its "Back" button returns to the simple screen
//   * every UI language: the board, the Edit sheet and the Advanced section show no missing text keys
// Everything it changes is put back (fixture-state.mjs).
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { isolate, restoreDeck } from "./fixture-state.mjs";
import { apiHeaders } from "./api-token.mjs";

const req = createRequire(import.meta.url);
const { chromium } = req("playwright");
const [base0, pid, shotDir] = process.argv.slice(2);
if (!base0 || !pid) {
  console.error("usage: node scripts/simple-flow-check.mjs <app-url> <project-id> [screenshot-dir]");
  process.exit(2);
}
const base = base0.replace(/\/$/, "");
if (shotDir) mkdirSync(shotDir, { recursive: true });
const P = encodeURIComponent(pid);
const H = await apiHeaders(base);
const fx = await isolate(base, H, { mode: "easy", project: pid });
const deck0 = Object.fromEntries(((await (await fetch(`${base}/api/deck/${P}`)).json()).cards || []).filter((c) => c.decision).map((c) => [c.id, c.decision]));
const failures = [];
const check = (ok, what) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) failures.push(what);
};
const LANGS = ["en", "tr", "es", "pt", "de", "fr", "hu", "ru", "ar", "zh", "ja", "pl"];
const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });

async function open({ lang = "en", theme = "light", preset = "classic", hash = `#/p/${P}`, w = 1280, h = 800 } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h } });
  await ctx.addInitScript(([l, t, pr]) => {
    localStorage.setItem("sc-lang", l);
    localStorage.setItem("sc-theme", t);
    localStorage.setItem("sc-ui-mode", "easy");
    localStorage.setItem("sc-personal", JSON.stringify({ p: { v: 1, preset: pr, mode: t, accent: null, titlebar: false, autofix: true, colors: { dark: {}, light: {} }, at: 0 } }));
    localStorage.setItem("sc-motion", "reduce");
    sessionStorage.setItem("sc-splash-shown", "1");
  }, [lang, theme, preset]);
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${base}/${hash}`, { waitUntil: "load" });
  return { ctx, page, errors };
}
const missingKeys = (page) =>
  page.evaluate(() => [...document.body.innerText.matchAll(/\b(?:ces|pick|stuck|ss|fx|share|swipe)\.[a-z_]+\b/g)].map((m) => m[0]));

try {
  // ---------------------------------------------------------------- 1. the first view at 1280x800
  for (const preset of ["classic", "ocean", "contrast"]) {
    for (const theme of ["light", "dark"]) {
      const { ctx, page } = await open({ theme, preset });
      await page.waitForSelector(".share-grid .sh-card", { timeout: 30000 });
      await page.waitForTimeout(500);
      const go = await page.locator('[data-testid="share-go"]').boundingBox();
      const first = await page.locator(".share-grid .sh-card").first().boundingBox();
      const tag = `${preset}/${theme}`;
      check(!!go && go.y + go.height <= 800 && go.y >= 0, `${tag}: Share is on the first screen (1280x800)`);
      check(!!first && first.y < 800 - 200, `${tag}: the first clip cards show without scrolling (top ${Math.round(first?.y ?? -1)})`);
      check(!(await page.locator(".pro-switch").count()), `${tag}: no Pro switch`);
      if (preset === "classic" && theme === "light") {
        const card = page.locator(".share-grid .sh-card").first();
        check((await card.locator('[data-testid="sh-edit-open"]').count()) === 1, "a card has one Edit button");
        check(!(await card.locator(".sh-more-btn, .to-wrap, .tlo, [data-testid='sh-manual']").count()), "a card has no '...' menu, title options or upload button any more");
        check(!(await page.locator('[data-testid="swipe-offer"]').count()), "no Quick pick banner on the board (it is in More)");
        if (shotDir) await page.screenshot({ path: join(shotDir, "simple-1280x800.png") });
      }
      await ctx.close();
    }
  }

  // ---------------------------------------------------------------- 2. the ticks
  {
    const { ctx, page, errors } = await open();
    await page.waitForSelector(".share-grid .sh-card");
    // 1.2.112: every wait is for a real state (the screen's ticks, what the server stored), never a fixed pause
    const stored = async (want) => {
      for (let i = 0; i < 150; i++) {
        const cards = (await (await fetch(`${base}/api/deck/${P}`)).json()).cards;
        if (want(cards)) return true;
        await new Promise((f) => setTimeout(f, 100));
      }
      return false;
    };
    const state = () =>
      page.evaluate(() => ({
        all: document.querySelector('[data-testid="share-select-all"]')?.getAttribute("data-all"),
        ticks: [...document.querySelectorAll('[data-testid="sh-tick"]')].map((e) => `${e.closest(".sh-card").dataset.clip}:${Number(e.checked)}`).join(" "),
      }));
    const ticks = () => page.locator('[data-testid="sh-tick"]').evaluateAll((els) => els.filter((e) => e.checked).length);
    check((await ticks()) > 0, "the best clips come ticked");
    check(!(await page.locator('[data-testid="share-go"]').isDisabled()), "Share is on with ticked clips");
    const all = page.locator('[data-testid="share-select-all"]');
    if ((await all.getAttribute("data-all")) !== "1") await all.click(); // Select all
    await page.waitForSelector('[data-testid="share-select-all"][data-all="1"]');
    check(await stored((c) => c.every((x) => x.decision === "pick")), `Select all: the server has every clip (${JSON.stringify(await state())})`);
    // the board read the server's answer: all are still ticked (the best one used to lose its tick here)
    await Promise.all([
      page.waitForResponse((r) => r.url().endsWith(`/api/share/${P}`) && r.ok()),
      page.evaluate(() => window.dispatchEvent(new CustomEvent("sc-share-changed"))),
    ]);
    check((await state()).all === "1", `still "Select none" after the board was read again (${JSON.stringify(await state())})`);
    await all.click(); // Select none
    await page
      .waitForFunction(() => ![...document.querySelectorAll('[data-testid="sh-tick"]')].some((e) => e.checked), null, { timeout: 10000 })
      .catch(async () => check(false, `Select none left ticks: ${JSON.stringify(await state())}`));
    check(await stored((c) => c.every((x) => x.decision === "skip")), "Select none: the server has it");
    check(await page.locator('[data-testid="share-go"]').isDisabled(), "nothing ticked: Share is off (no 'every new clip')");
    await page.reload({ waitUntil: "load" });
    await page.waitForSelector('[data-testid="share-select-all"][data-all="0"]');
    check((await ticks()) === 0 && (await page.locator('[data-testid="share-go"]').isDisabled()), "after a reload: still nothing ticked, Share still off");
    await page.locator('[data-testid="sh-tick"]').first().check();
    const on = await page.waitForSelector('[data-testid="share-go"]:not([disabled])', { timeout: 10000 }).then(() => true, () => false);
    check(on, "one tick: Share is on again");
    check(!errors.length, `no page errors (${errors.slice(0, 2).join(" | ")})`);
    await ctx.close();
    await restoreDeck(base, H, P, deck0);
  }

  // ---------------------------------------------------------------- 3. Edit: the slow-motion replay switch
  {
    const { ctx, page, errors } = await open();
    await page.waitForSelector(".share-grid .sh-card");
    const live = async (cid) => (await (await fetch(`${base}/api/projects/${P}/candidates/${cid}/live`)).json()).live.replay;
    check((await live("c11")).possible && !(await live("c11")).on, "c11: a big moment, replay off by default");
    await page.locator('.sh-card[data-clip="c11"] [data-testid="sh-edit-open"]').click();
    await page.waitForSelector('[data-testid="clip-edit"] [data-testid="ces-live"][data-live="ready"]', { timeout: 20000 });
    const sw = page.locator('[data-testid="ces-replay"] [role="switch"]');
    check((await sw.getAttribute("aria-checked")) === "false", "the switch is off");
    await sw.click();
    await page.waitForSelector('[data-testid="ces-live"][data-replays="1"]', { timeout: 20000 }).catch(() => {});
    check((await page.locator('[data-testid="ces-live"]').getAttribute("data-replays")) === "1", "switched on: the preview plan has the replay");
    const seen = await page.waitForSelector('[data-testid="ces-live"][data-replaying="1"]', { timeout: 15000 }).then(() => true, () => false);
    check(seen, "the live preview plays the replay (slow motion) at once");
    if (seen && shotDir) await page.screenshot({ path: join(shotDir, "simple-replay.png") });
    check((await live("c11")).on && !(await live("c12")).on, "only c11 has it; c12 stays off");
    await sw.click();
    await page.waitForSelector('[data-testid="ces-live"][data-replays="0"]', { timeout: 20000 }).catch(() => {});
    check(!(await live("c11")).on, "switched off again");
    await fetch(`${base}/api/easy/clips/${P}/c11/edit`, { method: "POST", headers: { ...H, "Content-Type": "application/json" }, body: JSON.stringify({ replay: null }) });
    await page.keyboard.press("Escape");
    // a clip without a big moment: the switch can't be turned on and says why
    await page.locator('.sh-card[data-clip="c12"] [data-testid="sh-edit-open"]').click();
    await page.waitForSelector('[data-testid="clip-edit"][data-clip="c12"] [data-testid="ces-live"][data-live="ready"]', { timeout: 20000 });
    const sw2 = page.locator('[data-testid="ces-replay"] [role="switch"]');
    check(await sw2.isDisabled(), "c12 (no big moment): the switch is off and can't be turned on");
    await page.keyboard.press("Escape");
    check(!errors.length, `no page errors (${errors.slice(0, 2).join(" | ")})`);
    await ctx.close();
  }

  // ---------------------------------------------------------------- 4. the stuck-game note (mocked view)
  for (const working of [true, false]) {
    const { ctx, page } = await open();
    const mock = async (route) => {
      const r = await route.fetch();
      const v = await r.json();
      const steps = working ? [{ key: "transcribe", status: "active", progress: 0.3 }] : v.steps;
      await route.fulfill({ response: r, json: { ...v, state: working ? "working" : v.state, steps, stuck_games: working ? [{ name: "League of Legends", vram_mb: 5700 }] : [] } });
    };
    await page.route(`**/api/easy/projects/${P}`, mock); // the view
    await page.route(`**/api/easy/projects/${P}/prepare`, mock); // the page's first call
    await page.reload({ waitUntil: "load" });
    await page.waitForSelector(".share-grid, .ez-progress", { timeout: 30000 });
    await page.waitForTimeout(800);
    const note = page.locator('[data-testid="stuck-game"]');
    if (working) {
      const txt = (await note.count()) ? await note.innerText() : "";
      check(txt.includes("League of Legends"), `while working: the calm note shows ("${txt.trim().slice(0, 70)}...")`);
      if (shotDir) await page.screenshot({ path: join(shotDir, "simple-stuck-game.png") });
    } else check(!(await note.count()), "not working: no note");
    await ctx.close();
  }

  // ---------------------------------------------------------------- 5. Settings: top + Advanced + all tools
  {
    const { ctx, page } = await open({ hash: "#/settings" });
    await page.waitForSelector('[data-testid="ez-advanced"]');
    await page.waitForSelector("#content-language", { timeout: 15000 }).catch(() => {});
    for (const sel of ["#accounts", "#content-language", "#ez-set-look", "#personalization", "#storage"])
      check((await page.locator(sel).count()) > 0, `Settings top has ${sel}`);
    check(!(await page.locator('[data-testid="ez-advanced"]').evaluate((d) => d.open)), "Advanced starts closed");
    check(!(await page.locator("#ez-set-fx").count()), "effects are not on the top");
    await page.locator('[data-testid="ez-advanced"] > summary').click();
    await page.waitForSelector(".ez-advanced-body #ez-set-fx");
    check(true, "Advanced opens and holds the rest (effects, ...)");
    await page.locator('[data-testid="open-all-tools"]').click();
    await page.waitForSelector('[data-testid="simple-back"]', { timeout: 15000 });
    check(true, "the full-tools view opens from Advanced (old Pro screens kept)");
    await page.locator('[data-testid="simple-back"]').click();
    await page.waitForSelector(".ez-topbar", { timeout: 15000 });
    const gone = await page.locator('[data-testid="simple-back"]').waitFor({ state: "detached", timeout: 5000 }).then(() => true, () => false);
    check(gone, "Back returns to the simple screen");
    for (let i = 0; i < 30 && (await (await fetch(`${base}/api/easy/settings`)).json()).mode !== "easy"; i++) await page.waitForTimeout(300);
    check((await (await fetch(`${base}/api/easy/settings`)).json()).mode === "easy", "the server has the simple screen again");
    await ctx.close();
  }

  // ---------------------------------------------------------------- 6. every UI language
  for (const lang of LANGS) {
    const { ctx, page } = await open({ lang });
    const okGrid = await page.waitForSelector(".share-grid .sh-card", { timeout: 30000 }).then(() => true, () => false);
    if (!okGrid) {
      if (shotDir) await page.screenshot({ path: join(shotDir, `simple-lang-${lang}-fail.png`) });
      check(false, `${lang}: the board did not show (${page.url()})`);
      await ctx.close();
      continue;
    }
    await page.locator('.sh-card[data-clip="c11"] [data-testid="sh-edit-open"]').click();
    await page.waitForSelector('[data-testid="clip-edit"]');
    await page.waitForTimeout(300);
    const miss1 = await missingKeys(page);
    await page.keyboard.press("Escape");
    await page.goto(`${base}/#/settings?advanced=1`, { waitUntil: "load" });
    await page.waitForSelector(".ez-advanced-body");
    const miss2 = await missingKeys(page);
    check(!miss1.length && !miss2.length, `${lang}: no missing texts (${[...miss1, ...miss2].slice(0, 3).join(", ")})`);
    await ctx.close();
  }
} catch (e) {
  failures.push(String(e));
  console.error(e);
}
await browser.close();
await restoreDeck(base, H, P, deck0).catch(() => {});
console.log(failures.length ? `SIMPLE FLOW: ${failures.length} problem(s)` : "SIMPLE FLOW OK");
await fx.done(failures.length ? 1 : 0);
