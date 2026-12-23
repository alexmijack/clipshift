// 1.2.109 the long video on the project page, on a real server with a connected (fake) YouTube (golden_path.py):
//   card -> "Make it" -> made -> the sheet plays exactly the planned length -> a part taken out -> undo brings it
//   back -> taken out again -> a chapter renamed, the others written again (yours stays) -> ticked alone, counted by the
//   big Share -> "Share to YouTube" on the card: one line asks, Cancel, again, yes -> on YouTube, with its link.
//   node frontend/scripts/long-video-check.mjs <app> <project-id> <shots dir> <budget s>
// Last stdout line: {"duration": s, "publish_at": ...}.
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const [app, pid, shots, budgetArg] = process.argv.slice(2);
const budget = Number(budgetArg || 300) * 1000;
const t0 = Date.now();
const say = (m) => console.log(`[long ${((Date.now() - t0) / 1000).toFixed(1)}s] ${m}`);
const fail = (m) => {
  throw new Error(m);
};
const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1366, height: 820 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const view = () => page.evaluate(async (id) => (await fetch(`/api/projects/${encodeURIComponent(id)}/long`)).json(), pid);
const until = async (what, fn) => {
  for (;;) {
    const v = await view();
    if (v.error) fail(`${what}: ${JSON.stringify(v.error)}`);
    if (fn(v)) return v;
    if (Date.now() - t0 > budget) fail(`${what}: not in time (${JSON.stringify({ status: v.status, job: v.job, upload: v.upload })})`);
    await page.waitForTimeout(1000);
  }
};
const made = (v) => !!v.file && !v.job;
const near = (a, b, d = 0.25) => Math.abs(a - b) <= d;

try {
  await page.goto(`${app}/#/p/${encodeURIComponent(pid)}`);
  const card = page.locator('[data-testid="long-card"]');
  await card.waitFor({ timeout: 20000 });
  if ((await view()).picked) fail("a short recording must not be ticked by itself");
  await page.locator('[data-testid="lv-make"]').click();
  const first = await until("making the long video", made);
  await page.waitForSelector('[data-testid="long-card"][data-ready="1"]', { timeout: 30000 });
  if (!near(first.file.duration, first.plan.duration)) fail(`the file has ${first.file.duration} s, the plan ${first.plan.duration} s`);
  say(`made: ${first.source_duration.toFixed(1)} s -> ${first.file.duration.toFixed(1)} s, ${first.plan.cuts.length} cuts`);

  // the sheet: what plays is what goes up; take out 6 seconds, undo, take them out again
  await page.locator('[data-testid="lv-edit"]').click();
  const video = page.locator('[data-testid="lvs-video"]');
  const seek = async (t) => {
    await video.evaluate((v, x) => new Promise((ok) => { v.onseeked = ok; v.currentTime = x; }), t);
    await page.waitForTimeout(400);
  };
  await page.waitForFunction(() => document.querySelector('[data-testid="lvs-video"]')?.readyState >= 1, null, { timeout: 20000 });
  const shown = await video.evaluate((v) => v.duration);
  if (!near(shown, first.file.duration)) fail(`the preview plays ${shown} s, the file has ${first.file.duration} s`);
  const k = first.plan.kept.reduce((a, b) => (b.b - b.a > a.b - a.a ? b : a)); // the longest part
  const take = async () => {
    await page.waitForFunction(() => document.querySelector('[data-testid="lvs-video"]')?.readyState >= 1, null, { timeout: 20000 });
    await seek(k.out + 2);
    await page.locator('[data-testid="lvs-take"]:not([disabled])').click();
    await seek(k.out + 8);
    await page.locator('[data-testid="lvs-take"]:not([disabled])').click();
    return until("the cut", (v) => made(v) && v.plan.cuts.some((c) => c.kind === "yours"));
  };
  const cut = await take();
  if (!(cut.file.duration < first.file.duration - 3)) fail(`taken out, but still ${cut.file.duration} s`);
  await page.screenshot({ path: `${shots}/long-sheet.png` });
  await page.locator('[data-testid="lvs-undo"]:not([disabled])').click();
  const back = await until("undo", (v) => made(v) && v.plan.edits === 0);
  if (!near(back.file.duration, first.file.duration)) fail(`undo gave ${back.file.duration} s, not ${first.file.duration} s`);
  const last = await take();
  say(`taken out: ${first.file.duration.toFixed(1)} -> ${cut.file.duration.toFixed(1)} s, undo, again ${last.file.duration.toFixed(1)} s`);
  // 1.2.113 the chapters: a name of your own, the others written again
  const chapters = async () => (await view()).chapters ?? [];
  const had = await chapters();
  if (had.length < 3 || had[0].t !== 0) fail(`YouTube needs 3 chapters from 0:00: ${JSON.stringify(had)}`);
  const names = page.locator('[data-testid="lvs-chapter"]');
  await names.nth(1).fill("Benim bölümüm ĞÜŞİ");
  await names.nth(1).press("Enter");
  await until("the chapter's name", (v) => v.chapters[1].label === "Benim bölümüm ĞÜŞİ" && v.texts.description.includes("Benim bölümüm ĞÜŞİ"));
  await page.locator('[data-testid="lvs-rewrite"]:not([disabled])').click();
  await page.waitForTimeout(300);
  await until("the names written again", (v) => !v.job);
  const now = await chapters();
  if (now[1].label !== "Benim bölümüm ĞÜŞİ") fail(`my own chapter name is gone: ${now[1].label}`);
  if (now.some((c, i) => c.t !== had[i].t)) fail("writing the names again moved a chapter");
  await page.screenshot({ path: `${shots}/long-chapters.png` });
  say(`chapters: ${now.map((c) => c.label).join(" | ")}`);
  await page.keyboard.press("Escape");
  await page.locator('[data-testid="long-sheet"]').waitFor({ state: "detached", timeout: 20000 });

  // Share: nothing but the long video is ticked
  for (const box of await page.locator('[data-testid="sh-tick"]:checked:not([disabled])').all()) await box.uncheck();
  await page.locator('[data-testid="lv-tick"]').check();
  await page.waitForFunction(() => /\b1\b/.test(document.querySelector('[data-testid="share-go"]')?.textContent ?? ""), null, { timeout: 15000 }).catch(() => fail("Share does not count the long video"));
  await page.screenshot({ path: `${shots}/long-ticked.png` });
  // the card's own button: one line asks first
  await page.locator('[data-testid="lv-share"]').click();
  await page.locator('[data-testid="lv-ask"]').waitFor({ timeout: 5000 });
  await page.screenshot({ path: `${shots}/long-ask.png` });
  await page.keyboard.press("Escape");
  await page.locator('[data-testid="lv-ask"]').waitFor({ state: "detached", timeout: 5000 });
  if ((await view()).upload.share) fail("Cancel still shares");
  await page.locator('[data-testid="lv-share"]').click();
  await page.locator('[data-testid="lv-ask-yes"]').click();
  const up = await until("the upload", (v) => v.upload.status === "scheduled");
  await page.waitForFunction(() => document.querySelector('[data-testid="long-card"] a[href*="youtu"]'), null, { timeout: 30000 }).catch(() => fail("the card has no link to the video"));
  if (!/watch|youtu\.be|studio/.test(up.upload.url) || /shorts/.test(up.upload.url)) fail(`a strange link: ${up.upload.url}`);
  if (errors.length) fail("page errors: " + errors.slice(0, 5).join(" | "));
  say(`on YouTube, public ${up.upload.publish_at}`);
  console.log(JSON.stringify({ duration: last.file.duration, size: last.file.size, title: up.texts.title, publish_at: up.upload.publish_at }));
  await browser.close();
} catch (e) {
  say("FAIL " + e.message);
  await page.screenshot({ path: `${shots}/long-failure.png` }).catch(() => {});
  await browser.close();
  process.exit(1);
}
