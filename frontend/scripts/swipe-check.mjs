// 1.2.90 Swipe to pick, clicked through in a real browser (Easy mode).
//   node frontend/scripts/swipe-check.mjs <app-url> <project-id> [screenshot-dir]
//   SWIPE_PARTS=flow,layout (default both)   SWIPE_GIF=<dir>: also save frames for the docs GIF
//
// flow (1280x800, Turkish, light, full motion): the "clips are ready" offer opens the deck; "1 / N"; the
//   video plays with sound; the next 2 cards are preloaded (readyState >= 3 before the swipe); a mouse drag
//   to the right picks, with the green hint and a fly-out at 60 fps (frame times measured, no stall of the
//   next video); ← skips; a touch swipe skips; the buttons pick / skip; ↑ and a drag up open the 3 title
//   options and one tap changes the title; Ctrl+Z and the Undo button go back several steps (the server
//   agrees); Esc in the middle, a page reload, reopen: same place, same decisions; the rest is decided
//   with keys; the summary says "x picked, y skipped"; no render / export job started while swiping
//   (job counter); Share opens the normal share sheet with exactly the picked clips, YouTube only, and
//   sends them. Prints SWIPE_RESULT={...} (picked / skipped ids) for the caller (e2e/swipe_check.py),
//   which checks the fake YouTube got each picked clip exactly once and nothing skipped.
// layout: light / dark x Classic / Ocean / High contrast at 1280x800 and 1920x1080, a phone width, reduced
//   motion (a swipe fades, no flight) and all 12 languages: nothing cut off, nothing outside the screen, the
//   card never under the buttons, no sideways scroll; the deck, the title options and the summary.
// Fails on any page error.
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { apiHeaders } from "./api-token.mjs";

const req = createRequire(import.meta.url);
const { chromium } = req("playwright");
const [base, pid, shotsArg] = process.argv.slice(2);
if (!base || !pid) {
  console.error("usage: node scripts/swipe-check.mjs <app-url> <project-id> [screenshot-dir]");
  process.exit(2);
}
const shots = shotsArg || null;
if (shots) mkdirSync(shots, { recursive: true });
const gif = process.env.SWIPE_GIF || null;
if (gif) mkdirSync(gif, { recursive: true });
const PARTS = (process.env.SWIPE_PARTS || "flow,layout").split(",");
const H = await apiHeaders(base);
const P = encodeURIComponent(pid);
const say = (m) => console.log(`[swipe] ${m}`);
/** 1.2.102: Quick pick is in the board's "More" menu */
async function openQuickPick(pg) {
  if (!(await pg.locator('[data-testid="swipe-open"]').first().isVisible().catch(() => false))) await pg.locator('[data-testid="share-more"]').first().click();
  await pg.locator('[data-testid="swipe-open"]').first().click();
}
const failures = [];
const check = (ok, what) => {
  if (!ok) failures.push(what);
  say(`${ok ? "ok  " : "FAIL"} ${what}`);
  return ok;
};
const RENDER_KINDS = new Set(["render", "export", "cover_burn", "shape", "montage"]);

const channel = process.env.LAYOUT_CHANNEL || (process.platform === "win32" ? "msedge" : undefined);
const browser = await chromium.launch({
  ...(channel ? { channel } : {}),
  headless: true,
  args: ["--autoplay-policy=no-user-gesture-required"], // a real click opens the deck; headless has no click history
});
const api = await browser.newContext();
const get = async (path) => (await api.request.get(`${base}${path}`, { headers: H })).json();
const post = async (path, data) => (await api.request.post(`${base}${path}`, { headers: H, data: data ?? {} })).json();
await api.request.put(`${base}/api/easy/settings`, { headers: H, data: { ui_mode: "easy", mode: "easy" } }).catch(() => {});
// 1.2.99 (the flake): the page applies the server's ui_motion when /api/settings answers, at a random moment. The
// fixture says "off", the browser says "full": the deck switched to "off" before, during or after a drag (no hint,
// a fade instead of the fly-out, other frame times). Each context now sets the server to its own level; the
// first value is put back at the end, also on a crash.
const motion0 = (await get("/api/settings")).ui_motion;
const setMotion = (m) => api.request.put(`${base}/api/settings`, { headers: H, data: { ui_motion: m } });
let restored = false;
const restoreMotion = async () => {
  if (restored || !motion0) return;
  restored = true;
  await setMotion(motion0).catch(() => {});
};
process.on("uncaughtException", async (e) => {
  console.error(e);
  await restoreMotion();
  process.exit(1);
});
const renderJobs = async () => (await get("/api/jobs")).filter((j) => RENDER_KINDS.has(j.kind)).length;
const deck = () => get(`/api/deck/${P}`);

async function open(ctx, opts = {}) {
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && !/favicon|ERR_ABORTED|net::|404|Failed to load resource/.test(m.text()) && errors.push(m.text()));
  page.errors = errors;
  await page.goto(`${base}/#/p/${P}`, { waitUntil: "load" });
  await page.waitForSelector(".share-grid", { timeout: 30000 });
  if (opts.openDeck !== false) {
    await openQuickPick(page);
    await page.waitForSelector('[data-testid="swipe-deck"]');
    await page.waitForSelector(".swp-card.depth-0, [data-testid='swipe-summary']", { timeout: 15000 });
  }
  return page;
}

async function init(ctx, { lang = "tr", theme = "light", preset = "classic", motion = "full" } = {}) {
  const r = await setMotion(motion); // the server's level = this browser's (see motion0)
  if (!r.ok()) throw new Error(`could not set ui_motion=${motion}: ${r.status()}`);
  return ctx.addInitScript(
    ([l, t, pr, m]) => {
      if (sessionStorage.getItem("swp-init")) return;
      localStorage.setItem("cf-lang", l);
      localStorage.setItem("cf-lang-set", "1");
      localStorage.setItem("cf-theme", t);
      localStorage.setItem("sc-personal", JSON.stringify({ p: { v: 1, preset: pr, mode: t, accent: null, titlebar: false, autofix: true, colors: { dark: {}, light: {} }, at: 0 } }));
      localStorage.setItem("sc-motion", m); // the fixture's config says motion off: the flow needs the real one
      sessionStorage.setItem("sc-splash-shown", "1");
      sessionStorage.setItem("swp-init", "1");
    },
    [lang, theme, preset, motion],
  );
}

const count = (page) => page.locator('[data-testid="swipe-count"]').innerText();
const topId = (page) => page.locator(".swp-card.depth-0").getAttribute("data-cid");
const settle = (page, ms = 450) => page.waitForTimeout(ms);
async function waitTop(page, prev) {
  await page.waitForFunction((p) => {
    const el = document.querySelector(".swp-card.depth-0");
    return (!el && document.querySelector("[data-testid='swipe-summary']")) || (el && el.getAttribute("data-cid") !== p);
  }, prev, { timeout: 5000 });
}
let gifN = 0;
const frame = async (page, n = 1, gap = 60) => {
  if (!gif) return;
  for (let i = 0; i < n; i++) {
    await page.screenshot({ path: `${gif}/f${String(gifN++).padStart(4, "0")}.png` });
    if (gap) await page.waitForTimeout(gap);
  }
};

// ======================================================================== the flow
if (PARTS.includes("flow")) {
  await post(`/api/deck/${P}/again`);
  const start = await deck();
  const N = start.cards.length;
  check(N >= 6, `the deck has the project's not-shared clips (${N})`);
  const board = await get(`/api/share/${P}`);
  const sharedIds = board.clips.filter((c) => c.status.kind !== "not_shared").map((c) => c.id);
  check(sharedIds.length > 0 && !start.cards.some((c) => sharedIds.includes(c.id)), `shared / planned clips are not in the deck (${sharedIds.join(", ")})`);
  const scores = start.cards.map((c) => c.viral_score ?? -1);
  check(scores.every((s, i) => i === 0 || s <= scores[i - 1]), "best score first");

  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, hasTouch: true });
  await init(ctx, { lang: "tr", theme: "light" });
  let page = await open(ctx, { openDeck: false });
  await settle(page, 1500); // the Easy page's own first look (it may queue what clips still need)
  const renders0 = await renderJobs();
  // 1.2.102: no offer banner any more: Quick pick is in the board's "More" menu
  await page.locator('[data-testid="share-more"]').click();
  check(await page.locator('[data-testid="swipe-open"]').isVisible(), "Quick pick is in the board's More menu");
  if (gif) await frame(page, 6, 120);
  await page.locator('[data-testid="swipe-open"]').click();
  await page.waitForSelector(".swp-card.depth-0");
  if (shots) await page.screenshot({ path: `${shots}/swipe-flow-open.png` });
  check((await count(page)).replace(/\s/g, "") === `1/${N}`, `progress says 1 / ${N}`);
  check((await topId(page)) === start.cards[0].id, "the first card is the best clip");
  const tTitle = await page.locator('[data-testid="swipe-card-title"]').innerText();
  check(tTitle.length > 0, "the card shows the title");
  check(await page.locator('[data-testid="swipe-score"]').isVisible(), "the card shows the score");
  check(await page.locator(".swp-card.depth-0 .swp-chip.mono").isVisible(), "the card shows the length");

  // the video plays with sound; the next two are buffering
  const playing = await page.waitForFunction(() => {
    const v = document.querySelector(".swp-card.depth-0 video");
    return v && !v.paused && v.currentTime > 0.05 && !v.muted;
  }, null, { timeout: 15000 }).then(() => true, () => false);
  check(playing, "the top card's video plays, with sound");
  const preloaded = await page.waitForFunction(() => {
    const vs = [...document.querySelectorAll(".swp-card.depth-1 video, .swp-card.depth-2 video")];
    return vs.length === 2 && vs.every((v) => v.readyState >= 3 && v.preload === "auto" && v.paused);
  }, null, { timeout: 20000 }).then(() => true, () => false);
  check(preloaded, "the next 2 clips are preloaded (readyState >= 3) and wait paused");
  // 1.2.93: a clip without a video plays as the live preview (the Short drawn live), never the raw wide video
  const srcCards = start.cards.slice(0, 3).filter((c) => c.video.kind === "source").length;
  const liveCards = await page.locator(".swp-card .lc").count();
  check(liveCards === srcCards, `clips without a video show the live preview (${liveCards} of ${srcCards})`);
  check((await page.locator(".swp-card video.swp-video").count()) === 3 - srcCards, "only rendered clips play their own file");
  if (gif) await frame(page, 8, 90);

  // ---- mouse drag right = pick, 60 fps, no stall of the next video
  const card = page.locator(".swp-card.depth-0");
  const box = await card.boundingBox();
  const cx = box.x + box.width / 2;
  const cy = box.y + box.height / 2;
  const first = await topId(page);
  const second = start.cards[1].id;
  // the browser's own frame interval at rest (median of ~0.6 s): 16.7 ms on a 60 Hz screen, 6.9 on 144 Hz, 33.3 on
  // a CI runner without a GPU (software drawing caps it at 30 fps). The drag must not do worse than that.
  const idle = await page.evaluate(() => new Promise((done) => {
    const d = [];
    let last = 0;
    const tick = (t) => {
      if (last) d.push(t - last);
      last = t;
      if (d.length < 40) requestAnimationFrame(tick);
      else done(d.sort((a, b) => a - b)[20]);
    };
    requestAnimationFrame(tick);
  }));
  await page.evaluate(() => {
    window.__ft = [];
    window.__on = true;
    let last = performance.now();
    window.__at = [];
    const loop = (t) => {
      window.__ft.push(t - last);
      window.__at.push(t);
      last = t;
      if (window.__on) requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
    window.__pev = []; // pointer events on the way (printed only when the drag fails)
    for (const k of ["pointerdown", "pointermove", "pointerup", "pointercancel", "lostpointercapture", "gotpointercapture"])
      window.addEventListener(k, (e) => window.__pev.length < 40 && window.__pev.push(`${k.replace("pointer", "")}:${e.target?.className?.toString?.().split(" ")[0] || e.target?.tagName}${e.defaultPrevented ? "!" : ""}`), true);
    window.__card0 = document.querySelector(".swp-card.depth-0");
    window.__waiting = 0;
    document.querySelectorAll(".swp-card.depth-1 video").forEach((v) => v.addEventListener("waiting", () => window.__waiting++));
  });
  // what the mouse will press: a dialog or a card still moving in would swallow the drag (a flake used to read as "no hint")
  const under = await page.evaluate(([x, y]) => {
    const el = document.elementFromPoint(x, y);
    return el?.closest(".swp-card.depth-0") ? "" : (el ? `${el.tagName.toLowerCase()}.${el.className}` : "nothing");
  }, [cx, cy]);
  check(!under, `the drag starts on the top card${under ? ` (under the mouse: ${under})` : ""}`);
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  let tint = 0;
  for (let i = 1; i <= 12; i++) {
    await page.mouse.move(cx + i * 25, cy + i * 2);
    if (i === 8) {
      tint = await page.evaluate(() => Number(getComputedStyle(document.querySelector(".swp-card.depth-0 .swp-tint.pick")).opacity));
      if (gif) await frame(page, 1, 0);
    }
    await page.waitForTimeout(16);
  }
  let why = "";
  if (!(tint > 0.4))  // what the card looked like (only on a failure: reading it earlier changes the timing)
    why = await page.evaluate(([x, y]) => {
      const c = document.querySelector(".swp-card.depth-0");
      const e = document.elementFromPoint(x, y);
      const path = [];
      for (let n = e; n && path.length < 5; n = n.parentElement) path.push(`${n.tagName.toLowerCase()}.${String(n.className).split(" ").join(".")}`);
      return JSON.stringify({ motion: document.documentElement.dataset.motion, cid: c?.dataset.cid, tf: c?.style.transform, p: c?.style.getPropertyValue("--swp-p"),
        cards: [...document.querySelectorAll(".swp-card")].map((n) => `${n.dataset.cid}@${n.dataset.depth}`), under: path.join(" < "), dialogs: document.querySelectorAll(".modal-backdrop").length,
        sameCard: window.__card0 === c, events: (window.__pev || []).slice(0, 14).join(" ") });
    }, [cx + 12 * 25, cy + 24]);
  check(tint > 0.4, `dragging right shows the green hint (opacity ${tint.toFixed(2)})${why ? ` ${why}` : ""}`);
  await page.evaluate(() => { window.__up = performance.now(); });
  await page.mouse.up();
  if (gif) await frame(page, 4, 40);
  await waitTop(page, first);
  await settle(page, 450);
  // the drag and the fly-out only (FLY_MS 320 + the 20 ms clean-up, + 60 ms): after it nothing moves, and the card
  // that then joins the back of the stack mounts there on purpose (1.2.99)
  const ft = await page.evaluate(() => {
    window.__on = false;
    return window.__ft.slice(2).filter((_, i) => window.__at[i + 2] <= window.__up + 400);
  });
  const sorted = [...ft].sort((a, b) => a - b);
  const p95 = sorted[Math.floor(sorted.length * 0.95)] ?? 0;
  const worst = sorted[sorted.length - 1] ?? 0;
  // With a graphics card: the 60 fps rule (p95 <= 20 ms or 1.25 x the rest interval when the screen is slower, a slow
  // frame > 34 ms). Without one (a CI runner: SwiftShader / WARP draw every frame of the rotating card on the CPU) the
  // real full-motion drag runs at a steady 30 fps there: it is held to 30 fps without stalls (p95 <= 34 ms, slow > 50).
  const gpu = await page.evaluate(() => {
    const gl = document.createElement("canvas").getContext("webgl");
    if (!gl) return "no webgl";
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    return String(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER));
  });
  const software = /swiftshader|llvmpipe|software|basic render|warp|no webgl/i.test(gpu);
  const okP95 = software ? Math.max(34, idle * 1.25) : Math.max(20, idle * 1.25);
  const slowAt = software ? Math.max(50, idle * 2.05) : Math.max(34, idle * 2.05);
  say(`graphics: ${gpu}${software ? " (software drawing: 30 fps rule)" : ""}`);
  const dropped = ft.filter((d) => d > slowAt).length;
  say(`frame times during drag + fly: ${ft.length} frames, p95 ${p95.toFixed(1)} ms, worst ${worst.toFixed(1)} ms, >${slowAt.toFixed(0)} ms: ${dropped} (at rest ${idle.toFixed(1)} ms)`);
  check(ft.length >= 25 && p95 <= okP95 && dropped <= 2,
    `the drag and the fly-out run smoothly (p95 <= ${okP95.toFixed(0)} ms, at most 2 slow frames; ${software ? "30 fps without a graphics card" : "60 fps on a 60 Hz screen"})`);
  check((await topId(page)) === second && (await count(page)).replace(/\s/g, "") === `2/${N}`, "drag right picked it: the next card, 2 / N");
  const smooth = await page.waitForFunction(() => {
    const v = document.querySelector(".swp-card.depth-0 video");
    return v && !v.paused && v.currentTime > 0.2;
  }, null, { timeout: 3000 }).then(() => true, () => false);
  const waits = await page.evaluate(() => window.__waiting);
  check(smooth && waits === 0, `the next clip plays at once, no buffering stop (waiting events: ${waits})`);
  check((await deck()).cards[0].decision === "pick", "the pick is saved on the server");
  if (gif) await frame(page, 6, 90);

  // ---- keyboard: ← skips
  let prev = await topId(page);
  await page.keyboard.press("ArrowLeft");
  await waitTop(page, prev);
  if (gif) await frame(page, 4, 60);
  check((await count(page)).replace(/\s/g, "") === `3/${N}`, "← skipped: 3 / N");

  // ---- touch: a swipe to the left skips
  prev = await topId(page);
  const cdp = await ctx.newCDPSession(page);
  const tb = await page.locator(".swp-card.depth-0").boundingBox();
  const tx = tb.x + tb.width / 2;
  const ty = tb.y + tb.height / 2;
  await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: tx, y: ty }] });
  for (let i = 1; i <= 10; i++) {
    await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: tx - i * 30, y: ty + i }] });
    await page.waitForTimeout(16);
  }
  await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  const touched = await waitTop(page, prev).then(() => true, () => false);
  check(touched && (await count(page)).replace(/\s/g, "") === `4/${N}`, "a touch swipe to the left skipped: 4 / N");

  // ---- the buttons
  prev = await topId(page);
  await page.locator('[data-testid="swipe-pick"]').click();
  await waitTop(page, prev);
  prev = await topId(page);
  await page.locator('[data-testid="swipe-skip"]').click();
  await waitTop(page, prev);
  check((await count(page)).replace(/\s/g, "") === `6/${N}`, "the Pick and Skip buttons work: 6 / N");
  let d = await deck();
  check(JSON.stringify(d.log) === JSON.stringify(start.cards.slice(0, 5).map((c) => c.id)), "the server has the 5 decisions in order");
  check(d.cards.slice(0, 5).map((c) => c.decision).join(",") === "pick,skip,skip,pick,skip", "pick, skip, skip, pick, skip");

  // ---- up: the 3 title options, one tap changes the title
  const cur = await topId(page);
  const hasOpts = (d.cards.find((c) => c.id === cur)?.title_choice?.options?.length ?? 0) >= 3;
  if (check(hasOpts, "the card has 3 title options")) {
    await page.keyboard.press("ArrowUp");
    check(await page.locator('[data-testid="swipe-titles"]').isVisible(), "↑ opens the title options");
    if (gif) await frame(page, 6, 90);
    check((await page.locator(".swp-topt").count()) === 3, "3 options");
    await page.keyboard.press("Escape");
    check(!(await page.locator('[data-testid="swipe-titles"]').count()), "Esc closes them (the deck stays)");
    // a drag up opens them too
    const ub = await page.locator(".swp-card.depth-0").boundingBox();
    await page.mouse.move(ub.x + ub.width / 2, ub.y + ub.height * 0.6);
    await page.mouse.down();
    for (let i = 1; i <= 8; i++) {
      await page.mouse.move(ub.x + ub.width / 2 + i, ub.y + ub.height * 0.6 - i * 18);
      await page.waitForTimeout(16);
    }
    await page.mouse.up();
    check(await page.locator('[data-testid="swipe-titles"]').isVisible().catch(() => false), "a drag up opens the title options");
    const want = (await page.locator(".swp-topt-text").nth(1).innerText()).trim();
    await page.locator(".swp-topt").nth(1).click();
    await page.waitForFunction((w) => document.querySelector("[data-testid='swipe-card-title']")?.textContent?.trim() === w, want, { timeout: 5000 }).catch(() => {});
    check((await page.locator('[data-testid="swipe-card-title"]').innerText()).trim() === want, "one tap made option 2 the card's title");
    const after = (await deck()).cards.find((c) => c.id === cur);
    check(after?.title_choice?.pick === 1, "the server keeps the tapped title");
    check((await count(page)).replace(/\s/g, "") === `6/${N}`, "changing the title decides nothing");
    if (await page.locator('[data-testid="swipe-titles"]').count()) await page.keyboard.press("Escape");
  }

  // ---- undo, many steps (keys and the button)
  for (const k of [0, 1]) {
    prev = await topId(page);
    await page.keyboard.press("Control+z");
    await waitTop(page, prev);
  }
  prev = await topId(page);
  await page.locator('[data-testid="swipe-undo"]').click();
  await waitTop(page, prev);
  if (gif) await frame(page, 5, 70);
  check((await count(page)).replace(/\s/g, "") === `3/${N}` && (await topId(page)) === start.cards[2].id, "Ctrl+Z twice + Undo went back 3 steps: 3 / N");
  await settle(page, 300);
  d = await deck();
  check(JSON.stringify(d.log) === JSON.stringify(start.cards.slice(0, 2).map((c) => c.id)) && d.position === 2, "the server forgot the 3 undone decisions too");

  // ---- leave half-way, reload, reopen: same place
  await page.keyboard.press("Escape");
  await page.waitForSelector('[data-testid="swipe-deck"]', { state: "detached" });
  await page.reload({ waitUntil: "load" });
  await page.waitForSelector(".share-grid");
  await openQuickPick(page);
  await page.waitForSelector(".swp-card.depth-0");
  check((await count(page)).replace(/\s/g, "") === `3/${N}` && (await topId(page)) === start.cards[2].id, "after leaving and a reload it opens where I stopped (3 / N)");

  // ---- 1.2.99: a browser that refuses sound shows "Tap for sound" in the middle of the card: a drag that starts
  // on it still moves the card, a tap on it turns the sound on (no decision, no pause)
  {
    const c2 = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    await init(c2, { lang: "tr", theme: "light" });
    await c2.addInitScript(() => {
      const real = HTMLMediaElement.prototype.play;
      HTMLMediaElement.prototype.play = function () {
        return this.muted ? real.call(this) : Promise.reject(new DOMException("no sound before a click", "NotAllowedError"));
      };
    });
    const p2 = await open(c2);
    const btn = p2.locator(".swp-card.depth-0 .swp-unmute");
    const shown = await btn.waitFor({ timeout: 10000 }).then(() => true, () => false);
    check(shown, "a refused sound shows 'Tap for sound' on the card");
    if (shown) {
      const b = await btn.boundingBox();
      const bx = b.x + b.width / 2;
      const by = b.y + b.height / 2;
      await p2.mouse.move(bx, by);
      await p2.mouse.down();
      let moved = "";
      for (let i = 1; i <= 6; i++) {
        await p2.mouse.move(bx + i * 10, by);
        await p2.waitForTimeout(60); // slow: below the flick speed, so it springs back
        if (i === 6) moved = await p2.evaluate(() => document.querySelector(".swp-card.depth-0").style.transform);
      }
      await p2.mouse.up();
      check(/translate/.test(moved), `a drag that starts on 'Tap for sound' moves the card (${moved || "no move"})`);
      await settle(p2, 600);
      await btn.click();
      const gone = await btn.waitFor({ state: "detached", timeout: 3000 }).then(() => true, () => false);
      check(gone && !(await p2.locator(".swp-card.depth-0 .swp-paused").count()), "a tap on 'Tap for sound' turns the sound on (no pause)");
      check((await count(p2)).replace(/\s/g, "") === `3/${N}`, "neither of them decided the card");
    }
    await c2.close();
  }

  // ---- the rest with keys, fast (80 ms apart, while earlier cards still fly): no key press is lost
  for (let i = 2; i < N; i++) {
    await page.keyboard.press(i % 2 === 0 ? "ArrowRight" : "ArrowLeft");
    if (gif && i < 5) await frame(page, 3, 60);
    else await page.waitForTimeout(80);
  }
  const allIn = await page.waitForSelector('[data-testid="swipe-summary"]', { timeout: 8000 }).then(() => true, () => false);
  check(allIn, "fast key presses during the fly-out are all counted (the summary comes)");
  await settle(page, 500);
  d = await deck();
  const picked = d.cards.filter((c) => c.decision === "pick").map((c) => c.id);
  const skipped = d.cards.filter((c) => c.decision === "skip").map((c) => c.id);
  const sum = await page.locator('[data-testid="swipe-summary-text"]').innerText();
  check(picked.length + skipped.length === N && sum.includes(String(picked.length)) && sum.includes(String(skipped.length)), `the summary says "${sum}"`);
  if (gif) await frame(page, 10, 100);
  if (shots) await page.screenshot({ path: `${shots}/swipe-flow-summary.png` });
  check((await renderJobs()) === renders0, `no render / export job started while swiping (${renders0} before and after)`);

  // ---- Share = the normal share sheet with exactly the picked clips, YouTube only
  await page.locator('[data-testid="swipe-share"]').click();
  await page.waitForSelector('[data-testid="shs-go"]', { timeout: 15000 });
  check(!(await page.locator('[data-testid="swipe-deck"]').count()), "the deck made way for the share sheet");
  const strip = await page.locator(".shs-strip-pick").count();
  check(strip === picked.length || (picked.length === 1 && strip === 0), `the sheet has the ${picked.length} picked clips (${strip})`);
  for (const name of ["YouTube", "Instagram", "TikTok"]) {
    const tile = page.locator(".shs-tile", { hasText: name }).first();
    if (!(await tile.count())) continue;
    const on = (await tile.getAttribute("aria-pressed")) === "true";
    if (on !== (name === "YouTube")) await tile.click();
  }
  await page.waitForFunction(() => !document.querySelector("[data-testid='shs-go']")?.disabled, null, { timeout: 15000 });
  if (gif) await frame(page, 4, 120);
  await page.locator('[data-testid="shs-go"]').click();
  await page.waitForTimeout(800);
  // skip the sheet's 10 s undo wait the way the user can ("Send now"), else it goes by itself
  const now = page.locator(".shs-count-btns .btn-ghost");
  if (await now.count()) await now.first().click().catch(() => {});
  await page.waitForTimeout(1500);
  check(page.errors.length === 0, `no page errors (${page.errors.slice(0, 3).join(" | ")})`);
  console.log(`SWIPE_RESULT=${JSON.stringify({ picked, skipped, renders0 })}`);
  await ctx.close();
}

// ======================================================================== layouts
async function layoutProblems(page) {
  return page.evaluate(() => {
    const out = [];
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const root = document.querySelector("[data-testid='swipe-deck']");
    if (!root) return ["no deck"];
    if (document.scrollingElement.scrollWidth > vw + 1) out.push(`page scrolls sideways (${document.scrollingElement.scrollWidth} > ${vw})`);
    const vis = (el) => {
      const s = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return s.visibility !== "hidden" && s.display !== "none" && Number(s.opacity) > 0.05 && r.width > 0 && r.height > 0;
    };
    const sel = ".swp-top, .swp-count, .swp-undo-top, .swp-close, .swp-btn, .swp-hint, .swp-card.depth-0, .swp-end, .swp-end button, .swp-titles, .swp-topt";
    for (const el of root.querySelectorAll(sel)) {
      if (!vis(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.left < -1 || r.top < -1 || r.right > vw + 1 || r.bottom > vh + 1)
        out.push(`${el.className.toString().split(" ")[0]} outside the screen (${Math.round(r.left)},${Math.round(r.top)} ${Math.round(r.right)}x${Math.round(r.bottom)})`);
    }
    // text cut off: wider / taller than its box (line-clamped titles end in an ellipsis on purpose)
    const texts = ".swp-count, .swp-undo-top, .swp-btn > span, .swp-hint, .swp-chip, .swp-more, .swp-end-title, .swp-end-body, .swp-end button, .swp-topt-text, .swp-titles-head b, .swp-note, .swp-stamp";
    for (const el of root.querySelectorAll(texts)) {
      if (!vis(el) && !el.classList.contains("swp-stamp")) continue;
      if (el.scrollWidth > el.clientWidth + 2 || el.scrollHeight > el.clientHeight + 2)
        out.push(`text cut off: ${el.className.toString().split(" ")[0]} "${(el.textContent || "").trim().slice(0, 40)}" (${el.scrollWidth}x${el.scrollHeight} in ${el.clientWidth}x${el.clientHeight})`);
    }
    const card = root.querySelector(".swp-card.depth-0");
    const acts = root.querySelector(".swp-actions");
    const top = root.querySelector(".swp-top");
    if (card && acts && acts.children.length) {
      const c = card.getBoundingClientRect();
      const a = acts.getBoundingClientRect();
      const t = top.getBoundingClientRect();
      if (c.bottom + 30 > a.top + 2) out.push(`the card stack (bottom ${Math.round(c.bottom + 32)}) reaches the buttons (top ${Math.round(a.top)})`);
      if (c.top < t.bottom - 2) out.push("the card is under the top bar");
      if (c.width < 200) out.push(`the card is tiny (${Math.round(c.width)} px wide)`);
    }
    // buttons overlapping each other
    const btns = [...root.querySelectorAll(".swp-btn")].filter(vis).map((b) => b.getBoundingClientRect());
    for (let i = 0; i < btns.length; i++)
      for (let j = i + 1; j < btns.length; j++) {
        const a = btns[i];
        const b = btns[j];
        if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) out.push("two buttons overlap");
      }
    return out;
  });
}

if (PARTS.includes("layout")) {
  // a few decisions, so the deck has a fresh card on top and Undo is on; the summary comes from "all decided"
  await post(`/api/deck/${P}/again`);
  const d0 = await deck();
  const decideAll = async () => {
    for (const c of d0.cards) await post(`/api/deck/${P}/decide`, { clip_id: c.id, decision: c.rank % 2 ? "pick" : "skip" });
  };
  const views = [];
  for (const preset of ["classic", "ocean", "contrast"])
    for (const theme of ["light", "dark"]) views.push({ preset, theme, lang: "tr", w: 1280, h: 800 });
  views.push({ preset: "classic", theme: "dark", lang: "en", w: 1920, h: 1080 }, { preset: "sign", theme: "light", lang: "de", w: 1920, h: 1080 });
  views.push({ preset: "classic", theme: "dark", lang: "tr", w: 390, h: 844 }, { preset: "classic", theme: "light", lang: "en", w: 1024, h: 700 });
  for (const lang of ["en", "tr", "es", "pt", "de", "fr", "hu", "pl", "ru", "ar", "zh", "ja"]) views.push({ preset: "classic", theme: "light", lang, w: 1280, h: 800, langPass: true });
  let n = 0;
  for (const v of views) {
    const ctx = await browser.newContext({ viewport: { width: v.w, height: v.h } });
    await init(ctx, { lang: v.lang, theme: v.theme, preset: v.preset, motion: "full" });
    await post(`/api/deck/${P}/again`);
    await post(`/api/deck/${P}/decide`, { clip_id: d0.cards[0].id, decision: "pick" });
    const page = await open(ctx);
    await settle(page, 500);
    const tag = `${v.w}x${v.h} ${v.preset} ${v.theme} ${v.lang}`;
    let probs = await layoutProblems(page);
    if (shots && (n < 4 || probs.length)) await page.screenshot({ path: `${shots}/swipe-${tag.replace(/\s+/g, "-")}.png` });
    // the title options
    if (await page.locator('[data-testid="swipe-titles-btn"]:not([disabled])').count()) {
      await page.keyboard.press("ArrowUp");
      await settle(page, 350);
      probs = probs.concat((await layoutProblems(page)).map((p) => `titles: ${p}`));
      await page.keyboard.press("Escape");
    }
    // the drag hint stamps at full strength (long words like ÜBERSPRINGEN must fit)
    await page.evaluate(() => document.querySelector(".swp-card.depth-0")?.style.setProperty("--swp-p", "1"));
    probs = probs.concat((await layoutProblems(page)).filter((p) => p.includes("swp-stamp")).map((p) => `stamp: ${p}`));
    await page.evaluate(() => document.querySelector(".swp-card.depth-0")?.style.setProperty("--swp-p", "-1"));
    probs = probs.concat((await layoutProblems(page)).filter((p) => p.includes("swp-stamp")).map((p) => `stamp: ${p}`));
    await page.close();
    // the summary
    await decideAll();
    const p2 = await open(ctx);
    await p2.waitForSelector('[data-testid="swipe-summary"]');
    await settle(p2, 500);
    probs = probs.concat((await layoutProblems(p2)).map((p) => `summary: ${p}`));
    if (shots && (n < 4 || probs.length)) await p2.screenshot({ path: `${shots}/swipe-summary-${tag.replace(/\s+/g, "-")}.png` });
    const errs = p2.errors.concat(page.errors);
    check(probs.length === 0 && errs.length === 0, `layout ${tag}${probs.length ? ": " + probs.slice(0, 4).join("; ") : ""}${errs.length ? " errors: " + errs[0] : ""}`);
    await ctx.close();
    n++;
  }

  // reduced motion: a swipe fades (no flight, no rotation) and still decides
  for (const m of ["reduced", "off"]) {
    await post(`/api/deck/${P}/again`);
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    await init(ctx, { motion: m });
    const page = await open(ctx);
    const id0 = await topId(page);
    const seen = page.evaluate(
      (id) =>
        new Promise((res) => {
          const el = document.querySelector(`.swp-card[data-cid="${id}"]`);
          const tr = [];
          const t0 = performance.now();
          const look = () => {
            if (!el.isConnected || performance.now() - t0 > 600) return res(tr);
            tr.push(el.style.transform || "");
            requestAnimationFrame(look);
          };
          requestAnimationFrame(look);
        }),
      id0,
    );
    await page.keyboard.press("ArrowRight");
    const trs = await seen;
    await waitTop(page, id0);
    check(trs.every((x) => !x.includes("rotate") && !x.includes("translate")), `motion ${m}: the swipe fades without flying or turning`);
    check((await count(page)).replace(/\s/g, "") === `2/${d0.cards.length}`, `motion ${m}: the swipe still decided`);
    check(page.errors.length === 0, `motion ${m}: no page errors`);
    await ctx.close();
  }
  await post(`/api/deck/${P}/again`);
}

await restoreMotion();
await browser.close();
if (failures.length) {
  console.error(`\nswipe-check: ${failures.length} problem(s):\n - ${failures.join("\n - ")}`);
  process.exit(1);
}
say("all good");
