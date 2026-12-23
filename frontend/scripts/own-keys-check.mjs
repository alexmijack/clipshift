// 1.2.119: your own free key, in a real browser (backend/tests/e2e/own_keys_check.py starts the server and the fake services).
//   node frontend/scripts/own-keys-check.mjs <app-url> <connect|accounts|share|down|slides|again|off> <shot-dir>
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { apiHeaders } from "./api-token.mjs";

const req = createRequire(join(process.cwd(), "index.js"));
const { chromium } = req("playwright");
const AXE = readFileSync(req.resolve("axe-core/axe.min.js"), "utf8");
const [base, step, shots] = process.argv.slice(2);
const PID = "layout-check-stream-0001";
const SLIDES = "slideshow_layout-check-0002";
const { OWN_ZKEY: ZKEY, OWN_UKEY: UKEY } = process.env;
const H = await apiHeaders(base);
const fail = (m) => {
  throw new Error(m);
};
const check = (ok, m) => (ok ? console.log(`[own] ok: ${m}`) : fail(m));

const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
page.setDefaultTimeout(30000);
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("dialog", (d) => d.accept());
const id = (x) => page.getByTestId(x);
const shot = (n) => page.screenshot({ path: join(shots, `${step}-${n}.png`) });

/** Nothing in small letters, every button big enough, axe clean, nothing wider than the window. */
async function easyOnEyes(sel) {
  const r = await page.evaluate((s) => {
    const root = document.querySelector(s);
    const out = [];
    for (const el of root.querySelectorAll("*")) {
      const b = el.getBoundingClientRect();
      if (!b.width || el.closest("svg, option, .sr-only")) continue;
      const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
      if (own && parseFloat(getComputedStyle(el).fontSize) < 16) out.push(`small text: ${el.textContent.slice(0, 40)}`);
      if (el.matches("button, .btn, select, input, summary") && b.height < 47.5) out.push(`small button: ${el.textContent.slice(0, 40)} ${b.height}`);
    }
    if (document.documentElement.scrollWidth > innerWidth + 1) out.push("the page scrolls sideways");
    return out;
  }, sel);
  check(!r.length, `${sel}: big letters and buttons ${r.join("; ")}`);
  await page.evaluate(AXE);
  const v = await page.evaluate((s) => window.axe.run(s, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] }).then((x) => x.violations.map((y) => `${y.id}: ${y.nodes[0].html.slice(0, 140)}`)), sel);
  check(!v.length, `${sel}: axe ${v.join(" | ")}`);
}
const accounts = async () => {
  await page.goto(`${base}/#/settings`);
  await id("own-keys").scrollIntoViewIfNeeded();
};
const rows = (want) =>
  page.waitForFunction(
    (w) => Object.entries(w).every(([p, k]) => [].concat(k).includes(document.querySelector(`[data-testid="${p}"]`)?.getAttribute("data-kind"))),
    want,
    { timeout: 120000 },
  );

try {
  if (step === "connect") {
    await accounts();
    await id("own-open").click();
    await easyOnEyes('[data-testid="own-keys"]');
    await id("own-keys").screenshot({ path: join(shots, "connect-steps.png") });
    const links = await id("own-keys").locator("a").evaluateAll((a) => a.map((x) => x.href));
    check(links.includes("https://zernio.com/signup") && links.every((x) => x.startsWith("https://")), "the official pages");
    await id("own-key-zernio").fill("sk_not-the-key");
    await id("own-try-zernio").click();
    await id("own-why-zernio").waitFor();
    check((await id("own-key-zernio").inputValue()) === "sk_not-the-key", "a wrong key stays in the field, to be corrected");
    await shot("wrong-key");
    await id("own-key-zernio").fill(`  "${ZKEY}"\n`);
    await id("own-try-zernio").click();
    await id("own-ok-zernio").waitFor();
    check((await id("own-tiktok").getAttribute("data-on")) === "true", "TikTok is there");
    check((await id("own-reels").getAttribute("data-on")) === "false", "a personal Instagram can't share");
    check((await id("own-reels").innerText()).length > 60, "and the page says what to do about it");
    await easyOnEyes('[data-testid="own-keys"]');
    await id("own-keys").screenshot({ path: join(shots, "connect-personal.png") });
  }
  if (step === "accounts") {
    await accounts();
    await id("own-again-zernio").click();
    await page.waitForFunction(() => document.querySelector('[data-testid="own-reels"]')?.getAttribute("data-on") === "true");
    await id("sacc-service-reels").waitFor();
    await id("own-more").locator("summary").first().click();
    await id("own-key-uploadpost").fill(UKEY);
    await id("own-try-uploadpost").click();
    await id("own-ok-uploadpost").waitFor();
    check((await id("own-facebook").getAttribute("data-on")) === "true", "Facebook is there");
    await easyOnEyes('[data-testid="own-keys"]');
    check(!(await page.content()).includes(ZKEY), "the key is nowhere on the page");
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      await page.locator(".sacc").screenshot({ path: join(shots, `accounts-${width}.png`) });
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `fits ${width}`);
    }
  }
  if (step === "share" || step === "down") {
    const cid = step === "share" ? "c11" : "c12";
    const b = await (await fetch(`${base}/api/share/${PID}`, { headers: H })).json();
    const open = b.clips.filter((c) => c.status.kind === "not_shared").map((c) => c.id);
    const pick = open.includes(cid) ? cid : open[0];
    const tick = (clips, on) => fetch(`${base}/api/deck/${PID}/check`, { method: "POST", headers: { ...H, "Content-Type": "application/json" }, body: JSON.stringify({ clips, on }) });
    await page.goto(`${base}/#/p/${PID}`);
    await id("share-everywhere").waitFor(); // opening the board ticks the best ones
    await tick(open.filter((c) => c !== pick), false);
    check((await tick([pick], true)).ok, `only ${pick} is ticked`);
    await page.reload();
    await id("tiktok-line").first().waitFor();
    await shot("board");
    await id("share-everywhere").click();
    await page.locator(".shs-count [data-testid=tiktok-line]").waitFor();
    await shot("countdown");
    if (step === "share") {
      await rows({ "shs-st-reels": "out", "shs-st-tiktok": "out", "shs-st-facebook": "out" });
      await shot("result");
      const urls = await page.locator(".shs-st a").evaluateAll((a) => a.map((x) => x.href));
      check(urls.length === 3, `a link for each: ${urls.join(" ")}`);
    } else {
      await rows({ "shs-st-reels": "hand", "shs-st-tiktok": "hand", "shs-st-facebook": "out" });
      await id("shs-why-reels").waitFor();
      await shot("result");
      check((await id("shs-why-tiktok").innerText()).includes("Zernio"), "the reason is there, in plain words");
    }
  }
  if (step === "slides" || step === "again") {
    await page.goto(`${base}/#/slideshow/${SLIDES}`);
    await page.locator('[data-testid="sl-share"]:not([disabled])').waitFor({ timeout: 180000 });
    await id("sl-share").click();
    if (step === "slides") {
      await id("sl-music-none").waitFor();
      check(await id("sl-music-own").isVisible(), "one clear choice: your music or right away");
      await easyOnEyes('[data-testid="sl-ask"]');
      await shot("choice");
      await id("sl-music-none").click();
      await rows({ "sl-res-reels": "out", "sl-res-tiktok": "out" });
    } else {
      await id("sl-result").waitFor();
      check(!(await id("sl-music-none").count()), "nothing is left to share");
    }
    await page.waitForTimeout(500);
    await shot("result");
  }
  if (step === "off") {
    await accounts();
    for (const s of ["zernio", "uploadpost"]) {
      await id(`own-ok-${s}`).locator(".btn-ghost").click();
      await id(`own-ok-${s}`).waitFor({ state: "detached" });
    }
    check(!(await id("sacc-service-reels").count()), "Instagram goes the helped way again");
  }
  check(!errors.length, `no page errors ${errors.join(" | ")}`);
} catch (e) {
  await shot("failed").catch(() => {});
  console.error(`[own] FAILED (${step}): ${e.message}\n${errors.join("\n")}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
