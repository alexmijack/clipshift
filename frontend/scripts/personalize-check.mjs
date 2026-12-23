// 1.2.69 Settings > Personalization, end to end in a real browser (1.2.81: three looks + accent):
//   presets switch <html data-preset>, the accent reaches buttons / tabs / progress bars, the choice
//   survives a reload with no flash (pre-paint script), an old "Shark Sign" choice becomes Classic,
//   Reset brings Classic back.
//
//   node frontend/scripts/personalize-check.mjs http://127.0.0.1:8799 [shot-dir]
// env: PZ_CHANNEL=msedge (Windows dev PC); CI uses Playwright's Chromium.
import { createRequire } from "node:module";
import { join } from "node:path";
import { mkdirSync } from "node:fs";
import { apiHeaders } from "./api-token.mjs";
import { isolate, setMode as putState } from "./fixture-state.mjs";

const req = createRequire(join(process.cwd(), "index.js"));
let chromium;
try {
  ({ chromium } = req("playwright"));
} catch {
  ({ chromium } = req("./frontend/node_modules/playwright"));
}
const [base, shotDir] = process.argv.slice(2);
if (!base) throw new Error("usage: personalize-check.mjs <base> [shot-dir]");
if (shotDir) mkdirSync(shotDir, { recursive: true });
const H = await apiHeaders(base);
const fx = await isolate(base, H, { mode: "pro" }); // 1.2.94: its own state, put back at the end

const fails = [];
const ok = (cond, what) => {
  if (!cond) fails.push(what);
  process.stdout.write(cond ? "." : "x");
};

const browser = await chromium.launch(process.env.PZ_CHANNEL ? { channel: process.env.PZ_CHANNEL } : {});
const ctx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
await ctx.addInitScript(() => {
  if (!sessionStorage.getItem("pz-init")) {
    localStorage.clear();
    localStorage.setItem("cf-lang", "en");
    localStorage.setItem("cf-lang-set", "1");
    localStorage.setItem("cf-theme", "dark");
    localStorage.setItem("sc-motion", "off");
    sessionStorage.setItem("pz-init", "1");
  }
  sessionStorage.setItem("sc-splash-shown", "1");
});
const page = await ctx.newPage();
await page.request.put(`${base}/api/settings`, { data: { ui_personal: { preset: "classic", mode: "dark", at: 1 } }, headers: H });
await page.goto(`${base}/#/settings`, { waitUntil: "load" });
await page.waitForSelector("#personalization");
for (let k = 0; k < 3 && (await page.locator(".modal-backdrop").count()); k++) await page.keyboard.press("Escape");
const attr = (n) => page.evaluate((a) => document.documentElement.getAttribute(a), n);
const token = (n) => page.evaluate((v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim(), n);
const bgOf = (sel) => page.evaluate((s) => getComputedStyle(document.querySelector(s)).backgroundColor, sel);

ok((await attr("data-preset")) === "classic", "default preset is classic");

// presets
await page.waitForSelector(".pz-preset");
ok((await page.locator(".pz-preset").count()) === 3, "three looks");
ok((await page.locator(".pz-details, .pz-color, .pz-problems").count()) === 0, "no own colours / readability list any more");
for (const id of ["ocean", "contrast", "classic"]) {
  await page.locator(".pz-preset").nth(["classic", "ocean", "contrast"].indexOf(id)).click();
  ok((await attr("data-preset")) === id, `preset ${id} applied`);
}
// mode
await page.locator("#personalization .segmented button").filter({ hasText: /^Light$/ }).first().click();
ok((await attr("data-theme")) === "light", "light mode applied");

// accent: palette swatch -> buttons, the open tab, the progress bar
await page.locator(".pz-swatch").nth(7).click(); // --accent-7 #0078d4
const accent = await token("--gold");
ok(accent === "#0078d4", `accent token set (${accent})`);
ok((await bgOf(".pz-pv-btns .btn-primary")) === "rgb(0, 120, 212)", "primary button takes the accent");
ok((await bgOf(".progress > span")) === "rgb(0, 120, 212)", "progress bar takes the accent");
// title bar toggle
await page.locator(".pz-block .toggle-line").filter({ hasText: /title bar/ }).locator("button[role=switch]").click();
ok((await page.locator('meta[name="theme-color"]').getAttribute("content")) === "#0078d4", "title bar colour = accent");

if (shotDir) await page.screenshot({ path: join(shotDir, "personalize.png"), fullPage: true });

// reload: same look before the app runs (pre-paint) and after
await page.reload({ waitUntil: "domcontentloaded" });
ok((await attr("data-theme")) === "light" && (await attr("data-preset")) === "classic", "kept after reload");
ok((await token("--gold")) === "#0078d4", "accent kept after reload");

// Reset -> Classic; an old "Shark Sign" choice on the server comes back as Classic
await page.waitForSelector("#personalization");
for (let k = 0; k < 3 && (await page.locator(".modal-backdrop").count()); k++) await page.keyboard.press("Escape");
await page.locator(".pz-actions .btn").nth(0).click(); // reset
await page.waitForTimeout(300);
ok((await attr("data-preset")) === "classic" && (await token("--gold")) !== "#0078d4", "reset to Classic");
await page.request.put(`${base}/api/settings`, { data: { ui_personal: { preset: "sign", mode: "dark", at: 2 } }, headers: H });
const old = await (await page.request.get(`${base}/api/settings`, { headers: H })).json();
ok(old.ui_personal && old.ui_personal.preset === "classic", "Shark Sign becomes Classic");
// pick the accent again for the server check below
await page.locator(".pz-swatch").nth(7).click();

// the server keeps the choice (other browsers, the splash page)
await page.waitForTimeout(800);
const s = await (await page.request.get(`${base}/api/settings`, { headers: H })).json();
ok(s.ui_personal && s.ui_personal.accent === "#0078d4", "saved on the server");

// leave the fixture as it was (no theme on the server: later checks set their own per browser)
await page.locator(".pz-actions .btn").nth(0).click();
await page.waitForTimeout(800);
await page.request.put(`${base}/api/settings`, { data: { ui_personal: null }, headers: H });
await browser.close();
console.log();
if (fails.length) {
  console.log("PERSONALIZATION PROBLEMS:\n  " + fails.join("\n  "));
  await fx.done(1);
}
console.log("Personalization OK.");
await fx.done(0);
