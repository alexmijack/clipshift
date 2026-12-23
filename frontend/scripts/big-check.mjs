// 1.2.119 Easy mode ("Kolay mod", Settings): with it on, every screen of the simple view has letters of 16 px or more and
// buttons of 48 px or more, nothing is wider than the window and nothing is cut off.
//   node frontend/scripts/big-check.mjs <app-url> <project-id> [shot-dir]      (the layout fixture's server)
// BIG_OFF=1: the same screens with the switch off, only pictures + numbers (the audit / "looks like before" pictures).
import { createRequire } from "node:module";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { apiHeaders } from "./api-token.mjs";
import { isolate } from "./fixture-state.mjs";

const req = createRequire(join(process.cwd(), "index.js"));
const { chromium } = req("playwright");
const [base, pid, shots] = process.argv.slice(2);
const OFF = process.env.BIG_OFF === "1";
const LANGS = (process.env.BIG_LANGS || "tr,de,ar").split(",");
const SIZES = (process.env.BIG_SIZES || "1280x800,1024x700,390x844").split(",").map((s) => s.split("x").map(Number));
const ONLY = process.env.BIG_SCREENS?.split(",");
if (shots) mkdirSync(shots, { recursive: true });
const P = encodeURIComponent(pid);
const SL = "slideshow_layout-check-0001";
const id = (x) => `[data-testid="${x}"]`;
/** name, address, what has to be there, clicks that open something */
export const SCREENS = [
  ["home", "#/", ".ez-create"],
  ["board", `#/p/${P}`, ".share-grid"],
  ["board-more", `#/p/${P}`, ".share-grid", id("share-more")],
  ["clip-edit", `#/p/${P}`, ".share-grid", id("sh-edit-open")],
  ["quick-pick", `#/p/${P}`, ".share-grid", id("share-more"), id("swipe-open")],
  ["timeline", `#/p/${P}`, ".share-grid", `${id("ez-match-fold")} > summary`],
  ["long-video", `#/p/${P}`, id("long-card"), id("lv-edit")],
  ["share-sheet", `#/p/${P}`, ".share-grid", ".share-go"],
  ["library", "#/library", ".ez-tabs"],
  ["history", "#/history", ".history-page .history-tools"],
  ["settings", "#/settings", ".ez-settings"],
  ["settings-advanced", "#/settings?advanced=1", ".ez-advanced-body"],
  ["updates", "#/updates", ".updates-item"],
  ["trash", "#/trash", ".trash-usage"],
  ["slideshows", "#/slideshow", ".ss-recent"],
  ["slideshow", `#/slideshow/${SL}`, ".ss-grid"],
  ["slideshow-share", "#/slideshow/slideshow_layout-check-0002", id("sl-share")],
].filter((s) => !ONLY || ONLY.includes(s[0]));

const look = () => {
  const small = new Map(), low = new Map(), cut = [];
  const seen = (el) => {
    const b = el.getBoundingClientRect();
    if (b.width < 2 || b.height < 2) return null;
    if (!el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return null;
    return b;
  };
  const name = (el) => `${el.tagName.toLowerCase()}.${[...el.classList].slice(0, 2).join(".")}`;
  const dialog = [...document.querySelectorAll('[role="dialog"], .modal')].at(-1);
  for (const el of (dialog ?? document.body).querySelectorAll("*")) {
    // pictures of a video (its captions, the stage), drawings, and what only a screen reader gets
    if (el.closest("svg, .sr-only, option, [aria-hidden=true], [data-video-look], .vp-stage, .live-stage, .lc-stage, .welcome, script, style")) continue;
    const b = seen(el);
    if (!b) continue;
    const st = getComputedStyle(el);
    if ([...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && parseFloat(st.fontSize) < 15.95) small.set(name(el), `${parseFloat(st.fontSize)} "${el.textContent.trim().slice(0, 30)}"`);
    if (el.matches("button, a.btn, select, summary, input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file])") && st.display !== "inline" && Math.min(b.height, 999) < 47.5) low.set(name(el), `${Math.round(b.width)}x${Math.round(b.height)} "${(el.textContent || el.getAttribute("aria-label") || "").trim().slice(0, 30)}"`);
    if (el.matches("button, a.btn") && st.overflow !== "hidden" && el.scrollWidth > el.clientWidth + 2 && st.display !== "inline") cut.push(`${name(el)} "${el.textContent.trim().slice(0, 30)}"`);
  }
  return { small: [...small].map((x) => x.join(" ")), low: [...low].map((x) => x.join(" ")), cut, wide: document.documentElement.scrollWidth - innerWidth };
};

const H = await apiHeaders(base);
const fx = await isolate(base, H, { mode: "easy", project: pid });
const easy = async (body) => {
  const r = await fetch(`${base}/api/easy/settings`, { method: "PUT", headers: { ...H, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`easy settings: HTTP ${r.status}`);
};
const report = [];
let bad = 0;
const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });
try {
  if (!OFF) await easy({ big: true });
  for (const lang of LANGS) {
    // the server's language wins over the browser's
    const l = await fetch(`${base}/api/settings`, { method: "PUT", headers: { ...H, "Content-Type": "application/json" }, body: JSON.stringify({ ui_language: lang }) });
    if (!l.ok) throw new Error(`ui_language: HTTP ${l.status}`);
    for (const [w, h] of SIZES) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: "reduce" });
      await ctx.addInitScript(([l, big]) => {
        localStorage.setItem("cf-lang", l);
        localStorage.setItem("sc-motion", "off");
        if (big) localStorage.setItem("sc-big", "1");
      }, [lang, !OFF]);
      for (const [name, hash, ready, ...clicks] of SCREENS) {
        const page = await ctx.newPage();
        const errors = [];
        page.on("pageerror", (e) => errors.push(String(e)));
        const r = { name, lang, size: `${w}x${h}` };
        try {
          await page.goto(`${base}/${hash}`);
          await page.locator(ready).first().waitFor({ timeout: 20000 });
          for (const c of clicks) await page.locator(c).first().click({ timeout: 8000 });
          await page.waitForTimeout(clicks.length ? 900 : 500);
          Object.assign(r, await page.evaluate(look));
        } catch (e) {
          r.error = e.message.split("\n")[0];
        }
        if (errors.length) r.error = errors[0];
        if (shots) await page.screenshot({ path: join(shots, `${name}-${lang}-${w}.png`), fullPage: !clicks.length });
        await page.close();
        report.push(r);
        const n = r.error ? 1 : (r.small.length || r.low.length || r.cut.length || r.wide > 1 ? 1 : 0);
        bad += n;
        if (n) console.log(`${OFF ? "look" : "BAD "} ${name} ${lang} ${w}: ${r.error ?? `small ${r.small.length}, low ${r.low.length}, cut ${r.cut.length}, wide ${r.wide}`}${OFF || r.error ? "" : `\n     ${[...r.small, ...r.low, ...r.cut].slice(0, 12).join("\n     ")}`}`);
      }
      await ctx.close();
    }
  }
} finally {
  await browser.close();
  if (!OFF) await easy({ big: false });
  await fx.restore();
  if (shots) writeFileSync(join(shots, "report.json"), JSON.stringify(report, null, 1));
}
console.log(bad && !OFF ? `Easy mode check FAILED: ${bad} of ${report.length} views` : `Easy mode check: ${report.length} views done`);
if (bad && !OFF) process.exitCode = 1;
