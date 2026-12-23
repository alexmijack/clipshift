// 1.2.119: the first start of two people, on a server with an empty settings folder (headless Edge).
//
//   node frontend/scripts/first-start-check.mjs <fresh-server> <out-dir> knitting|knitting-pc|player
//   (backend/tests/e2e/first_start_check.py empties the settings before each one)
//
// One question (bigger letters?), then two big cards: no tour, no account asked. The lady with the knitting course
// takes the big letters and "a video from photos", the young player the normal ones and "clips from a game / stream".
// On the way: the empty screens say what to do and have a button, nothing is small, cut off or wider than the window.
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const { chromium } = createRequire(join(process.cwd(), "index.js"))("playwright");
const [base, out, who] = process.argv.slice(2);
if (!who) throw new Error("usage: node first-start-check.mjs <fresh-server> <out-dir>");
mkdirSync(out, { recursive: true });
const id = (x) => `[data-testid="${x}"]`;
let bad = 0;
const check = (ok, what) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) bad++;
};
const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });

async function person(lang, view, big, card, target) {
  const ctx = await browser.newContext({ viewport: view });
  await ctx.addInitScript((l) => {
    localStorage.setItem("cf-lang", l);
    localStorage.setItem("cf-lang-set", "1");
    sessionStorage.setItem("sc-splash-shown", "1");
  }, lang);
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const shot = (n) => page.screenshot({ path: join(out, `${who}-${n}.png`) });
  const fits = async (what) => {
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    check(wide <= 1, `${who}: ${what} fits in ${view.width} px${wide > 1 ? ` (too wide by ${wide})` : ""}`);
  };
  await page.goto(`${base}/#/`);
  await page.waitForSelector(id("first-start"), { timeout: 20000 });
  await page.waitForTimeout(500);
  check((await page.locator(`${id("first-start")} .fst-pick`).count()) === 2, `${who}: one question with two answers`);
  await fits("the question");
  await shot("1-question");
  await page.click(id(big ? "first-big" : "first-normal"));
  await page.waitForSelector(id("first-choice"));
  await page.waitForTimeout(700);
  check((await page.locator(`${id("first-choice")} .fst-pick`).count()) === 2, `${who}: two big cards`);
  check((await page.evaluate(() => document.documentElement.dataset.big === "on")) === big, `${who}: the big letters are ${big ? "on" : "off"}`);
  const text = await page.textContent("body");
  check(!/(Connect|bağla)\w* YouTube|YouTube.{0,12}(bağla|Connect)/i.test(text), `${who}: no account is asked before the first share`);
  await fits("the two cards");
  await shot("2-cards");
  await page.click(id(card));
  await page.waitForSelector(target, { state: "attached", timeout: 15000 });
  await page.waitForTimeout(700);
  await fits("the first step");
  await shot("3-first-step");
  for (const [n, hash] of [["library", "#/library"], ["history", "#/history"]]) {
    await page.goto(`${base}/${hash}`);
    await page.reload(); // a fresh load: the page before has the same kind of empty box
    const box = page.locator(".fst-empty").first();
    await box.waitFor({ timeout: 15000 });
    check((await box.locator("a, button").count()) >= 1 && (await box.locator("svg").count()) >= 1, `${who}: empty ${n}: a picture, what to do, a button`);
    await fits(`empty ${n}`);
    await shot(`4-empty-${n}`);
  }
  if (big) {
    const small = await page.evaluate(() =>
      [...document.querySelectorAll("main *")].filter((e) => e.checkVisibility() && [...e.childNodes].some((c) => c.nodeType === 3 && c.data.trim()) && parseFloat(getComputedStyle(e).fontSize) < 16).map((e) => e.className));
    check(!small.length, `${who}: nothing is smaller than 16 px ${small.slice(0, 4)}`);
  }
  check(!errors.length, `${who}: no page errors ${errors.slice(0, 2)}`);
  await ctx.close();
}

try {
  const photos = [true, "first-photos", ".sl-ways"];
  if (who === "knitting") await person("tr", { width: 390, height: 844 }, ...photos);
  else if (who === "knitting-pc") await person("tr", { width: 1280, height: 800 }, ...photos);
  else await person("en", { width: 1280, height: 800 }, false, "first-clips", "input[type=file]");
} catch (e) {
  bad++;
  console.log("FAIL", String(e).split("\n").slice(0, 3).join(" "));
}
await browser.close();
console.log(bad ? `First start check FAILED: ${bad}` : "First start check OK");
process.exit(bad ? 1 : 0);
