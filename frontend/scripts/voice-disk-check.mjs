// 1.2.96: the "Say clip it" card, the Disk space card, the cleanup dialog and the calm disk banner in
// all 12 languages x 3 presets x light/dark at 1280x800: no axe violation (WCAG 2.1 A/AA + best practice),
// nothing cut off or sticking out sideways. The banner is shown by a 1 KB limit that is put back at the end.
//   node scripts/voice-disk-check.mjs <base-url>      (LAYOUT_CHANNEL=msedge for the installed Edge)
import { chromium } from "playwright";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { apiHeaders } from "./api-token.mjs";
import { setMode } from "./fixture-state.mjs";

const req = createRequire(import.meta.url);
const AXE = readFileSync(req.resolve("axe-core/axe.min.js"), "utf8");
const base = (process.argv[2] || "").replace(/\/$/, "");
if (!base) throw new Error("usage: node voice-disk-check.mjs <base-url>");
const LANGS = (process.env.VD_LANGS || "en,tr,de,hu,ru,ar,zh,es,pt,fr,ja,pl").split(",");
const PRESETS = (process.env.VD_PRESETS || "classic,ocean,contrast").split(",");
const H = await apiHeaders(base);

async function api(method, path, body) {
  const r = await fetch(`${base}${path}`, { method, headers: { ...H, "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) throw new Error(`${method} ${path}: HTTP ${r.status} ${await r.text()}`);
  return r.json();
}

const before = await api("GET", "/api/disk/overview");
const failures = [];
let views = 0;
const browser = await chromium.launch(process.env.LAYOUT_CHANNEL ? { channel: process.env.LAYOUT_CHANNEL } : {});
try {
  await setMode(base, H, "easy");
  await api("PUT", "/api/disk/limit", { gb: 0.000001 }); // 1 KB: even the tiny CI fixture is over it, so the banner always shows
  for (const lang of LANGS)
    for (const preset of PRESETS)
      for (const theme of ["light", "dark"]) {
        const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, bypassCSP: true });
        await ctx.addInitScript(([l, t, pr]) => {
          localStorage.setItem("cf-lang", l);
          localStorage.setItem("cf-lang-set", "1");
          localStorage.setItem("cf-theme", t);
          localStorage.setItem("sc-personal", JSON.stringify({ p: { v: 1, preset: pr, mode: t, accent: null, titlebar: false, autofix: true, colors: { dark: {}, light: {} }, at: 0 } }));
          localStorage.setItem("sc-motion", "off");
          localStorage.removeItem("sharkyclips.disk_notice");
          sessionStorage.setItem("sc-splash-shown", "1");
        }, [lang, theme, preset]);
        const page = await ctx.newPage();
        const errors = [];
        page.on("pageerror", (e) => errors.push(String(e)));
        await page.goto(`${base}/#/settings?advanced=1`, { waitUntil: "load" });
        await page.waitForSelector("#voice-clip .toggle", { timeout: 20000 });
        await page.waitForSelector("#disk-space .dk-bars", { timeout: 20000 });
        await page.waitForSelector(".dk-banner", { timeout: 20000 });
        const where = `${lang} ${preset} ${theme}`;
        const geo = await page.evaluate(() => {
          const out = [];
          if (document.documentElement.scrollWidth > window.innerWidth + 1) out.push("page scrolls sideways");
          for (const sel of ["#voice-clip", "#disk-space", ".dk-banner"]) {
            const el = document.querySelector(sel);
            if (!el) { out.push(`${sel} missing`); continue; }
            const box = el.getBoundingClientRect();
            for (const c of el.querySelectorAll("*")) {
              const r = c.getBoundingClientRect();
              if (r.width && (r.right > box.right + 1 || r.left < box.left - 1)) { out.push(`${sel}: ${c.tagName.toLowerCase()}.${c.className} sticks out`); break; }
              if (c.scrollWidth > c.clientWidth + 1 && getComputedStyle(c).overflowX === "hidden") { out.push(`${sel}: ${c.className} cut off`); break; }
            }
          }
          return out;
        });
        if (geo.length) failures.push({ where, bad: geo });
        const axeRun = async (ctxSel) => {
          await page.addScriptTag({ content: AXE });
          return page.evaluate(async (s) => {
            // eslint-disable-next-line no-undef
            const r = await axe.run(s.map((x) => document.querySelector(x)).filter(Boolean), { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] } });
            return r.violations.filter((v) => v.id !== "region").map((v) => ({ id: v.id, n: v.nodes.length, target: v.nodes.slice(0, 2).map((x) => x.target.join(" ")) }));
          }, ctxSel);
        };
        let bad = await axeRun(["#voice-clip", "#disk-space", ".dk-banner"]);
        await page.locator(".dk-banner .btn").first().click();
        await page.waitForSelector(".modal .dk-list, .modal .muted", { timeout: 20000 });
        await page.waitForTimeout(200);
        bad = bad.concat(await axeRun([".modal"]));
        const modalGeo = await page.evaluate(() => {
          const m = document.querySelector(".modal");
          return m && m.scrollWidth > m.clientWidth + 1 ? ["cleanup dialog scrolls sideways"] : [];
        });
        if (modalGeo.length) failures.push({ where, bad: modalGeo });
        if (bad.length) failures.push({ where, bad });
        if (errors.length) failures.push({ where, bad: errors });
        views += 2;
        process.stdout.write(bad.length || geo.length || errors.length ? "x" : ".");
        await ctx.close();
      }
} finally {
  await api("PUT", "/api/disk/limit", { gb: before.limit_gb || 0 }).catch(() => {});
  await browser.close();
}
console.log("");
if (failures.length) {
  console.log(JSON.stringify(failures.slice(0, 20), null, 1));
  console.log(`voice-disk-check FAILED: ${failures.length} problem(s)`);
  process.exit(1);
}
console.log(`voice-disk-check OK: ${views} views (${LANGS.length} languages x ${PRESETS.join("/")} x light/dark, 1280x800): cards, banner, cleanup dialog.`);
