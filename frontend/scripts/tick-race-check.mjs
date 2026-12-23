// 1.2.112: the Share board's ticks with a slow, out-of-order server. "Select all" -> "Select none" failed now and
// then on slow CI runners: an older board answer that arrived late replaced a newer one, the ticks looked undone and
// the next click on the same button did the opposite. Here every board answer is held back for a random time (seeded),
// so late answers arrive in the wrong order on purpose; what you clicked last must always win.
//   node frontend/scripts/tick-race-check.mjs <app-url> <project-id> [rounds=12] [seed=1]
// 1.2.122: a failing round (also one that throws, e.g. the "Select all" timeout seen on CI) leaves a dump in
// $TICK_RACE_DUMP (else $GOLDEN_ARTIFACTS/tick-race): screenshot, cards and their states, the "Select all" button,
// the last 50 console lines and the server's answers for the project. The app itself is not changed by this.
import { createRequire } from "node:module";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { isolate, restoreDeck } from "./fixture-state.mjs";
import { apiHeaders } from "./api-token.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");
const [base0, pid, rounds0 = "12", seed0 = "1"] = process.argv.slice(2);
if (!base0 || !pid) {
  console.error("usage: node scripts/tick-race-check.mjs <app-url> <project-id> [rounds] [seed]");
  process.exit(2);
}
const base = base0.replace(/\/$/, "");
const P = encodeURIComponent(pid);
const H = await apiHeaders(base);
const fx = await isolate(base, H, { mode: "easy", project: pid });
const deck0 = Object.fromEntries(((await (await fetch(`${base}/api/deck/${P}`)).json()).cards || []).filter((c) => c.decision).map((c) => [c.id, c.decision]));
let s = Number(seed0) >>> 0 || 1;
const rnd = () => ((s = (s * 1664525 + 1013904223) >>> 0), s / 2 ** 32);
const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });
const bad = [];
const dumpDir = process.env.TICK_RACE_DUMP || (process.env.GOLDEN_ARTIFACTS ? join(process.env.GOLDEN_ARTIFACTS, "tick-race") : "");
async function answer(path) {
  try {
    const r = await fetch(`${base}${path}`, { headers: H });
    const text = await r.text();
    try {
      return { status: r.status, body: JSON.parse(text) };
    } catch {
      return { status: r.status, body: text.slice(0, 4000) };
    }
  } catch (e) {
    return { error: String(e) };
  }
}
async function dump(page, round, steps, logs) {
  if (!dumpDir) return;
  try {
    mkdirSync(dumpDir, { recursive: true });
    const tag = `round-${String(round).padStart(2, "0")}`;
    if (page) await page.screenshot({ path: join(dumpDir, `${tag}.png`), fullPage: true, timeout: 10000 }).catch(() => {});
    const ui = page
      ? await page
          .evaluate(() => {
            const btn = document.querySelector('[data-testid="share-select-all"]');
            const cards = [...document.querySelectorAll(".share-grid .sh-card")].map((li) => ({
              id: li.getAttribute("data-clip"),
              classes: li.className,
              ticked: li.querySelector('[data-testid="sh-tick"]')?.checked ?? null,
              tickable: !!li.querySelector('[data-testid="sh-tick"]'),
            }));
            return {
              url: location.href,
              cards: cards.length,
              card_states: cards,
              select_all: btn
                ? { present: true, data_all: btn.getAttribute("data-all"), text: btn.textContent?.trim(), disabled: btn.disabled,
                    visible: !!(btn.offsetWidth || btn.offsetHeight), rect: btn.getBoundingClientRect().toJSON() }
                : { present: false },
              lede: document.querySelector('[data-testid="share-picked"]')?.textContent ?? null,
              dialogs: document.querySelectorAll('[aria-modal="true"]').length,
            };
          })
          .catch((e) => ({ error: String(e) }))
      : null;
    const state = { board: await answer(`/api/share/${P}`), deck: await answer(`/api/deck/${P}`), jobs: await answer("/api/jobs") };
    writeFileSync(join(dumpDir, `${tag}.json`), JSON.stringify({ round, steps, ui, console: logs.slice(-50), state }, null, 1));
    console.log(`tick race: dump of round ${round} in ${dumpDir}`);
  } catch (e) {
    console.error("tick race: dump failed", e);
  }
}
try {
  for (let i = 1; i <= Number(rounds0); i++) {
    let page = null;
    let ctx = null;
    const logs = [];
    const steps = [];
    try {
      await restoreDeck(base, H, P, {}); // the best clips ticked, the others not: both directions happen
      ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
      await ctx.addInitScript(() => {
        localStorage.setItem("sc-lang", "en");
        localStorage.setItem("sc-ui-mode", "easy");
        sessionStorage.setItem("sc-splash-shown", "1");
      });
      page = await ctx.newPage();
      page.on("console", (m) => logs.push(`[${m.type()}] ${m.text()}`.slice(0, 600)));
      page.on("pageerror", (e) => logs.push(`[pageerror] ${String(e?.message ?? e)}`.slice(0, 600)));
      page.on("requestfailed", (r) => logs.push(`[requestfailed] ${r.method()} ${r.url()} ${r.failure()?.errorText ?? ""}`.slice(0, 600)));
      await page.goto(`${base}/#/p/${P}`, { waitUntil: "load" });
      await page.waitForSelector(".share-grid .sh-card");
      // from here every answer of the board comes late, each by another amount
      let held = 0;
      await page.route(`**/api/share/${P}`, async (route) => {
        held++;
        const r = await route.fetch().catch(() => null);
        if (!r) return route.abort().catch(() => {});
        await new Promise((f) => setTimeout(f, rnd() * 900));
        await route.fulfill({ response: r }).catch(() => {});
      });
      const nudge = () => page.evaluate(() => window.dispatchEvent(new CustomEvent("sc-share-changed"))); // as a finished job does
      const all = page.locator('[data-testid="share-select-all"]');
      const state = () => page.evaluate(() => [...document.querySelectorAll('[data-testid="sh-tick"]')].map((e) => e.checked));
      let want = null;
      for (let k = 0; k < 4; k++) {
        await nudge();
        const on = (await all.getAttribute("data-all")) !== "1";
        if (want !== null && on === want) steps.push(`click ${k}: the button flipped by itself`);
        await all.click();
        want = on;
        await page.waitForTimeout(rnd() * 500);
        await nudge();
        const now = await state();
        if (!now.every((x) => x === want)) steps.push(`after click ${k} (${want ? "all" : "none"}): ${now.map(Number).join("")}`);
        await page.waitForTimeout(rnd() * 700);
      }
      await page.waitForTimeout(1500); // every held answer is in
      const end = await state();
      if (!end.every((x) => x === want)) steps.push(`at the end (${want ? "all" : "none"}): ${end.map(Number).join("")}`);
      if (held < 6) steps.push(`only ${held} board answers were held back: the check proves nothing`);
      const server = (await (await fetch(`${base}/api/deck/${P}`)).json()).cards.map((c) => c.decision);
      if (!server.every((d) => d === (want ? "pick" : "skip"))) steps.push(`the server kept ${server.join(",")}`);
      // proves the dump on demand (never set on CI): TICK_RACE_FORCE_FAIL=<round>
      if (process.env.TICK_RACE_FORCE_FAIL === String(i)) steps.push("forced failure (TICK_RACE_FORCE_FAIL)");
    } catch (e) {
      steps.push(`threw: ${String(e?.message ?? e).split("\n")[0]}`);
    }
    console.log(`${steps.length ? "FAIL" : "ok  "} round ${i}${steps.length ? `: ${steps.join("; ")}` : ""}`);
    if (steps.length) {
      bad.push(i);
      await dump(page, i, steps, logs);
    }
    await ctx?.close().catch(() => {});
  }
} catch (e) {
  bad.push(String(e));
  console.error(e);
}
await browser.close();
await restoreDeck(base, H, P, deck0).catch(() => {});
console.log(bad.length ? `TICK RACE: ${bad.length} round(s) failed` : "TICK RACE OK");
await fx.done(bad.length ? 1 : 0);
