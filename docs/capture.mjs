// Browser part of the README / website media capture (Phase 5, 1.2.104). Run by docs/demo/capture_readme.py,
// which starts ClipShift on a FRESH throwaway settings folder with the synthetic demo stream
// (docs/demo/make_demo.py: a drawn game, a computer voice, a generated chat) and a fake YouTube channel.
// No real person, game, channel or account is ever in a shot.
//
//   node docs/capture.mjs drop     <app> <video> <stage-dir>            -> records the drop, prints {"project_id"}
//   node docs/capture.mjs shots    <app> <project-id> <stage-dir>       -> stills + records ticks -> Share
//   node docs/capture.mjs timeline <app> <project-id> <stage-dir>       -> the match timeline still (layout fixture)
//   node docs/capture.mjs home     <app> - <stage-dir>                  -> only the home screen still
//
// Microsoft Edge headless ("msedge": Playwright's Chromium can't play H.264). Run from the repo root.
import { mkdirSync, readdirSync, renameSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";

const { chromium } = createRequire(resolve("frontend/package.json"))("playwright");
const [mode, app, arg, stage] = process.argv.slice(2);
if (!stage) throw new Error("usage: node docs/capture.mjs drop|shots|timeline <app> <video|project-id> <stage-dir>");
mkdirSync(stage, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const W = 1280, H = 760;
const browser = await chromium.launch({ channel: "msedge", headless: true });

async function context({ theme = "dark", video = null } = {}) {
  const opts = { viewport: { width: W, height: H }, deviceScaleFactor: 1 };
  if (video) opts.recordVideo = { dir: video, size: { width: W, height: H } };
  const ctx = await browser.newContext(opts);
  await ctx.addInitScript((t) => {
    localStorage.setItem("cf-theme", t);
    localStorage.setItem("cf-lang", "en");
    localStorage.setItem("cf-lang-set", "1");
    sessionStorage.setItem("sc-splash-shown", "1"); // no start-up animation in the shots
  }, theme);
  return ctx;
}

async function settle(page, sel, ms = 1200) {
  await page.waitForLoadState("load");
  if (sel) await page.waitForSelector(sel, { timeout: 60000 });
  await page.evaluate(() => document.fonts.ready);
  await sleep(ms);
}

async function finishVideo(ctx, dir, name) {
  await ctx.close();
  const webm = readdirSync(dir).find((f) => f.endsWith(".webm"));
  renameSync(join(dir, webm), join(stage, name));
  rmSync(dir, { recursive: true, force: true });
}

if (mode === "drop") {
  // A: the home screen, the video is dropped, the project opens and shows what is happening
  const vdir = join(stage, ".rec-a");
  const ctx = await context({ video: vdir });
  const page = await ctx.newPage();
  const t0 = Date.now();
  await page.goto(`${app}/#/`);
  await settle(page, ".ez-drop", 600);
  const lead = (Date.now() - t0) / 1000;
  await page.screenshot({ path: join(stage, "home.png") });
  await sleep(1600);
  await page.evaluate(() => {
    const i = Object.assign(document.createElement("input"), { type: "file", id: "__cap", hidden: true });
    document.body.append(i);
  });
  await page.locator("#__cap").setInputFiles(arg);
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(document.getElementById("__cap").files[0]);
    const zone = document.querySelector(".ez-drop");
    for (const type of ["dragenter", "dragover"]) zone.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
  });
  await sleep(700); // the zone lights up
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(document.getElementById("__cap").files[0]);
    document.querySelector(".ez-drop").dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
  });
  await page.waitForURL(/#\/p\/[^/]+$/, { timeout: 60000 });
  const pid = decodeURIComponent(page.url().split("#/p/")[1]);
  await page.waitForSelector(".ez-progress, .sh-card", { timeout: 30000 });
  await sleep(3500);
  await finishVideo(ctx, vdir, "a-drop.webm");
  console.log(JSON.stringify({ project_id: pid, lead }));
} else if (mode === "shots") {
  const pid = arg;
  const board = `${app}/#/p/${encodeURIComponent(pid)}`;
  // stills (dark): the board, Quick pick, the score panel, the share confirm line
  {
    const ctx = await context();
    const page = await ctx.newPage();
    await page.goto(board);
    await settle(page, ".sh-card", 2500);
    await page.screenshot({ path: join(stage, "board.png") });

    const cid = await page.locator(".sh-card").first().getAttribute("data-clip");
    await page.locator(`[data-scw-cid="${cid}"]`).first().click();
    await page.waitForSelector('[data-testid="scw-parts"]', { timeout: 60000 });
    await sleep(900);
    await page.locator('[data-testid="scw-panel"]').screenshot({ path: join(stage, "score.png") });
    await page.keyboard.press("Escape");
    await sleep(400);

    await page.locator('[data-testid="share-more"]').click();
    await page.locator('[data-testid="swipe-open"]').click();
    await page.waitForSelector('[data-testid="swipe-stack"]', { timeout: 30000 });
    await sleep(3200); // the card plays
    await page.screenshot({ path: join(stage, "quick-pick.png") });
    await ctx.close();
  }
  // B: the board, one clip unticked, Share, the one confirm line, sent
  {
    const vdir = join(stage, ".rec-b");
    const ctx = await context({ video: vdir });
    const page = await ctx.newPage();
    const t0 = Date.now();
    await page.goto(board);
    await settle(page, ".sh-card", 1500);
    const lead = (Date.now() - t0) / 1000;
    await page.locator(".sh-card").first().hover();
    await sleep(1200);
    // 1.2.112: the card grows into the player and back, the bar gets slimmer on scroll
    await page.locator('.sh-card [data-testid="sh-edit-open"]').first().click();
    await page.waitForSelector('[data-testid="clip-edit"] [data-live="ready"]', { timeout: 30000 });
    await sleep(2600);
    await page.keyboard.press("Escape");
    await sleep(900);
    for (let i = 0; i < 8; i++) {
      await page.mouse.wheel(0, 40);
      await sleep(45);
    }
    await sleep(700);
    const ticks = page.locator('.sh-card [data-testid="sh-tick"]');
    const n = await ticks.count();
    // keep the best ones ticked; untick the last ticked card so the "untick what you don't want" step shows
    let last = -1;
    for (let i = 0; i < n; i++) if (await ticks.nth(i).isChecked()) last = i;
    if (last > 0) {
      await ticks.nth(last).scrollIntoViewIfNeeded();
      await sleep(500);
      await ticks.nth(last).uncheck();
      await sleep(1200);
    } else if (last < 0) {
      await ticks.nth(0).check();
      await sleep(800);
    }
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
    await sleep(700);
    await page.locator('[data-testid="share-go"]').click();
    await page.locator('[data-testid="shs-confirm"]').waitFor({ timeout: 30000 });
    await sleep(2200);
    await page.screenshot({ path: join(stage, "share.png") });
    await page.locator('[data-testid="shs-go"]').click();
    await sleep(2200);
    await finishVideo(ctx, vdir, "b-share.webm");
    console.log(JSON.stringify({ lead }));
  }
} else if (mode === "home") {
  const ctx = await context();
  const page = await ctx.newPage();
  await page.goto(`${app}/#/`);
  await settle(page, ".ez-drop", 1500);
  await page.screenshot({ path: join(stage, "home.png") });
  await ctx.close();
} else if (mode === "timeline") {
  const ctx = await context();
  const page = await ctx.newPage();
  await page.goto(`${app}/#/p/${encodeURIComponent(arg)}`);
  await page.waitForSelector('[data-testid="ez-match-fold"]', { state: "attached", timeout: 60000 });
  await page.evaluate(() => (document.querySelector('[data-testid="ez-match-fold"]').open = true));
  await page.waitForSelector('[data-testid="match-timeline"] [data-testid="tl-strip"]', { timeout: 60000 });
  const tl = page.locator('[data-testid="match-timeline"]');
  await tl.scrollIntoViewIfNeeded();
  await sleep(1200);
  const mark = page.locator(".lane-game .mtl-mark.k-multikill.s-me").first();
  if (await mark.count()) {
    await mark.hover();
    await sleep(900);
  }
  // only the legend + the lanes: the fixture's video is a test pattern
  const t = await tl.boundingBox();
  const v = await tl.locator("video").boundingBox();
  const top = v ? v.y + v.height + 4 : t.y;
  await page.screenshot({ path: join(stage, "timeline.png"), clip: { x: t.x, y: top, width: t.width, height: t.y + t.height - top } });
  await ctx.close();
} else {
  throw new Error(`unknown mode ${mode}`);
}
await browser.close();
