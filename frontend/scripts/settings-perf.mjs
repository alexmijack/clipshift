// node frontend/scripts/settings-perf.mjs <base-url> : how long the Settings page blocks the browser
// (long tasks, requests, DOM size). polish-1 A6: "the Settings page freezes the browser".
import { chromium } from "playwright";

const base = (process.argv[2] || "http://127.0.0.1:8799").replace(/\/$/, "");
const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge" });
const ctx = await browser.newContext({ viewport: { width: 1366, height: 800 } });
await ctx.addInitScript(() => {
  localStorage.setItem("cf-lang", "tr");
  localStorage.setItem("cf-lang-set", "1");
  sessionStorage.setItem("sc-splash-shown", "1");
  window.__long = [];
  new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__long.push(Math.round(e.duration)); })
    .observe({ type: "longtask", buffered: true });
});
const page = await ctx.newPage();
const reqs = [];
page.on("request", (r) => r.url().includes("/api/") && reqs.push({ url: r.url().replace(base, ""), t: Date.now() }));
await page.goto(`${base}/#/`, { waitUntil: "networkidle" });
await page.evaluate(() => { window.__long = []; });
const t0 = Date.now();
reqs.length = 0;
await page.evaluate(() => { location.hash = "#/settings"; });
await page.waitForLoadState("networkidle");
await page.waitForTimeout(3000);
const out = await page.evaluate(() => ({ long: window.__long, nodes: document.querySelectorAll("*").length }));
const total = out.long.reduce((a, b) => a + b, 0);
console.log(JSON.stringify({ ms_to_idle: Date.now() - t0, longtasks: out.long, blocked_ms: total, dom_nodes: out.nodes,
  requests: reqs.length }, null, 0));
const counts = {};
for (const r of reqs) counts[r.url.split("?")[0]] = (counts[r.url.split("?")[0]] || 0) + 1;
console.log(Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 25).map(([u, n]) => `${n}x ${u}`).join("\n"));
await browser.close();
