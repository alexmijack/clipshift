// 1.2.93 Match timeline, in a real browser (backend/tests/e2e/timeline_check.py runs it on a fixture server).
//
//   node frontend/scripts/timeline-check.mjs <base-url> <project-id> <long-project-id> <no-game-project-id> [shots]
//   env TL_EVENTS = the fixture's LoL events as JSON [[t, kind, side], ...]
//
// flow     every LoL mark at its second (±1 s), the tooltip ("Pentakill — 0:33 (Viktor)"), a click jumps a few
//          seconds before the moment, "Clip from here" fills the server's range into the manual clip editor and
//          saving makes the clip (the harness then waits for its render); filters ("Only my events", kinds)
// keys     N / P and the arrow keys walk the marks (the live region reads them), +/- zoom
// nogame   a project without match data: the timeline works (clips, peaks, marks), no game lane, no error
// long     3 hours, 500 events: marks are grouped at full width, zoom / scroll stay smooth (frame times measured)
// layout   axe (WCAG 2.1 A/AA) on the timeline in 3 presets x dark / light, 1280x800 + 1920x1080, reduced motion,
//          12 languages: nothing cut off, no sideways scroll
// Prints TL_RESULT={...}; exit code 1 on any problem.
import { apiHeaders } from "./api-token.mjs";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const req = createRequire(join(process.cwd(), "index.js"));
const { chromium } = req("playwright");
const AXE = readFileSync(req.resolve("axe-core/axe.min.js"), "utf8");
const [base, pid, longPid, noGamePid, shotDir] = process.argv.slice(2);
if (!base || !pid || !longPid || !noGamePid) throw new Error("usage: timeline-check.mjs <base> <pid> <long-pid> <nogame-pid> [shots]");
if (shotDir) mkdirSync(shotDir, { recursive: true });
const H = await apiHeaders(base);
const EVENTS = JSON.parse(process.env.TL_EVENTS || "[]");
const PARTS = (process.env.TL_PARTS || "flow,keys,nogame,long,layout").split(",");
const problems = [];
const result = {};
const bad = (m) => {
  problems.push(m);
  console.log(`  PROBLEM: ${m}`);
};

const browser = await chromium.launch({ channel: process.env.TL_CHANNEL || "msedge", headless: true });
await (await browser.newContext()).request.put(`${base}/api/easy/settings`, { data: { mode: "easy" }, headers: H });

async function open(project, { w = 1280, h = 800, lang = "en", theme = "light", preset = "classic", motion = "off", lose = 0 } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, bypassCSP: true, reducedMotion: motion === "reduced" ? "reduce" : "no-preference" });
  await ctx.addInitScript(([l, t, pr, mo]) => {
    localStorage.setItem("cf-lang", l);
    localStorage.setItem("cf-lang-set", "1");
    localStorage.setItem("cf-theme", t);
    localStorage.setItem("sc-personal", JSON.stringify({ p: { v: 1, preset: pr, mode: t, accent: null, titlebar: false, autofix: true, colors: { dark: {}, light: {} }, at: 0 } }));
    localStorage.setItem("sc-motion", mo);
    sessionStorage.setItem("sc-splash-shown", "1");
  }, [lang, theme, preset, motion]);
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && !/Failed to load resource|net::ERR|404/.test(m.text()) && errors.push(m.text()));
  // 1.2.112: the first two answers of the timeline get lost (a busy PC): the section must come all the same
  let lost = lose;
  if (lose)
    await page.route("**/timeline", (r) => {
      if (lost-- > 0) return r.abort();
      return r.continue();
    });
  await page.goto(`${base}/#/p/${encodeURIComponent(project)}`, { waitUntil: "load" });
  // 1.2.102: the full video + match timeline is folded under the clips: open it like a user does
  await page.waitForSelector('[data-testid="ez-match-fold"]', { state: "attached", timeout: 30000 });
  await page.evaluate(() => (document.querySelector('[data-testid="ez-match-fold"]').open = true));
  await page.waitForSelector('[data-testid="match-timeline"] [data-testid="tl-strip"]', { timeout: 30000 });
  await page.waitForTimeout(500);
  if (!(await page.locator('[data-testid="match-timeline"]').count())) // say why it went (1.2.99: a failed video load hid it)
    console.log(`  the timeline left the page: ${await page.evaluate(() => JSON.stringify({ ez: !!document.querySelector("[data-testid='ez-match']"), err: window.__matchVideoError, hash: location.hash }))}`);
  await page.locator('[data-testid="match-timeline"]').scrollIntoViewIfNeeded();
  return { ctx, page, errors };
}

/** t of each mark from its place on the strip (what the eye sees) and from its data */
const placed = (page, sel) =>
  page.evaluate((sel) => {
    const strip = document.querySelector('[data-testid="tl-strip"]');
    const [a, b] = strip.dataset.view.split(",").map(Number);
    const w = Number(strip.dataset.width);
    const sr = strip.getBoundingClientRect();
    return [...document.querySelectorAll(sel)].map((el) => {
      const r = el.getBoundingClientRect();
      const cx = r.left + r.width / 2 - sr.left;
      return { t: Number(el.dataset.t), seen: a + (cx / w) * (b - a), cls: el.className, label: el.getAttribute("aria-label"), ids: el.dataset.ids };
    });
  }, sel);

const vtime = (page) => page.evaluate(() => document.querySelector(".ez-match-video")?.currentTime ?? -1);

// ------------------------------------------------------------------ flow
if (PARTS.includes("flow")) {
  console.log("flow");
  const { ctx, page, errors } = await open(pid);
  const marks = await placed(page, ".lane-game .mtl-mark:not(.is-group)");
  for (const [t, kind, side] of EVENTS) {
    const m = marks.find((x) => Math.abs(x.t - t) <= 1 && x.cls.includes(`k-${kind}`) && x.cls.includes(`s-${side}`));
    if (!m) bad(`no ${side} ${kind} mark at ${t} s`);
    else if (Math.abs(m.seen - t) > 1) bad(`${kind} at ${t} s is drawn at ${m.seen.toFixed(2)} s`);
  }
  console.log(`  ${marks.length} game marks placed, ${EVENTS.length} expected`);
  const penta = page.locator(".lane-game .mtl-mark.k-multikill.s-me").first();
  await penta.hover();
  const tip = await page.locator('[data-testid="tl-tip"]').textContent({ timeout: 3000 }).catch(() => "");
  if (!/Pentakill/.test(tip) || !/0:33/.test(tip) || !/Viktor/.test(tip)) bad(`tooltip "${tip}"`);
  console.log(`  tooltip: ${tip}`);
  await penta.click();
  await page.waitForTimeout(400);
  const t1 = await vtime(page);
  if (Math.abs(t1 - (33.2 - 3)) > 0.35) bad(`a click on the pentakill (33.2 s) went to ${t1.toFixed(2)} s, not 3 s before it`);
  console.log(`  click -> video at ${t1.toFixed(2)} s`);
  if (shotDir) await page.locator('[data-testid="match-timeline"]').screenshot({ path: join(shotDir, "tl-flow.png") });
  // the range the server fills in for this moment
  const want = await (await page.request.post(`${base}/api/projects/${encodeURIComponent(pid)}/timeline/range`, { data: { t: 33.2, kind: "multikill", start: 29.0 }, headers: H })).json();
  await page.locator('[data-testid="tl-clip-here"]').click();
  await page.waitForSelector('[data-testid="ce-start"]', { timeout: 15000 });
  await page.waitForTimeout(600);
  const clock = (s) => {
    const m = /^(?:(\d+):)?(\d+):(\d+(?:\.\d)?)$/.exec(s.trim());
    return m ? Number(m[1] || 0) * 3600 + Number(m[2]) * 60 + Number(m[3]) : NaN;
  };
  const s0 = clock(await page.locator('[data-testid="ce-start"]').inputValue());
  const e0 = clock(await page.locator('[data-testid="ce-end"]').inputValue());
  if (Math.abs(s0 - want.start) > 0.06 || Math.abs(e0 - want.end) > 0.06) bad(`editor range ${s0}-${e0}, server ${want.start}-${want.end}`);
  if (want.start > 29.0 - 5 || want.end < 33.2) bad(`range ${want.start}-${want.end} misses the build-up / the moment`);
  console.log(`  Clip from here -> editor ${s0}-${e0} (server ${want.start}-${want.end})`);
  result.range = want;
  await page.locator('[data-testid="ce-save"]').click();
  await page.waitForFunction(() => !document.querySelector('[data-testid="ce-start"]'), null, { timeout: 30000 }).catch(() => bad("the manual clip was not saved"));
  await page.waitForTimeout(800);
  const proj = await (await page.request.get(`${base}/api/projects/${encodeURIComponent(pid)}`)).json();
  const made = (proj.highlights?.candidates ?? []).find((c) => c.manual && Math.abs(c.start - want.start) < 0.06 && Math.abs(c.end - want.end) < 0.06);
  if (!made) bad("no manual clip with the filled-in range");
  else result.clip = made.id;
  console.log(`  manual clip: ${made?.id ?? "-"}`);
  for (let k = 0; k < 3 && (await page.locator(".modal-backdrop").count()); k++) await page.keyboard.press("Escape");
  await page.waitForTimeout(400);
  // filters
  await page.locator('[data-testid="tl-mine"]').check();
  await page.waitForTimeout(200);
  const others = await page.locator(".lane-game .mtl-mark.s-ally, .lane-game .mtl-mark.s-enemy").count();
  const mine = await page.locator(".lane-game .mtl-mark.s-me").count();
  if (others || !mine) bad(`"Only my events": ${mine} mine, ${others} of others still shown`);
  await page.locator('[data-testid="tl-mine"]').uncheck();
  await page.locator('[data-testid="tl-filter-kill"]').click();
  await page.waitForTimeout(200);
  if (await page.locator(".lane-game .mtl-mark.k-kill").count()) bad("the Kill filter did not hide the kills");
  if ((await page.locator('[data-testid="tl-filter-kill"]').getAttribute("aria-pressed")) !== "false") bad("the Kill chip is not aria-pressed=false");
  await page.locator('[data-testid="tl-filter-kill"]').click();
  console.log(`  filters: only mine ${mine} marks, kill chip toggles`);
  if (errors.length) bad(`page errors: ${errors.slice(0, 3).join(" | ")}`);
  await ctx.close();
}

// ------------------------------------------------------------------ keys
if (PARTS.includes("keys")) {
  console.log("keys");
  const { ctx, page, errors } = await open(pid);
  await page.locator(".lane-game .mtl-mark").first().focus();
  const order = (await placed(page, ".mtl-lane .mtl-mark")).map((m) => m.t).sort((x, y) => x - y);
  const seen = [];
  for (let i = 0; i < 4; i++) {
    await page.keyboard.press("n");
    await page.waitForTimeout(250);
    seen.push({ live: await page.locator('[data-testid="tl-live"]').textContent(), t: await vtime(page), focus: await page.evaluate(() => document.activeElement?.dataset?.t ?? null) });
  }
  const ts = seen.map((s) => s.t);
  if (!ts.every((t, i) => i === 0 || t > ts[i - 1])) bad(`N did not move forward: ${ts.map((t) => t.toFixed(1)).join(", ")}`);
  if (seen.some((s) => !s.live)) bad("the live region stays empty after N");
  if (seen.some((s) => s.focus == null)) bad("the focus did not follow N to the mark");
  await page.keyboard.press("p");
  await page.waitForTimeout(250);
  const back = await vtime(page);
  if (!(back < ts[3])) bad(`P did not go back (${back} >= ${ts[3]})`);
  await page.keyboard.press("ArrowRight");
  await page.waitForTimeout(250);
  if (!((await vtime(page)) > back)) bad("ArrowRight on a mark did not move to the next one");
  const v0 = await page.locator('[data-testid="tl-strip"]').getAttribute("data-view");
  await page.keyboard.press("+");
  await page.waitForTimeout(200);
  const v1 = await page.locator('[data-testid="tl-strip"]').getAttribute("data-view");
  if (v0 === v1) bad("+ did not zoom in");
  await page.keyboard.press("0");
  console.log(`  N x4: ${seen.map((s) => s.live).join(" / ")}`);
  console.log(`  marks on the strip: ${order.length}`);
  if (errors.length) bad(`page errors: ${errors.slice(0, 3).join(" | ")}`);
  await ctx.close();
}

// ------------------------------------------------------------------ no game data
if (PARTS.includes("nogame")) {
  console.log("nogame");
  const { ctx, page, errors } = await open(noGamePid, { lose: 2 });
  const lanes = await page.locator(".lane-game").count();
  const mineBox = await page.locator('[data-testid="tl-mine"]').count();
  const voice = await page.locator(".lane-voice .mtl-mark").count();
  const clips = await page.locator(".lane-clips .mtl-clip").count();
  if (lanes || mineBox) bad("a project without match data shows the game layer");
  if (!voice || !clips) bad(`no-game timeline: ${voice} peaks, ${clips} clips`);
  if (await page.locator(".notice-danger, [role=alert]").count()) bad("an error is shown on the no-game timeline");
  await page.locator(".lane-voice .mtl-mark").first().click();
  await page.waitForTimeout(300);
  if (!(await page.locator('[data-testid="tl-live"]').textContent())) bad("no-game: a click on a peak says nothing");
  if (errors.length) bad(`page errors: ${errors.slice(0, 3).join(" | ")}`);
  if (shotDir) await page.locator('[data-testid="match-timeline"]').screenshot({ path: join(shotDir, "tl-nogame.png") });
  console.log(`  ${voice} peaks, ${clips} clips, no game lane`);
  await ctx.close();
}

// ------------------------------------------------------------------ 3 hours, 500 events
if (PARTS.includes("long")) {
  console.log("long");
  const { ctx, page, errors } = await open(longPid, { w: 1280, h: 800 });
  const data = await (await page.request.get(`${base}/api/projects/${encodeURIComponent(longPid)}/timeline`)).json();
  const total = data.events.length + data.peaks.length + data.markers.length;
  const dom = await page.locator(".mtl-lane .mtl-mark").count();
  const groups = await page.locator(".mtl-lane .mtl-mark.is-group").count();
  const inGroups = await page.evaluate(() => [...document.querySelectorAll(".mtl-mark.is-group")].reduce((n, el) => n + el.dataset.ids.split(" ").length, 0));
  console.log(`  ${data.duration} s, ${data.events.length} events + ${data.peaks.length} peaks + ${data.markers.length} marks -> ${dom} buttons (${groups} groups holding ${inGroups})`);
  if (data.duration < 3 * 3600 - 1 || data.events.length < 500) bad("the long fixture is not 3 h / 500 events");
  if (!groups || dom > 220) bad(`grouping: ${dom} buttons, ${groups} groups at full width`);
  // overlapping marks: no two buttons of a lane closer than they are wide
  const overlap = await page.evaluate(() => {
    let n = 0;
    for (const lane of document.querySelectorAll(".mtl-lane")) {
      const xs = [...lane.querySelectorAll(".mtl-mark")].map((el) => el.getBoundingClientRect().left).sort((a, b) => a - b);
      for (let i = 1; i < xs.length; i++) if (xs[i] - xs[i - 1] < 12) n++;
    }
    return n;
  });
  if (overlap) bad(`${overlap} marks overlap at full width`);
  // smoothness: frame times while zooming in / out and scrolling
  await page.evaluate(() => {
    window.__frames = [];
    let last = performance.now();
    const tick = (now) => {
      window.__frames.push(now - last);
      last = now;
      if (window.__frames.length < 100000) window.__raf = requestAnimationFrame(tick);
    };
    window.__raf = requestAnimationFrame(tick);
  });
  const strip = page.locator('[data-testid="tl-strip"]');
  const box = await strip.boundingBox();
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height / 2);
  const t0 = Date.now();
  for (let i = 0; i < 12; i++) {
    await page.keyboard.down("Control");
    await page.mouse.wheel(0, -120);
    await page.keyboard.up("Control");
    await page.waitForTimeout(40);
  }
  for (let i = 0; i < 30; i++) {
    await page.keyboard.down("Shift");
    await page.mouse.wheel(0, 120);
    await page.keyboard.up("Shift");
    await page.waitForTimeout(30);
  }
  const scroll = page.locator('[data-testid="tl-scroll"]');
  if (await scroll.count()) {
    await scroll.focus();
    for (let i = 0; i < 20; i++) {
      await page.keyboard.press("ArrowRight");
      await page.waitForTimeout(25);
    }
  } else bad("no scroll bar on a zoomed strip");
  for (let i = 0; i < 12; i++) {
    await page.keyboard.down("Control");
    await page.mouse.wheel(0, 120);
    await page.keyboard.up("Control");
    await page.waitForTimeout(40);
  }
  const ms = Date.now() - t0;
  const frames = await page.evaluate(() => {
    cancelAnimationFrame(window.__raf);
    return window.__frames.slice(2);
  });
  const sorted = [...frames].sort((a, b) => a - b);
  const p95 = sorted[Math.floor(sorted.length * 0.95)] ?? 0;
  const worst = sorted[sorted.length - 1] ?? 0;
  const mean = frames.reduce((s, x) => s + x, 0) / Math.max(1, frames.length);
  console.log(`  ${frames.length} frames in ${ms} ms of zoom / scroll: mean ${mean.toFixed(1)} ms, p95 ${p95.toFixed(1)} ms, worst ${worst.toFixed(1)} ms`);
  result.long = { frames: frames.length, mean: +mean.toFixed(2), p95: +p95.toFixed(2), worst: +worst.toFixed(2), buttons: dom, groups, total };
  if (p95 > 34) bad(`frame time p95 ${p95.toFixed(1)} ms while zooming / scrolling (more than 30 fps)`);
  // a click on a group zooms into it
  const fit = page.locator('[data-testid="tl-zoom-fit"]');
  if (await fit.isEnabled()) await fit.click(); // (disabled = the whole video is already in view)
  await page.waitForTimeout(200);
  const before = await strip.getAttribute("data-view");
  await page.locator(".mtl-lane .mtl-mark.is-group").first().click();
  await page.waitForTimeout(200);
  if ((await strip.getAttribute("data-view")) === before) bad("a click on a group did not zoom into it");
  if (shotDir) await page.locator('[data-testid="match-timeline"]').screenshot({ path: join(shotDir, "tl-long.png") });
  if (errors.length) bad(`page errors: ${errors.slice(0, 3).join(" | ")}`);
  await ctx.close();
}

// ------------------------------------------------------------------ layout + axe
async function axeOn(page, tag) {
  await page.addScriptTag({ content: AXE });
  const res = await page.evaluate(async () => {
    // eslint-disable-next-line no-undef
    const r = await axe.run({ include: [['[data-testid="match-timeline"]']] }, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] } });
    return r.violations.map((v) => ({ id: v.id, n: v.nodes.length, target: v.nodes.slice(0, 2).map((x) => x.target.join(" ")), why: v.nodes[0]?.failureSummary?.slice(0, 200) }));
  });
  const v = res.filter((x) => x.id !== "region");
  if (v.length) bad(`axe ${tag}: ${JSON.stringify(v)}`);
}
async function fits(page, tag) {
  const m = await page.evaluate(() => {
    const s = document.querySelector('[data-testid="match-timeline"]');
    const r = s.getBoundingClientRect();
    const out = [...s.querySelectorAll("button, label, .mtl-title, .mtl-now, .mtl-hint")].filter((el) => {
      const b = el.getBoundingClientRect();
      return b.width > 0 && (b.right > r.right + 1 || b.left < r.left - 1);
    }).map((el) => el.className || el.tagName);
    const clipped = [...s.querySelectorAll(".mtl-chip, .mtl-foot .btn, .mtl-title")].filter((el) => el.scrollWidth > el.clientWidth + 2).map((el) => el.textContent);
    return { sw: document.documentElement.scrollWidth, iw: innerWidth, out, clipped };
  });
  if (m.sw > m.iw + 1) bad(`${tag}: the page scrolls sideways (${m.sw} > ${m.iw})`);
  if (m.out.length) bad(`${tag}: outside the timeline: ${m.out.slice(0, 3).join(", ")}`);
  if (m.clipped.length) bad(`${tag}: cut-off text: ${m.clipped.slice(0, 3).join(" | ")}`);
}
if (PARTS.includes("layout")) {
  console.log("layout");
  let n = 0;
  for (const preset of ["classic", "ocean", "contrast"])
    for (const theme of ["light", "dark"]) {
      const { ctx, page } = await open(pid, { preset, theme });
      await page.locator(".lane-game .mtl-mark.k-multikill").first().hover();
      await axeOn(page, `${preset} ${theme}`);
      await fits(page, `${preset} ${theme} 1280x800`);
      if (shotDir) await page.locator('[data-testid="match-timeline"]').screenshot({ path: join(shotDir, `tl-${preset}-${theme}.png`) });
      await ctx.close();
      n++;
    }
  for (const [w, h] of [[1280, 800], [1920, 1080]])
    for (const motion of ["reduced", "full"]) {
      const { ctx, page } = await open(pid, { w, h, motion });
      await page.keyboard.press("+");
      await fits(page, `${w}x${h} motion ${motion}`);
      await axeOn(page, `${w}x${h} ${motion}`);
      await ctx.close();
      n++;
    }
  for (const lang of ["en", "tr", "de", "es", "fr", "pt", "hu", "pl", "ru", "ar", "zh", "ja"])
    for (const [w, h] of [[1280, 800], [1920, 1080]]) {
      const { ctx, page, errors } = await open(pid, { w, h, lang });
      const title = await page.locator(".mtl-title").textContent();
      if (lang !== "en" && /Match timeline/.test(title)) bad(`${lang}: the timeline title is not translated`);
      await fits(page, `${lang} ${w}x${h}`);
      if (lang === "ar" || lang === "ja") await axeOn(page, `${lang} ${w}x${h}`);
      if (errors.length) bad(`${lang}: page errors ${errors.slice(0, 2).join(" | ")}`);
      if (shotDir && w === 1280) await page.locator('[data-testid="match-timeline"]').screenshot({ path: join(shotDir, `tl-lang-${lang}.png`) });
      await ctx.close();
      n++;
    }
  console.log(`  ${n} views`);
}

// ------------------------------------------------------------------ the docs GIF (timeline + live preview)
if (PARTS.includes("gif")) {
  console.log("gif");
  const { ctx, page } = await open(pid, { w: 1280, h: 800, theme: "dark" });
  let n = 0;
  const shot = async (k = 1) => {
    for (let i = 0; i < k; i++) await page.screenshot({ path: join(shotDir, `gif-${String(n++).padStart(3, "0")}.png`) });
  };
  await page.evaluate(() => document.querySelector('[data-testid="match-timeline"]').scrollIntoView({ block: "end" }));
  await page.waitForTimeout(300);
  await shot(3);
  for (const sel of [".k-first_blood", ".k-dragon", ".k-multikill.s-me", ".k-baron"]) {
    await page.locator(`.lane-game .mtl-mark${sel}`).first().hover();
    await page.waitForTimeout(150);
    await shot(3);
  }
  await page.locator(".lane-game .mtl-mark.k-multikill.s-me").first().click();
  await page.waitForTimeout(400);
  await shot(3);
  await page.locator('[data-testid="tl-mine"]').check();
  await page.waitForTimeout(200);
  await shot(3);
  await page.locator('[data-testid="tl-mine"]').uncheck();
  await page.locator(".lane-game .mtl-mark.k-multikill.s-me").first().click();
  await page.locator('[data-testid="tl-clip-here"]').click();
  await page.waitForSelector('[data-testid="ce-start"]');
  await page.waitForTimeout(900);
  await shot(5);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(300);
  if (await page.locator('[data-testid="ce-leave"]').count()) await page.locator('[data-testid="ce-leave"]').click();
  await page.waitForTimeout(300);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.locator('[data-testid="share-more"]').click(); // 1.2.102: Quick pick is in the "More" menu
  await page.locator('[data-testid="swipe-open"]').click();
  await page.waitForSelector('[data-testid="swipe-stack"]');
  for (let i = 0; i < 14 && !(await page.locator('.swp-card.depth-0 [data-testid="swipe-live"][data-live="ready"]').count()); i++) {
    await page.keyboard.press("ArrowLeft");
    await page.waitForTimeout(500);
  }
  await page.waitForTimeout(600);
  for (let i = 0; i < 12; i++) {
    await shot();
    await page.waitForTimeout(220);
  }
  await page.keyboard.press("Escape");
  console.log(`  ${n} frames`);
  await ctx.close();
}

await browser.close();
console.log(`TL_RESULT=${JSON.stringify(result)}`);
if (problems.length) {
  console.log(`\n${problems.length} problem(s):\n- ${problems.join("\n- ")}`);
  process.exit(1);
}
console.log("\nMatch timeline OK.");
