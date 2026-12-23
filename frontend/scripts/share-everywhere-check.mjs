// 1.2.116 "Share everywhere" on a real server with fake platforms (golden_path.py): one tick, one press, no question.
//   YouTube, Instagram and Facebook go by themselves; Facebook says no the first time and stops nobody; TikTok isn't
//   connected: its text, file and upload page come together (the helped way) and the two steps are on the screen.
//   No browser tab opens from the app at any point. Then "Try again" for Facebook and "I shared it" for TikTok: all done.
//   node frontend/scripts/share-everywhere-check.mjs <app> <project-id> <clip-id> <shots dir> <budget s>
// Last stdout line: {"links": {...}}.
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const [app, pid, cid, shots, budgetArg] = process.argv.slice(2);
const budget = Number(budgetArg || 300) * 1000;
const t0 = Date.now();
const say = (m) => console.log(`[everywhere ${((Date.now() - t0) / 1000).toFixed(1)}s] ${m}`);
const fail = (m) => {
  throw new Error(m);
};
const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });
const context = await browser.newContext({ viewport: { width: 1366, height: 820 } });
const page = await context.newPage();
const errors = [];
const tabs = [];
page.on("pageerror", (e) => errors.push(e.message));
context.on("page", (p) => tabs.push(p.url()));
// what the server says about TikTok's page in the browser (Edge, Opera and Brave are filled in there); null = as it is
let assist = null;
await page.route(new RegExp(`/api/share/${encodeURIComponent(pid)}(\\?|$)`), async (route) => {
  if (!assist || route.request().method() !== "GET") return route.continue();
  const r = await route.fetch();
  const board = await r.json();
  for (const c of board.clips ?? []) if (c.id === cid) c.status.assist = [{ platform: "tiktok", id: "x", state: assist }];
  return route.fulfill({ response: r, json: board });
});
const shot = (n) => page.screenshot({ path: `${shots}/everywhere-${n}.png` });
const kinds = () => page.locator('[data-testid^="shs-st-"]').evaluateAll((els) => Object.fromEntries(els.map((e) => [e.dataset.testid.slice(7), e.dataset.kind])));
const until = async (what, fn) => {
  for (;;) {
    const k = await kinds();
    if (fn(k)) return k;
    if (Date.now() - t0 > budget) fail(`${what}: not in time (${JSON.stringify(k)})`);
    await page.waitForTimeout(500);
  }
};

try {
  await page.goto(`${app}/#/p/${encodeURIComponent(pid)}`);
  await page.waitForSelector(".sh-card", { timeout: 30000 });
  const boxes = page.locator('.sh-card [data-testid="sh-tick"]');
  for (let i = 0; i < (await boxes.count()); i++) if (await boxes.nth(i).isChecked()) await boxes.nth(i).uncheck();
  const all = page.locator('[data-testid="share-everywhere"]');
  if (!(await all.isDisabled())) fail("Share everywhere is on with nothing ticked");
  await page.locator(`.sh-card[data-clip="${cid}"] [data-testid="sh-tick"]`).check();
  await page.waitForTimeout(500);
  await shot("button");
  await all.click();
  // no question: the 10 seconds to undo come at once, never the screen with the choices
  await page.locator(".shs-undo-btn").waitFor({ timeout: 30000 }).catch(() => fail("the press did not start the share"));
  if (await page.locator('[data-testid="shs-go"]').count()) fail("the share screen with its questions opened");
  await shot("undo");
  await page.locator(".shs-count-btns .btn-ghost").click();
  let k = await until("the platforms", (x) => x.youtube === "out" && x.reels === "out" && x.facebook === "failed" && x.tiktok === "hand");
  say(`one press: ${JSON.stringify(k)}`);
  await page.locator('[data-testid="help-tiktok"]').waitFor({ timeout: 20000 }).catch(() => fail("TikTok's two steps did not open by themselves"));
  const steps = await page.locator('[data-testid="help-tiktok"] li').count();
  if (steps !== 2) fail(`${steps} steps for TikTok, not 2`);
  const why = (await page.locator('[data-testid="shs-st-facebook"] .shs-st-text').textContent()) || "";
  if (!/Facebook/.test(why)) fail(`Facebook's line doesn't say why: "${why}"`);
  await shot("result");
  const line = page.locator('[data-testid="shs-st-tiktok"]');
  assist = "login"; // the page wants a login: the line says so
  await until("TikTok wants a login", (x) => x.tiktok === "assist");
  if (!/log in/i.test((await line.textContent()) || "")) fail(`the login isn't asked for: "${await line.textContent()}"`);
  assist = "fallback"; // the browser could not fill the page in: the two steps come back, never "press Post there"
  await until("TikTok after the page gave up", (x) => x.tiktok === "hand");
  await page.locator('[data-testid="help-tiktok"]').waitFor({ timeout: 20000 }).catch(() => fail("no steps after the page gave up"));
  assist = null;
  await page.locator('[data-testid="shs-st-facebook"] button').first().click(); // Try again
  await until("Facebook after Try again", (x) => x.facebook === "out");
  await page.locator('[data-testid="help-done-tiktok"]').click();
  k = await until("the end", (x) => Object.values(x).length === 4 && Object.values(x).every((v) => v === "out"));
  await shot("done");
  const links = Object.fromEntries(await page.locator('[data-testid^="shs-st-"]').evaluateAll((els) => els.map((e) => [e.dataset.testid.slice(7), e.querySelector("a")?.href ?? null])));
  for (const p of ["youtube", "reels", "facebook"]) if (!/^https:\/\//.test(links[p] || "")) fail(`${p} has no link`);
  if (tabs.length) fail(`tabs opened by the page: ${tabs.join(", ")}`);
  if (errors.length) fail("page errors: " + errors.join(" | "));
  say("all four done, no tab opened by itself");
  console.log(JSON.stringify({ links }));
  await browser.close();
} catch (e) {
  say("FAIL " + e.message);
  await shot("failure").catch(() => {});
  await browser.close();
  process.exit(1);
}
