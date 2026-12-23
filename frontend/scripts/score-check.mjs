// 1.2.94 "Why this score?" in a real browser (Microsoft Edge where installed), on the project
// backend/tests/e2e/score_check.py builds (c01: LoL pentakill clip, 56 s; c02: a calm clip that needs context;
// m01: a clip made by hand that the AI has rated but you have not scored yet).
//   node frontend/scripts/score-check.mjs <app-url> <project-id> [shot-dir]
// Checks:
//   * nothing is asked while the panel is closed (no /score request), the cards still show the number
//   * the panel's points add up to the badge's number (board, Quick pick, share sheet)
//   * the summary says what the bars say (c02: weak opening + needs context; never "a strong opening")
//   * the suggestion: tapped, the clip's range changes, the score goes up to what it said; c02 has none
//   * the manual clip keeps "Manual" until "Score it", then shows the sum of its parts
//   * Esc / a click outside close the panel only (focus back on the badge; the Quick pick deck stays open)
//   * no long frames while the panel opens and closes; the Quick pick frame time is the same before and
//     after (the panel adds nothing while it is closed)
//   * axe clean with the panel open, 3 themes x light / dark, 12 languages, phone width: inside the window,
//     nothing cut off
// SCW_GIF=<dir>: only the frames of the docs GIF (docs/score-panel.gif).
import { createRequire } from "node:module";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { apiHeaders } from "./api-token.mjs";
import { boardAction, isolate } from "./fixture-state.mjs";

const req = createRequire(join(process.cwd(), "index.js"));
const { chromium } = req("playwright");
const AXE = readFileSync(req.resolve("axe-core/axe.min.js"), "utf8");
const [base, pid, shotDir] = process.argv.slice(2);
if (!base || !pid) {
  console.error("usage: node score-check.mjs <app-url> <project-id> [shot-dir]");
  process.exit(2);
}
if (shotDir) mkdirSync(shotDir, { recursive: true });
const GIF = process.env.SCW_GIF || "";
if (GIF) mkdirSync(GIF, { recursive: true });
const H = await apiHeaders(base);
const P = encodeURIComponent(pid);
const fx = await isolate(base, H, { mode: "easy", project: pid });
const failures = [];
const result = {};
const say = (m) => console.log(`[score] ${m}`);
const check = (ok, what) => {
  if (!ok) failures.push(what);
  say(`${ok ? "ok  " : "FAIL"} ${what}`);
};
const api = async (path, method = "GET", body) => {
  const r = await fetch(`${base}${path}`, { method, headers: { ...H, "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  return r.json();
};
const EN = Object.fromEntries(
  [...readFileSync(join(process.cwd(), "src/i18n/locales/en.ts"), "utf8").matchAll(/^\s*"([^"]+)":\s*"((?:[^"\\]|\\.)*)"/gm)].map((m) => [m[1], m[2]]),
);
const LANGS = ["en", "tr", "es", "pt", "de", "fr", "hu", "pl", "ru", "ar", "zh", "ja"];

const channel = process.env.LAYOUT_CHANNEL || (process.platform === "win32" ? "msedge" : undefined);
const browser = await chromium.launch({ ...(channel ? { channel } : {}), headless: true });

function personal(preset, theme) {
  return JSON.stringify({ p: { v: 1, preset, mode: theme, accent: null, titlebar: false, autofix: true, colors: { dark: {}, light: {} }, at: 0 } });
}
async function open({ lang = "en", theme = "light", preset = "classic", w = 1280, h = 800, motion = "full" } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, bypassCSP: true });
  await ctx.addInitScript(
    ([l, t, pr, m]) => {
      localStorage.setItem("cf-lang", l);
      localStorage.setItem("cf-lang-set", "1");
      localStorage.setItem("cf-theme", t);
      localStorage.setItem("sc-personal", pr);
      localStorage.setItem("sc-motion", m);
      sessionStorage.setItem("sc-splash-shown", "1");
    },
    [lang, theme, personal(preset, theme), motion],
  );
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const scoreReqs = [];
  page.on("request", (r) => /\/clips\/[^/]+\/score$/.test(new URL(r.url()).pathname) && scoreReqs.push(`${r.method()} ${r.url()}`));
  await page.goto(`${base}/#/p/${P}`, { waitUntil: "load" });
  await page.waitForSelector(".share-grid", { timeout: 30000 });
  for (let k = 0; k < 3 && (await page.locator(".modal-backdrop").count()); k++) await page.keyboard.press("Escape");
  return { ctx, page, errors, scoreReqs };
}
const card = (page, cid) => page.locator(`[data-clip="${cid}"]`);
const badge = (page, cid) => page.locator(`[data-scw-cid="${cid}"]`).first();
const panel = (page) => page.locator('[data-testid="scw-panel"]');
async function openPanel(page, cid) {
  await badge(page, cid).click();
  await panel(page).waitFor();
  await page.waitForFunction(() => {
    const p = document.querySelector('[data-testid="scw-panel"]');
    return p && !p.querySelector(".scw-loading") && getComputedStyle(p).visibility !== "hidden";
  });
}
async function panelInfo(page) {
  return page.evaluate(() => {
    const p = document.querySelector('[data-testid="scw-panel"]');
    const rows = [...p.querySelectorAll(".scw-part")].map((li) => ({ key: li.dataset.key, points: Number(li.dataset.points), value: Number(li.dataset.value), level: li.className }));
    const r = p.getBoundingClientRect();
    const cut = [...p.querySelectorAll("*:not(.sr-only)")].filter((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX !== "visible").map((e) => e.className);
    return {
      title: p.querySelector(".scw-title")?.textContent ?? "",
      rows,
      summary: p.querySelector('[data-testid="scw-summary"]')?.textContent ?? "",
      suggest: p.querySelector('[data-testid="scw-suggest"]')?.textContent ?? null,
      rect: { left: r.left, top: r.top, right: r.right, bottom: r.bottom },
      vw: document.documentElement.clientWidth,
      vh: window.innerHeight,
      cut,
      wide: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
      text: p.textContent,
    };
  });
}
const badgeNumber = async (page, cid) => Number((await badge(page, cid).innerText()).replace(/[^\d]/g, ""));
// frame times: requestAnimationFrame deltas while `during` runs
async function frames(page, during) {
  await page.evaluate(() => {
    window.__fr = [];
    window.__frOn = true;
    let last = performance.now();
    const f = (t) => {
      window.__fr.push(t - last);
      last = t;
      if (window.__frOn) requestAnimationFrame(f);
    };
    requestAnimationFrame(f);
  });
  await during();
  return page.evaluate(() => {
    window.__frOn = false;
    return window.__fr.slice(1);
  });
}
const pct = (xs, q) => {
  const s = [...xs].sort((a, b) => a - b);
  return s.length ? s[Math.min(s.length - 1, Math.floor(q * s.length))] : 0;
};

const PARTS = (process.env.SCW_PARTS || "board,quick,sheet,looks").split(",");
if (GIF) {
  // ---- the docs GIF: board -> hover the badge -> the panel -> tap the suggestion -> the new score
  const { ctx, page } = await open({ lang: "en", theme: "dark", w: 1280, h: 760 });
  let n = 0;
  const shot = async (repeat = 1) => {
    for (let i = 0; i < repeat; i++) await page.screenshot({ path: join(GIF, `gif-${String(n++).padStart(3, "0")}.png`) });
  };
  await page.waitForTimeout(800);
  await shot(3);
  await badge(page, "c01").hover();
  await page.waitForTimeout(150);
  await shot(1);
  await panel(page).waitFor();
  await page.waitForSelector('[data-testid="scw-suggest"]');
  await page.waitForTimeout(250);
  await shot(10);
  await page.locator('[data-testid="scw-suggest"]').hover();
  await shot(3);
  await page.locator('[data-testid="scw-suggest"]').click();
  await page.waitForFunction(() => !document.querySelector('[data-testid="scw-suggest"]') || document.querySelector('[data-testid="scw-suggest"]').disabled === false);
  await page.waitForTimeout(900);
  await shot(10);
  await ctx.close();
  await browser.close();
  say(`GIF frames: ${n}`);
  await fx.done(0);
}

// ================================================================ 1. the board: numbers, parts, summary
if (PARTS.includes("board")) {
  const { ctx, page, errors, scoreReqs } = await open({ lang: "en" });
  await page.waitForTimeout(1500);
  check(scoreReqs.length === 0, `nothing is asked while the panels are closed (${scoreReqs.length} score requests)`);
  for (const cid of ["c01", "c02"]) {
    const n = await badgeNumber(page, cid);
    await openPanel(page, cid);
    const info = await panelInfo(page);
    const sum = info.rows.reduce((a, r) => a + r.points, 0);
    check(sum === n, `${cid}: the parts add up to the badge (${info.rows.map((r) => `${r.key} ${r.points}`).join(", ")} = ${sum}, badge ${n})`);
    check(info.title.includes(String(n)), `${cid}: the panel's title says ${n}`);
    check(info.rows.length >= 6 && info.rows.length <= 7, `${cid}: ${info.rows.length} parts shown`);
    const why = await api(`/api/projects/${P}/clips/${cid}/score`);
    check(why.score === n, `${cid}: the server's sum (${why.score}) is the badge's number`);
    result[cid] = { score: n, parts: info.rows, summary: info.summary };
    if (cid === "c02") {
      check(info.summary.includes(EN["scw.w.standalone"]) && info.summary.includes(EN["scw.w.hook"]), `c02: the summary names the weak parts ("${info.summary}")`);
      check(!info.summary.includes(EN["scw.s.hook"]), "c02: a weak opening is never called strong");
      check(info.suggest === null, "c02: no suggestion (no trim or extend raises its score)");
      check(info.rows.some((r) => r.key === "standalone" && r.points < 0), "c02: the needs-context penalty is a minus row");
    } else {
      check(info.summary.includes(EN["scw.s.moment"]), `c01: the summary names the big moment ("${info.summary}")`);
      check(!!info.suggest, `c01: a suggestion is offered ("${info.suggest}")`);
    }
    await page.keyboard.press("Escape");
    await panel(page).waitFor({ state: "detached" });
    check(await badge(page, cid).evaluate((e) => e === document.activeElement), `${cid}: Esc closes the panel, focus back on the badge`);
  }
  check(scoreReqs.length === 2, `one request per opened panel (${scoreReqs.length})`);
  // a click outside closes it
  await openPanel(page, "c02");
  await page.mouse.click(5, 300);
  await panel(page).waitFor({ state: "detached" });
  check(true, "a click outside closes the panel");

  // ---- the suggestion raises the score
  const before = await api(`/api/projects/${P}/clips/c01/score`);
  const sug = before.suggestion;
  await openPanel(page, "c01");
  await page.locator('[data-testid="scw-suggest"]').click();
  await page.waitForFunction((want) => document.querySelector(".scw-title")?.textContent?.includes(String(want)), sug.score_after, { timeout: 15000 });
  const after = await api(`/api/projects/${P}/clips/c01/score`);
  check(after.start === sug.start && after.end === sug.end && after.end - after.start < before.end - before.start, `the suggestion changed the range (${before.start}-${before.end} -> ${after.start}-${after.end})`);
  check(after.score === sug.score_after && after.score > before.score, `the score went up as it said (${before.score} -> ${after.score}, +${sug.gain})`);
  const info = await panelInfo(page);
  check(info.rows.reduce((a, r) => a + r.points, 0) === after.score, "the new parts add up to the new score");
  await page.keyboard.press("Escape");
  await page.waitForFunction((want) => (document.querySelector('[data-scw-cid="c01"]')?.textContent ?? "").replace(/\D/g, "") === String(want), after.score, { timeout: 15000 });
  check(true, `the card shows the new score ${after.score}`);
  result.suggestion = { before: before.score, after: after.score, action: sug.action, range: [after.start, after.end] };
  // a score that went up has no more suggestion when nothing else raises it
  const again = await api(`/api/projects/${P}/clips/c01/score`);
  check(!again.suggestion || again.suggestion.gain >= 1, "a suggestion shown again would still raise the score");

  // ---- the manual clip: "Manual" until "Score it"
  check((await badge(page, "m01").innerText()).includes(EN["mc.badge"]), "m01 keeps its Manual badge");
  await openPanel(page, "m01");
  check(await page.locator('[data-testid="scw-score-it"]').isVisible(), "m01: the panel offers Score it");
  await page.locator('[data-testid="scw-score-it"]').click();
  await page.waitForSelector('[data-testid="scw-parts"]');
  const mi = await panelInfo(page);
  const mw = await api(`/api/projects/${P}/clips/m01/score`);
  check(mw.available && mi.rows.reduce((a, r) => a + r.points, 0) === mw.score, `m01: Score it shows the same parts (${mw.score})`);
  await page.keyboard.press("Escape");
  await page.waitForFunction((want) => (document.querySelector('[data-scw-cid="m01"]')?.textContent ?? "").replace(/\D/g, "") === String(want), mw.score, { timeout: 15000 });
  check(true, `m01's badge now shows ${mw.score}`);
  result.manual = mw.score;

  // ---- frames while the panel opens and closes (click = no hover delay)
  const fr = await frames(page, async () => {
    for (let i = 0; i < 6; i++) {
      await badge(page, "c02").click();
      await panel(page).waitFor();
      await page.waitForTimeout(250);
      await page.keyboard.press("Escape");
      await panel(page).waitFor({ state: "detached" });
      await page.waitForTimeout(150);
    }
  });
  const long = fr.filter((d) => d > 50);
  result.panel_frames = { n: fr.length, p50: +pct(fr, 0.5).toFixed(1), p95: +pct(fr, 0.95).toFixed(1), max: +Math.max(...fr).toFixed(1), over50: long.length };
  check(long.length === 0, `no long frame while the panel opens / closes 6x (${JSON.stringify(result.panel_frames)})`);
  check(errors.length === 0, `no page errors (${errors.join(" | ").slice(0, 300)})`);
  if (shotDir) await page.screenshot({ path: join(shotDir, "score-board.png") });
  await ctx.close();
}

// ================================================================ 2. Quick pick: frame time, badge, Esc
if (PARTS.includes("quick")) {
  await api(`/api/deck/${P}/again`, "POST");
  const { ctx, page, errors, scoreReqs } = await open({ lang: "en", theme: "dark" });
  await boardAction(page, "swipe-open");
  await page.waitForSelector(".swp-card.depth-0");
  await page.waitForTimeout(1200);
  const A = await frames(page, () => page.waitForTimeout(3000));
  check(scoreReqs.length === 0, "Quick pick: nothing is asked while the panel is closed");
  const b = page.locator('[data-testid="swipe-score"]');
  check(await b.isVisible(), "Quick pick: the card shows its score badge");
  const n = Number((await b.innerText()).replace(/\D/g, ""));
  const B = await frames(page, async () => {
    await b.click();
    await panel(page).waitFor();
    await page.waitForTimeout(1500);
  });
  const info = await panelInfo(page);
  check(info.rows.reduce((a, r) => a + r.points, 0) === n, `Quick pick: the parts add up to the badge (${n})`);
  await page.keyboard.press("Escape");
  await panel(page).waitFor({ state: "detached" });
  check(await page.locator(".swp-card.depth-0").isVisible(), `Quick pick: Esc closed the panel, the deck stays open (deck ${await page.locator(".swp").count()})`);
  await page.waitForTimeout(600);
  const C = await frames(page, () => page.waitForTimeout(3000));
  result.quickpick_frames = {
    closed_before: { p50: +pct(A, 0.5).toFixed(1), p95: +pct(A, 0.95).toFixed(1) },
    open: { p50: +pct(B, 0.5).toFixed(1), p95: +pct(B, 0.95).toFixed(1), max: +Math.max(...B).toFixed(1) },
    closed_after: { p50: +pct(C, 0.5).toFixed(1), p95: +pct(C, 0.95).toFixed(1) },
  };
  const q = result.quickpick_frames;
  check(Math.abs(q.closed_after.p95 - q.closed_before.p95) <= 4 && Math.abs(q.closed_after.p50 - q.closed_before.p50) <= 2,
    `Quick pick frame time unchanged by the panel (${JSON.stringify(q)})`);
  check(q.open.p95 <= q.closed_before.p95 + 8 && B.filter((d) => d > 50).length === 0, "Quick pick: no long frames while the panel is open");
  check(errors.length === 0, `Quick pick: no page errors (${errors.join(" | ").slice(0, 300)})`);
  if (shotDir) await page.screenshot({ path: join(shotDir, "score-quickpick.png") });
  await ctx.close();
}

// ================================================================ 3. the share sheet's badge
if (PARTS.includes("sheet")) {
  const { ctx, page } = await open({ lang: "en" });
  // 1.2.102: the card has no Share button any more; one clip's share sheet opens from Edit -> Share
  await card(page, "c02").locator('[data-testid="sh-edit-open"]').click();
  await page.locator('[data-testid="ces-share"]').click();
  await page.waitForSelector(".modal-share", { timeout: 15000 });
  await page.waitForSelector('[data-testid="shs-score"]', { timeout: 15000 }).catch(() => {});
  if (await page.locator('[data-testid="shs-score"]').count()) {
    const n = Number((await page.locator('[data-testid="shs-score"]').innerText()).replace(/\D/g, ""));
    await page.locator('[data-testid="shs-score"]').click();
    await panel(page).waitFor();
    await page.waitForSelector('[data-testid="scw-parts"]');
    const info = await panelInfo(page);
    check(info.rows.reduce((a, r) => a + r.points, 0) === n, `share sheet: the parts add up to the badge (${n})`);
    await page.keyboard.press("Escape");
    await panel(page).waitFor({ state: "detached" });
    check(await page.locator(".modal-share").isVisible(), "share sheet: Esc closed the panel only");
  } else check(false, "share sheet: the score badge is shown next to Edit the cut");
  await ctx.close();
}

// ================================================================ 4. axe + themes, languages, phone
for (const preset of PARTS.includes("looks") ? ["classic", "ocean", "contrast"] : []) {
  for (const theme of ["light", "dark"]) {
    const { ctx, page } = await open({ lang: "tr", theme, preset, motion: "off" });
    await openPanel(page, "c02");
    await page.addScriptTag({ content: AXE });
    const res = await page.evaluate(async () => {
      // eslint-disable-next-line no-undef
      const r = await axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] } });
      return r.violations.filter((v) => v.id !== "region").map((v) => `${v.id}: ${v.nodes.slice(0, 2).map((x) => x.target.join(" ")).join(", ")}`);
    });
    check(res.length === 0, `axe clean with the panel open, ${preset} ${theme} (${res.join(" | ")})`);
    const info = await panelInfo(page);
    check(info.rect.left >= 0 && info.rect.right <= info.vw && info.rect.bottom <= info.vh && !info.cut.length, `${preset} ${theme}: the panel fits, nothing cut off (${JSON.stringify({ r: info.rect, vw: info.vw, vh: info.vh, cut: info.cut })})`);
    if (shotDir) await panel(page).screenshot({ path: join(shotDir, `score-panel-${preset}-${theme}.png`) });
    await ctx.close();
  }
}
for (const lang of PARTS.includes("looks") ? LANGS : []) {
  const { ctx, page, errors } = await open({ lang, motion: "off" });
  await openPanel(page, "c02");
  const info = await panelInfo(page);
  const ok = info.rect.left >= 0 && info.rect.right <= info.vw + 0.5 && info.rect.bottom <= info.vh + 0.5 && !info.cut.length && !info.wide;
  check(ok && !/scw\.|signal\./.test(info.text) && info.summary.length > 5, `${lang}: the panel fits, is translated, has a summary (${JSON.stringify({ r: info.rect, vw: info.vw, vh: info.vh, cut: info.cut, wide: info.wide, raw: (info.text.match(/(scw|signal)\.[a-z_.]+/) || [])[0] })})`);
  check(!errors.length, `${lang}: no page errors`);
  if (shotDir && (lang === "ar" || lang === "ja" || lang === "de")) await panel(page).screenshot({ path: join(shotDir, `score-panel-${lang}.png`) });
  await ctx.close();
}
if (PARTS.includes("looks")) {
  const { ctx, page } = await open({ lang: "tr", w: 390, h: 844, motion: "off" });
  await openPanel(page, "c02");
  const info = await panelInfo(page);
  check(info.rect.left >= 0 && info.rect.right <= info.vw + 0.5 && info.rect.bottom <= info.vh + 0.5 && !info.cut.length && !info.wide, `phone width: the panel fits the screen (${JSON.stringify({ r: info.rect, vw: info.vw, vh: info.vh, cut: info.cut, wide: info.wide })})`);
  if (shotDir) await page.screenshot({ path: join(shotDir, "score-phone.png") });
  await ctx.close();
}

await browser.close();
console.log(`SCORE_RESULT=${JSON.stringify(result)}`);
if (failures.length) {
  console.log(`[score] ${failures.length} check(s) failed:\n - ${failures.join("\n - ")}`);
  await fx.done(1);
}
say("all checks passed");
await fx.done(0);
