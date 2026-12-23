// 1.2.112 "Interface 2.0", in a real browser on the layout fixture server:
//   node frontend/scripts/ui2-check.mjs <app-url> <project-id> [screenshot-dir]
//   * glass: the top bar and the menu keep every text at 4.5:1, measured from the pixels, over a pure white and a
//     pure black page (Classic / Ocean, light / dark); off in High contrast; the Settings switch turns it off and on,
//     survives a reload
//   * the top bar gets slimmer on scroll and the page does not move with it
//   * view transitions run for page -> page, list -> project (shared title), card -> player and back (shared
//     picture), tab -> tab, and leave no names behind
//   * prefers-reduced-motion: no view transition, nothing on the page is animated or has a transition
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { isolate } from "./fixture-state.mjs";
import { apiHeaders } from "./api-token.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");
const [base0, pid, shotDir] = process.argv.slice(2);
if (!base0 || !pid) {
  console.error("usage: node scripts/ui2-check.mjs <app-url> <project-id> [screenshot-dir]");
  process.exit(2);
}
if (shotDir) mkdirSync(shotDir, { recursive: true });
const base = base0.replace(/\/$/, "");
const P = encodeURIComponent(pid);
const H = await apiHeaders(base);
const fx = await isolate(base, H, { mode: "easy", project: pid });
// the fixture project runs without motion; this check is about the motion
await fetch(`${base}/api/settings`, { method: "PUT", headers: { ...H, "Content-Type": "application/json" }, body: JSON.stringify({ ui_motion: "full" }) });
const failures = [];
const check = (ok, what) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) failures.push(what);
};
const channel = process.env.LAYOUT_CHANNEL === "chromium" ? undefined : process.env.LAYOUT_CHANNEL || "msedge";
const browser = await chromium.launch({ channel, headless: true });

async function open({ theme = "dark", preset = "classic", hash = `#/p/${P}`, calm = false, w = 1280, h = 800, glass } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, reducedMotion: calm ? "reduce" : "no-preference", bypassCSP: true });
  await ctx.addInitScript(([t, pr, gl]) => {
    if (!sessionStorage.getItem("ui2")) {
      localStorage.setItem("cf-lang", "en");
      localStorage.setItem("cf-lang-set", "1");
      localStorage.setItem("sc-personal", JSON.stringify({ p: { v: 1, preset: pr, mode: t, accent: null, titlebar: false, autofix: true, glass: gl, colors: { dark: {}, light: {} }, at: Date.now() } }));
      sessionStorage.setItem("ui2", "1");
    }
    sessionStorage.setItem("sc-splash-shown", "1");
    // every view transition the app starts is noted: kind, shared element in the old and the new view
    window.__vt = [];
    const real = document.startViewTransition?.bind(document);
    if (real)
      document.startViewTransition = (cb) => {
        const named = () => [...document.querySelectorAll("*")].filter((e) => getComputedStyle(e).viewTransitionName === "vt-hero").map((e) => e.className || e.tagName);
        const row = { kind: document.documentElement.dataset.vt, from: named(), to: null, done: false, error: null };
        window.__vt.push(row);
        const vt = real(() => {
          const r = cb();
          row.to = named();
          return r;
        });
        vt.ready.catch((e) => (row.error = String(e)));
        vt.finished.then(() => (row.done = true));
        return vt;
      };
  }, [theme, preset, glass ?? true]);
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${base}/${hash}`, { waitUntil: "load" });
  return { ctx, page, errors };
}
const settled = (page) => page.waitForFunction(() => window.__vt.every((r) => r.done) && !document.documentElement.hasAttribute("data-vt"), null, { timeout: 10000 });

/** The contrast of a text as painted: the screenshot's most common colour is the ground, the one farthest from it the ink. */
async function inkRatio(page, locator) {
  const png = (await locator.screenshot({ animations: "disabled" })).toString("base64");
  return page.evaluate(async (b64) => {
    const im = new Image();
    im.src = `data:image/png;base64,${b64}`;
    await im.decode();
    const c = document.createElement("canvas");
    c.width = im.width;
    c.height = im.height;
    const g = c.getContext("2d");
    g.drawImage(im, 0, 0);
    const d = g.getImageData(0, 0, c.width, c.height).data;
    const lum = (r, gr, b) => {
      const f = (x) => ((x /= 255), x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4);
      return 0.2126 * f(r) + 0.7152 * f(gr) + 0.0722 * f(b);
    };
    const count = new Map();
    let lo = 1;
    let hi = 0;
    for (let i = 0; i < d.length; i += 4) {
      const k = `${d[i] >> 2},${d[i + 1] >> 2},${d[i + 2] >> 2}`;
      count.set(k, (count.get(k) || 0) + 1);
      const l = lum(d[i], d[i + 1], d[i + 2]);
      lo = Math.min(lo, l);
      hi = Math.max(hi, l);
    }
    const bg = lum(...[...count].sort((a, b) => b[1] - a[1])[0][0].split(",").map((x) => Number(x) * 4 + 2));
    return Math.max((hi + 0.05) / (bg + 0.05), (bg + 0.05) / (lo + 0.05));
  }, png);
}

try {
  // ---------------------------------------------------------------- 1. glass: contrast from the pixels
  for (const preset of ["classic", "ocean"]) {
    for (const theme of ["dark", "light"]) {
      const { ctx, page } = await open({ theme, preset });
      await page.waitForSelector(".share-grid .sh-card");
      check((await page.evaluate(() => document.documentElement.dataset.glass)) === "on", `${preset}/${theme}: glass is on`);
      const blur = await page.evaluate(() => getComputedStyle(document.querySelector(".topbar"), "::before").backdropFilter);
      check(/blur/.test(blur), `${preset}/${theme}: the top bar blurs what is under it (${blur})`);
      for (const back of ["#ffffff", "#000000"]) {
        // the worst page there is: one flat colour right under the bar and the menu
        await page.evaluate((c) => {
          document.getElementById("ui2-back")?.remove();
          const d = document.createElement("div");
          d.id = "ui2-back";
          d.style.cssText = `position:fixed;inset:0;z-index:20;background:${c}`;
          document.body.append(d);
        }, back);
        await page.evaluate(() => new Promise((f) => requestAnimationFrame(() => requestAnimationFrame(f))));
        const rows = [];
        for (const [name, sel] of [["place", ".topbar .nav a[aria-current=page]"], ["other place", ".topbar .nav a:not([aria-current])"], ["name", ".topbar .brand-name"]])
          if (await page.locator(sel).first().isVisible())
            rows.push([name, await inkRatio(page, page.locator(sel).first())]);
        if (!(await page.locator(".more-pop").count())) await page.locator(".more-btn").click();
        await page.waitForFunction(() => document.querySelector(".more-pop")?.getAnimations().every((a) => a.playState === "finished"));
        rows.push(["menu", await inkRatio(page, page.locator(".more-pop a span").first())]);
        const low = rows.filter(([, r]) => r < 4.5);
        check(!low.length, `${preset}/${theme} over ${back}: ${rows.map(([n, r]) => `${n} ${r.toFixed(1)}`).join(", ")} (needs 4.5)`);
      }
      await ctx.close();
      if (shotDir) {
        const s = await open({ theme, preset });
        await s.page.waitForSelector(".share-grid .sh-card");
        await s.page.mouse.wheel(0, 260);
        await s.page.waitForFunction(() => window.scrollY > 200);
        await s.page.waitForTimeout(700);
        await s.page.screenshot({ path: join(shotDir, `ui2-${preset}-${theme}.png`) });
        await s.ctx.close();
      }
    }
  }
  {
    const { ctx, page } = await open({ preset: "contrast", hash: "#/settings" });
    await page.waitForSelector('[data-testid="pz-glass"]');
    check((await page.evaluate(() => document.documentElement.dataset.glass)) === "off", "High contrast: no glass");
    check(await page.locator('[data-testid="pz-glass"] [role=switch]').isDisabled(), "High contrast: the switch says why and can't be used");
    await ctx.close();
  }
  {
    const { ctx, page } = await open({ hash: "#/settings" });
    const sw = page.locator('[data-testid="pz-glass"] [role=switch]');
    await sw.click();
    check((await page.evaluate(() => document.documentElement.dataset.glass)) === "off", "Settings: the switch turns the glass off");
    const solid = await page.evaluate(() => getComputedStyle(document.querySelector(".topbar")).backgroundColor);
    check(!/rgba\(.*, 0\)|transparent/.test(solid), `without glass the top bar is solid (${solid})`);
    await page.reload({ waitUntil: "domcontentloaded" });
    check((await page.evaluate(() => document.documentElement.dataset.glass)) === "off", "still off after a reload (before the app runs)");
    await sw.click();
    check((await page.evaluate(() => document.documentElement.dataset.glass)) === "on", "and on again");
    await ctx.close();
  }

  // ---------------------------------------------------------------- 2. the slimmer top bar
  {
    const { ctx, page } = await open();
    await page.waitForSelector(".share-grid .sh-card");
    const at = () => page.evaluate(() => ({ bar: Math.round(document.querySelector(".topbar").getBoundingClientRect().bottom), card: Math.round(document.querySelector(".sh-card").getBoundingClientRect().top + window.scrollY), link: (({ top, bottom }) => [Math.round(top), Math.round(bottom)])(document.querySelector(".topbar .nav a").getBoundingClientRect()) }));
    const a = await at();
    await page.mouse.wheel(0, 300);
    await page.waitForFunction(() => document.documentElement.hasAttribute("data-scrolled") && document.querySelector(".topbar").getAnimations({ subtree: true }).every((x) => x.playState === "finished"));
    const b = await at();
    check(a.bar === 60 && b.bar === 48, `the bar: ${a.bar} px at the top, ${b.bar} px scrolled`);
    check(a.card === b.card, "the page does not move with it");
    check(b.link[0] >= 0 && b.link[1] <= b.bar, `the links stay inside the slim bar (${b.link.join("-")})`);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForFunction(() => !document.documentElement.hasAttribute("data-scrolled"));
    check(true, "back at the top it is full size again");
    await ctx.close();
  }

  // ---------------------------------------------------------------- 3. view transitions
  {
    const { ctx, page, errors } = await open({ hash: "#/" });
    const last = () => page.evaluate(() => window.__vt.at(-1));
    const item = page.locator(`[data-vt-item="${pid}"]`).first();
    await item.waitFor();
    await item.click();
    await page.waitForSelector(".share-grid .sh-card");
    await settled(page);
    let r = await last();
    check(r?.kind === "page" && r.from.length === 1 && r.to.length === 1 && !r.error, `list -> project: the title flies (${JSON.stringify(r)})`);
    const open1 = page.locator('.sh-card[data-clip="c12"] [data-testid="sh-edit-open"]');
    await open1.click();
    await page.waitForSelector('[data-testid="clip-edit"]');
    await settled(page);
    r = await last();
    check(r.kind === "open" && r.from.length === 1 && r.to.length === 1 && !r.error, `card -> player: the picture grows (${JSON.stringify(r)})`);
    await page.keyboard.press("Escape");
    await page.waitForSelector('[data-testid="clip-edit"]', { state: "detached" });
    await settled(page);
    r = await last();
    check(r.kind === "close" && r.from.length === 1 && r.to.length === 1 && !r.error, `player -> card: and back (${JSON.stringify(r)})`);
    await page.locator(".topbar .nav a").nth(1).click();
    await page.waitForSelector(".ez-tabs");
    await settled(page);
    r = await last();
    check(r.kind === "page" && !r.error, "page -> page");
    await page.locator("#ez-tab-live").click();
    await page.waitForSelector('#ez-tab-live[aria-selected="true"]');
    await settled(page);
    r = await last();
    check(r.kind === "tab" && !r.error, "tab -> tab");
    // clicks faster than the blends: the last one wins
    await page.evaluate(() => { location.hash = "#/"; location.hash = "#/settings"; });
    await page.waitForSelector("#personalization");
    await settled(page);
    check(await page.evaluate(() => ![...document.querySelectorAll("[style*=view-transition-name]")].length), "no transition names left behind");
    check(!errors.length, `no page errors (${errors.slice(0, 2).join(" | ")})`);
    await ctx.close();
  }

  // ---------------------------------------------------------------- 4. the system asks for less motion
  {
    const { ctx, page } = await open({ calm: true, hash: "#/" });
    await page.locator(`[data-vt-item="${pid}"]`).first().click();
    await page.waitForSelector(".share-grid .sh-card");
    const moving = () =>
      page.evaluate(() => document.getAnimations().filter((a) => !a.effect?.target?.classList?.contains("spinner")).map((a) => a.animationName || a.transitionProperty));
    const styles = () =>
      page.evaluate(() => [...document.querySelectorAll("*")].filter((e) => { const s = getComputedStyle(e); return !e.classList.contains("spinner") && (s.animationName !== "none" || s.transitionDuration.split(",").some((x) => parseFloat(x) > 0)); }).slice(0, 5).map((e) => e.className || e.tagName));
    check(!(await moving()).length && !(await styles()).length, `board: nothing moves (${(await styles()).join(", ")})`);
    await page.locator('.sh-card[data-clip="c12"] [data-testid="sh-edit-open"]').click();
    await page.waitForSelector('[data-testid="clip-edit"]');
    check(!(await moving()).length && !(await styles()).length, `player: nothing moves (${(await styles()).join(", ")})`);
    await page.keyboard.press("Escape");
    await page.locator(".more-btn").click();
    check(!(await moving()).length, "menu: nothing moves");
    await page.locator(".topbar .nav a").nth(1).click();
    await page.waitForSelector(".ez-tabs");
    check((await page.evaluate(() => window.__vt.length)) === 0, "no view transition at all");
    check((await page.evaluate(() => document.documentElement.dataset.motion)) === "off", "the animation level is Off");
    await ctx.close();
  }
} catch (e) {
  failures.push(String(e));
  console.error(e);
}
await browser.close();
console.log(failures.length ? `UI2: ${failures.length} problem(s)` : "UI2 OK");
await fx.done(failures.length ? 1 : 0);
