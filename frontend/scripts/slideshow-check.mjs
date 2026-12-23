// 1.2.117 / 1.2.118 "Video from photos", as somebody over 50 uses it: only clicks, never a drag, the photos on a phone
// (slideshow_check.py, golden path step 8).
//   node frontend/scripts/slideshow-check.mjs <app> <folder> <shots dir> <budget s> <language>
// <folder> holds good/ (10 photos), bad/ (one broken .jpg), phone/ (3 other photos), many/ (100: 6 twice, 3 blurred, 1 dark), logo/.
// On every screen: letters of 16 px and more, headings of 22 px and more, buttons of 48 px and more, no technical word.
// Last stdout line: {"id", "many", "titles", "frames", "times", ...} for the checks that need the files.
import { mkdirSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const { chromium, devices } = createRequire(import.meta.url)("playwright");
const [app, dir, shots, budgetArg, lang = "en"] = process.argv.slice(2);
const budget = Number(budgetArg || 300) * 1000;
const t0 = Date.now();
const say = (m) => console.log(`[slideshow ${((Date.now() - t0) / 1000).toFixed(1)}s] ${m}`);
const fail = (m) => {
  throw new Error(m);
};
const files = (d) => readdirSync(join(dir, d)).sort().map((f) => join(dir, d, f));
mkdirSync(shots, { recursive: true });
const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });
const context = await browser.newContext({ viewport: { width: Number(process.env.SLIDES_VIEW?.split("x")[0] || 1366), height: Number(process.env.SLIDES_VIEW?.split("x")[1] || 820) } });
// the computer's own file window can't be clicked by a test: the page uses its normal file field instead, and the
// call it would make (the Pictures folder first) is kept to be checked
await context.addInitScript((l) => {
  if (!localStorage.getItem("cf-lang")) localStorage.setItem("cf-lang", l);
  window.__asked = [];
  window.showOpenFilePicker = (o) => {
    window.__asked.push(o);
    return Promise.reject(new DOMException("test", "NotAllowedError"));
  };
}, lang);
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const id = (x) => page.locator(`[data-testid="${x}"]`);
const left = () => Math.max(1000, budget - (Date.now() - t0));
const until = async (what, fn, ms = 20000) => {
  const end = Date.now() + Math.min(ms, left());
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() > end) {
      await page.screenshot({ path: join(shots, "failed.png"), fullPage: true });
      fail(`${what}: not in time`);
    }
    await page.waitForTimeout(40);
  }
};

// ------------------------------------------------------------------ what every screen has to keep
const TECH = /\b(render\w*|bitrate|export\w*|LUFS|codec|encod\w*|fps|MP4|H\.?264|GPU|CPU|Whisper|LLM|Ollama|API|pixels?|piksel|json|server|sunucu|cache|upload ?job)\b/i;
let shotNo = 0;
const times = {};
async function screen(name, root = ".sl-page", scale = true) {
  await page.waitForTimeout(450); // a dialog has finished opening
  const bad = await page.evaluate(
    ([sel, size]) => {
      const out = [];
      const seen = (e) => {
        const r = e.getBoundingClientRect();
        const s = getComputedStyle(e);
        if (r.width < 2 || r.height < 2 || s.visibility === "hidden" || s.display === "none" || Number(s.opacity) === 0 || s.clipPath !== "none") return false;
        return !e.closest(".sr-only") && e.checkVisibility();
      };
      for (const r of document.querySelectorAll(sel)) {
        for (const e of r.querySelectorAll("*")) {
          if (!seen(e)) continue;
          const own = [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent.trim()).join(" ").trim();
          const px = parseFloat(getComputedStyle(e).fontSize);
          if (own && /[\p{L}\p{N}]/u.test(own) && px < 16) out.push(`letters ${px}px: "${own.slice(0, 50)}"`);
          if (/^H[12]$/.test(e.tagName) && px < 22) out.push(`heading ${px}px: "${own}"`);
          if (size && e.matches("button:not(.toggle), a.btn, summary, .sl-page input:not([type=checkbox]):not([hidden]), .sl-ask input:not([type=checkbox]):not([hidden]), textarea") && e.getBoundingClientRect().height < 47.5)
            out.push(`button ${Math.round(e.getBoundingClientRect().height)}px high: "${(e.textContent || e.getAttribute("aria-label") || e.tagName).trim().slice(0, 50)}"`);
          if (own && e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflowX !== "visible" && e.tagName !== "INPUT") out.push(`cut off: "${own.slice(0, 50)}"`);
        }
        const main = [...r.querySelectorAll(".btn-primary")].filter(seen);
        if (main.length > 1) out.push(`${main.length} main buttons: ${main.map((b) => b.textContent.trim()).join(" | ")}`);
      }
      if (document.documentElement.scrollWidth > innerWidth + 1) out.push(`the page scrolls sideways (${document.documentElement.scrollWidth} > ${innerWidth})`);
      return { out, text: [...document.querySelectorAll(sel)].map((r) => r.innerText).join("\n") };
    },
    [root, scale],
  );
  shotNo++;
  await page.screenshot({ path: join(shots, `${String(shotNo).padStart(2, "0")}-${name}.png`), fullPage: root === ".sl-page" });
  // a song's or a photo's own file name may say what it likes
  const word = bad.text.replace(/\S+\.(mp3|mp4|wav|m4a|jpe?g|png|heic|webp|avif)\b/gi, "").replace(/MP3[^.。]*M4A/g, "").match(TECH);
  if (word) bad.out.push(`technical word: "${word[0]}"`);
  if (bad.out.length) fail(`${name}: ${bad.out.slice(0, 8).join("; ")}`);
}
const choose = async (button, list) => {
  const [c] = await Promise.all([page.waitForEvent("filechooser", { timeout: 10000 }), button.click()]);
  const at = Date.now();
  await c.setFiles(list);
  return at;
};
const count = () => page.locator(".sl-grid > li").count();
const order = () => page.locator(".sl-grid > li").evaluateAll((l) => l.map((x) => x.dataset.photo));
const canvas = () => id("sl-canvas").evaluate((c) => c.toDataURL("image/png"));
const full = () => until("all pictures of this moment", async () => (await id("sl-canvas").getAttribute("data-full")) === "1", 30000);
const seek = async (f) => {
  await id("sl-seek").evaluate((el, v) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, String(v));
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }, f);
  await page.waitForTimeout(80);
  await full();
};
const note = (n) => id(`sl-note-${n}`);
const server = (pid) => page.evaluate((p) => fetch(`/api/slideshow/${p}`).then((r) => r.json()), pid);
const idNow = () => decodeURIComponent(page.url().split("/").pop());
const changed = async (what, before) => {
  const at = Date.now();
  await until(`${what}: the picture changes`, async () => (await canvas()) !== before, 8000);
  times[what] = Date.now() - at;
};
const ready = async (what) => {
  const at = Date.now();
  await until(`${what}: the video is ready`, () => id("sl-share").evaluateAll((b) => b.some((x) => !x.disabled)), 300000); // one look: the button may go away between two
  return Date.now() - at;
};
const press = async (x, n = 0) => {
  await id(x).nth(n).scrollIntoViewIfNeeded();
  await id(x).nth(n).click();
};
const write = async (x, text) => {
  const f = id(x);
  await f.scrollIntoViewIfNeeded();
  await f.fill(text);
  await f.press("Enter");
};
const firstPreview = () => until("the first preview", async () => (await id("sl-canvas").count()) && (await id("sl-canvas").getAttribute("data-ready")) === "1", 40000);

// a phone with a camera: it opens the address of the code on the screen
const phone = async (name) => {
  await id("sl-qr").waitFor({ timeout: 15000 });
  const url = await id("sl-qr").getAttribute("data-url");
  if (!/^http:\/\/(127\.0\.0\.1|192\.168\.|10\.|172\.)/.test(url)) fail(`the code leads out of the home network: ${url}`);
  const ctx = await browser.newContext({ ...devices["iPhone 13"], acceptDownloads: true });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`phone: ${e.message}`));
  const asked = [];
  p.on("request", (r) => asked.push(r.url()));
  await p.goto(url);
  return { ctx, p, url, asked, shot: (x) => p.screenshot({ path: join(shots, `phone-${name}-${x}.png`), fullPage: true }) };
};
const phoneRules = async (p, what) => {
  const bad = await p.evaluate(() => {
    const out = [];
    for (const e of document.querySelectorAll("body *")) {
      const r = e.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      const own = [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
      if (own && parseFloat(getComputedStyle(e).fontSize) < 16) out.push(`small letters: ${e.textContent.slice(0, 40)}`);
      if (e.matches("button, a.btn") && r.height < 48) out.push(`small button: ${e.textContent}`);
    }
    if (document.documentElement.scrollWidth > innerWidth + 1) out.push("the page scrolls sideways");
    return out;
  });
  if (bad.length) fail(`phone, ${what}: ${bad.slice(0, 5).join("; ")}`);
};

try {
  // ---------------------------------------------------------------- the first screen, the help, choosing
  await page.goto(`${app}/#/`);
  await id("sl-home").waitFor({ timeout: 30000 });
  await page.waitForTimeout(3500); // the opening picture has gone
  await page.screenshot({ path: join(shots, "00-home.png") });
  const card = await id("sl-home").boundingBox();
  if (card.height < 90) fail(`the card on the first screen is small (${card.height} px)`);
  await id("sl-home").click();
  await id("sl-guide").waitFor({ timeout: 15000 });
  await screen("start-help");
  await page.locator(".sl-guide input[type=checkbox]").check();
  await id("sl-guide-close").click();
  await page.reload();
  await id("sl-choose").waitFor();
  await page.waitForTimeout(600);
  if (await id("sl-guide").count()) fail("the help is back after 'don't show again'");
  await screen("start");

  // ---------------------------------------------------------------- 1: the photos are on the phone
  await id("sl-from-phone").click();
  const p1 = await phone("photos");
  await screen("phone-code", ".modal");
  await until("the phone is seen", async () => await id("sl-phone-seen").count());
  await screen("phone-seen", ".modal");
  await phoneRules(p1.p, "choosing");
  await p1.shot("1-choose");
  const [pc] = await Promise.all([p1.p.waitForEvent("filechooser"), p1.p.locator("#b").click()]);
  if (!pc.isMultiple()) fail("the phone can choose only one photo");
  let at = Date.now();
  await pc.setFiles(files("phone"));
  await until("the photos of the phone", async () => (await count()) === files("phone").length, 60000);
  await note("phone").waitFor({ timeout: 15000 });
  times.from_phone = Date.now() - at;
  await p1.p.waitForFunction(() => document.getElementById("b").offsetParent !== null);
  await p1.shot("2-done");
  if (await id("sl-phone").count()) fail("the window with the code is still open");
  const byPhone = await server(idNow());
  if (byPhone.photos.map((p) => p.name).join() !== files("phone").map((f) => f.split(/[\\/]/).pop()).join()) fail(`the phone's photos are not in the order of their days: ${byPhone.photos.map((p) => p.name)}`);
  const out = p1.asked.filter((u) => new URL(u).host !== new URL(p1.url).host);
  if (out.length) fail(`the phone's page asked the internet: ${out}`);
  // one code, one phone: somebody else who sees the code gets nothing
  const other = await (await browser.newContext({ ...devices["iPhone 13"] })).newPage();
  if ((await other.goto(p1.url)).status() !== 410) fail("a second phone can use the same code");
  await other.screenshot({ path: join(shots, "phone-photos-3-second-phone.png") });
  await other.context().close();
  await p1.ctx.close();
  await screen("from-phone");
  say(`${files("phone").length} photos from the phone in ${times.from_phone} ms`);

  // ---------------------------------------------------------------- 2: ten photos of this computer
  await page.goto(`${app}/#/slideshow`);
  await page.reload();
  await id("sl-choose").waitFor();
  const good = files("good");
  at = await choose(id("sl-choose"), [...good, ...files("bad")]);
  const asked = await page.evaluate(() => window.__asked[0]);
  if (asked?.startIn !== "pictures" || !asked.multiple) fail(`the file window does not start in the Pictures folder: ${JSON.stringify(asked)}`);
  await firstPreview();
  times.first_preview = Date.now() - at;
  await until("all photos", async () => (await count()) === 10, 60000);
  times.all_photos = Date.now() - at;
  await note("skipped").waitFor({ timeout: 10000 });
  const pid = idNow();
  const length = () => id("sl-length").innerText();
  say(`10 photos in ${times.all_photos} ms (first preview ${times.first_preview} ms), the broken one skipped: "${await note("skipped").locator("p").innerText()}"`);
  await page.waitForTimeout(6000);
  if (!(await note("skipped").count())) fail("the message went away by itself");
  await screen("photos");
  await note("skipped").locator("button").last().click();
  if ((await page.locator(".sl-bigplay").count()) === 0) await id("sl-play").click(); // it plays by itself once: stop

  // ---------------------------------------------------------------- what kind of video: five, each one looks different
  const first = await server(pid);
  if (first.kind.value !== "beforeafter" || first.kind.own !== null) fail(`photos of ten days are not before / after by themselves: ${JSON.stringify(first.kind)}`);
  if ((await page.locator(".sl-kind").count()) !== 5) fail("there are not five kinds");
  const looks = new Set();
  for (const k of ["steps", "progress", "product", "memory", "beforeafter"]) {
    await press(`sl-kind-${k}`);
    await until(`kind ${k}`, async () => (await server(pid)).kind.value === k);
    await page.waitForTimeout(200);
    const s = await server(pid);
    await seek(Math.round(s.timeline.segments[0].len * 0.5));
    looks.add(await canvas());
    const kinds = s.frames.tall.overlays.map((o) => o.kind);
    if (k === "steps" && kinds.filter((x) => x === "tag").length !== 10) fail("not every step has its number");
    if (k === "progress" && kinds.filter((x) => x === "tag").length < 5) fail("the days are not on the photos");
    if (k === "beforeafter" && (kinds.filter((x) => x === "side").length !== 2 || s.timeline.segments[0].from == null || s.timeline.segments.length !== 10)) fail("before / after has no divider");
    if (s.length.total < 15 || s.length.total > 60) fail(`${k}: ${s.length.total} seconds by itself`);
  }
  if (looks.size !== 5) fail(`only ${looks.size} of the 5 kinds look different`);
  await screen("before-after");

  // before and after: any two photos
  const o0 = await order();
  await press("sl-pick", 3);
  await press("sl-before");
  await until("another 'before'", async () => (await server(pid)).before === o0[3]);
  await press("sl-picked-done");
  await id("sl-undo").click();
  await until("undo 'before'", async () => (await server(pid)).before === o0[0]);

  // ---------------------------------------------------------------- order: arrows, far, undo
  const cardOf = (i) => page.locator(".sl-grid > li").nth(i);
  await cardOf(0).locator('[data-testid="sl-later"]').click();
  const o1 = await order();
  if (o1[0] !== o0[1] || o1[1] !== o0[0]) fail("the right arrow did not move the photo");
  await cardOf(1).locator('[data-testid="sl-earlier"]').click();
  if (String(await order()) !== String(o0)) fail("the left arrow did not move it back");
  await press("sl-pick", 0);
  await screen("picked");
  await press("sl-here", 4); // under photo 6
  if ((await order())[5] !== o0[0]) fail("'Move here' did not move the photo");
  await press("sl-first");
  if (String(await order()) !== String(o0)) fail("'To the start' did not move it back");
  await press("sl-last");
  if ((await order())[9] !== o0[0]) fail("'To the end' did not move the photo");
  await press("sl-first");
  const words = lang === "tr" ? "Çukur kazıldı" : "The first day";
  await write("sl-text", words);
  await until("the words on the photo", async () => (await server(pid)).photos[0].text === words);
  await press("sl-picked-done");
  await until("the order is saved", async () => String((await server(pid)).photos.map((p) => p.id)) === String(o0));
  await cardOf(4).locator('[data-testid="sl-delete"]').click();
  await until("one photo less", async () => (await count()) === 9);
  await note("removed").waitFor();
  await screen("deleted");
  await note("removed").locator("button").first().click();
  await until("the photo is back", async () => String(await order()) === String(o0));

  // ---------------------------------------------------------------- one slider for the length, and its limits
  const auto = (await server(pid)).length;
  await press("sl-longer");
  await until("longer", async () => (await server(pid)).length.total === auto.total + 2);
  await press("sl-shorter");
  await press("sl-shorter");
  await until("shorter", async () => (await server(pid)).length.total === auto.total - 2);
  const box = await id("sl-length-range").boundingBox();
  await page.mouse.click(lang === "ar" ? box.x + 3 : box.x + box.width - 3, box.y + box.height / 2);
  await id("sl-limit").waitFor();
  const max = (await until("the limit is saved", async () => ((await server(pid)).length.total >= 179 ? await server(pid) : null))).length;
  await press("sl-longer");
  await page.waitForTimeout(300);
  if ((await server(pid)).length.total > max.max || max.max > 180) fail("the video got longer than the platforms allow");
  await screen("limit");
  await press("sl-length-auto");
  await until("the usual length", async () => (await server(pid)).length.total === auto.total);
  if ((await page.locator('.sl-page input[type="range"]').count()) !== 2) fail("there is more than one slider next to the video's own line");
  await page.keyboard.press("Control+z");
  await until("Ctrl+Z", async () => (await server(pid)).length.total !== auto.total);
  await page.keyboard.press("Control+y");
  await until("Ctrl+Y", async () => (await server(pid)).length.total === auto.total);

  // ---------------------------------------------------------------- the business: once, then in every video
  await press("sl-biz-open");
  await id("sl-biz").waitFor();
  await screen("business", ".modal");
  const biz = id("sl-biz").locator("input[type=text], input:not([type])");
  for (const [i, x] of ["Mavi Havuz", "0532 000 00 00", "@mavihavuz", "Antalya"].entries()) await biz.nth(i).fill(x);
  await id("sl-logo-file").setInputFiles(files("logo")[0]);
  await id("sl-biz").locator(".sl-biz-logo img").waitFor({ timeout: 15000 });
  await screen("business-filled", ".modal");
  await id("sl-biz-done").click();
  const b = await until("the closing card", async () => {
    const s = await server(pid);
    return s.timeline.end === "card" && s.business.phone && s.business.logo && s.business.city ? s : null;
  });
  if (b.business.instagram !== "mavihavuz" || b.settings.outro !== true) fail(`the business is not right: ${JSON.stringify(b.business)}`);
  if (!b.frames.tall.overlays.some((o) => o.kind === "mark")) fail("the logo is not in the corner");
  if (!b.words.description.includes("0532 000 00 00")) fail("the phone number is not in the text under the video");
  await seek(b.timeline.frames - 2);
  await screen("closing-card");

  // ---------------------------------------------------------------- other settings: styles, the text at the start, upright + wide
  await id("sl-more").locator("summary").first().click();
  if (await id("sl-outro").count()) fail("the SharkyClips logo can be added to the closing card");
  await press("sl-kind-memory");
  for (const look of ["slide", "zoom", "dip", "crossfade", "auto"]) {
    await press(`sl-look-${look}`);
    await until(`look ${look}`, async () => (await server(pid)).settings.transition === (look === "auto" ? null : look));
    await page.waitForTimeout(150);
    const s = await server(pid);
    await seek(s.timeline.segments[1].start + Math.round(s.timeline.xfade / 2) - 1);
    looks.add(await canvas());
  }
  if (looks.size < 9) fail(`the styles look alike (${looks.size} different pictures)`);
  await press("sl-kind-beforeafter");
  const start = lang === "tr" ? "Havuz nasıl yapıldı" : "How the pool grew";
  if ((await server(pid)).hook_text !== "") fail(`a text at the start nobody wrote: ${(await server(pid)).hook_text}`);
  await write("sl-hook-text", start);
  await until("the text at the start", async () => (await server(pid)).hook_text === start);
  await seek(60);
  await screen("settings");
  await press("sl-format-both");
  await id("sl-shape-wide").waitFor({ timeout: 15000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  const frames = [];
  const tl = (await server(pid)).timeline;
  const moments = [0, Math.round(tl.segments[0].len * 0.33), Math.round(tl.segments[0].len * 0.8), tl.segments[0].len + 3, tl.segments[4].start + 8, tl.outro_at - 1, tl.outro_at + 6, tl.frames - 1];
  for (const shape of ["wide", "tall"]) {
    await id(`sl-shape-${shape}`).click();
    await page.waitForTimeout(200);
    for (const f of moments) {
      await seek(f);
      frames.push({ shape, frame: f, png: (await canvas()).split(",")[1] });
    }
    await seek(moments[2]);
    await screen(`preview-${shape}`);
  }
  for (const skin of ["instagram", "tiktok", "shorts"]) {
    await id(`sl-skin-${skin}`).click();
    await id("sl-skin-layer").waitFor();
    await screen(`looks-like-${skin}`);
  }
  await id("sl-skin-plain").click();

  // ---------------------------------------------------------------- saved by itself: closed and opened again
  const saved = await server(pid);
  await page.goto(`${app}/#/`);
  await id("sl-home").click();
  await id("sl-go-on").waitFor();
  await page.waitForTimeout(400);
  await screen("go-on");
  await id("sl-go-on").click();
  await until("the same photos", async () => (await count()) === 10);
  const now = await server(pid);
  if (String(await order()) !== String(o0) || now.hook_text !== saved.hook_text || now.settings.format !== "both" || now.photos[0].text !== words) fail("something was lost after closing");

  // ---------------------------------------------------------------- step 3: the video and its title; no music to choose
  await id("sl-next").click();
  await id("sl-cancel").waitFor({ timeout: 15000 });
  await screen("making");
  await id("sl-cancel").click();
  await id("sl-make").waitFor();
  await id("sl-make").click();
  at = Date.now();
  await ready("the first time");
  times.two_videos = Date.now() - at;
  const v = await server(pid);
  if (!v.exports.tall?.fresh || !v.exports.wide?.fresh || v.exports.tall.duration !== v.length.total) fail(`the videos are not right: ${JSON.stringify(v.exports)} (${v.length.total} s)`);
  await until("the texts", async () => !(await id("sl-looking").count()), 180000);
  if ((await id("sl-title").count()) < 3) fail("fewer than three titles");
  await id("sl-music-line").waitFor();
  if ((await page.locator('[data-testid^="sl-music-"]:not([data-testid="sl-music-line"]), [data-testid^="sl-song"], .sl-page audio').count()) > 0) fail("there is music to choose");
  const song = await page.evaluate((p) => fetch(`/api/slideshow/${p}/song?filename=a.mp3`, { method: "PUT", body: "x" }).then((r) => r.status), pid);
  if (![404, 405].includes(song)) fail(`a song can still be added (${song})`);
  await screen("share");
  const second = await id("sl-title").nth(1).innerText();
  await id("sl-title").nth(1).click();
  await until("the title", async () => (await server(pid)).words.title === second);
  await page.waitForTimeout(700);
  await ready("with the title");

  // ---------------------------------------------------------------- one clear question; YouTube and Facebook go by themselves
  await id("sl-share").click();
  await id("sl-ask").waitFor();
  await screen("ask", ".modal");
  const askText = await id("sl-ask").innerText();
  if (!/YouTube/.test(askText) || !/Facebook/.test(askText)) fail(`the question doesn't say where: ${askText}`);
  // 1.2.119: with Instagram connected by itself (the golden path's step 6) the question is "your music or right away";
  // "I'll choose the music" = YouTube + Facebook go now and the phone opens at once (Instagram / TikTok from the phone)
  const musicAsk = (await id("sl-music-own").count()) > 0;
  await id(musicAsk ? "sl-music-own" : "sl-yes").click();
  const kindOf = (p) => id(`sl-res-${p}`).getAttribute("data-kind", { timeout: 2000 }).catch(() => null);
  let link = null;
  const sharedNow = async () => {
    await until("shared", async () => (await kindOf("youtube")) === "out" && (await kindOf("facebook")) === "out", 150000);
    if ((await id("sl-res-youtube").locator("a").count()) !== 2) fail("the upright and the wide video are not both on YouTube");
    if (!musicAsk && ((await kindOf("reels")) || (await kindOf("tiktok")))) fail("Instagram or TikTok got the video by itself");
    if (musicAsk && [await kindOf("reels"), await kindOf("tiktok")].includes("out")) fail("Instagram or TikTok got the video by itself");
    await screen("result", ".modal");
    link = await id("sl-res-youtube").locator("a").first().getAttribute("href");
  };
  if (!musicAsk) await sharedNow();

  // ---------------------------------------------------------------- "Send to the phone": the video, the text, the app
  if (!musicAsk) await id("sl-to-phone").click();
  const p2 = await phone("video");
  await until("the phone is seen", async () => await id("sl-phone-seen").count());
  await screen("phone-video-seen", ".modal");
  await phoneRules(p2.p, "the video");
  await p2.p.locator("#v").evaluate((x) => x.load());
  await p2.shot("3-video");
  const [dl] = await Promise.all([p2.p.waitForEvent("download"), p2.p.locator("#d").click()]);
  const onPhone = join(shots, "on-the-phone.mp4");
  await dl.saveAs(onPhone);
  await id("sl-phone-saved").waitFor({ timeout: 20000 });
  await p2.p.locator("#c").click();
  await p2.p.locator("#c.ok").waitFor();
  const text = await p2.p.locator("#t").inputValue();
  if (!text.includes("0532 000 00 00") || !/#/.test(text)) fail(`the text for the phone is not right: ${text}`);
  const apps = await p2.p.locator("[data-app]").evaluateAll((l) => l.map((x) => x.getAttribute("href")));
  if (!/^instagram:/.test(apps[0]) || (await p2.p.locator(".pics li").count()) !== 3) fail(`the links to the apps or the three pictures are missing: ${apps}`);
  await p2.p.waitForTimeout(400);
  await p2.shot("4-video-saved");
  await p2.ctx.close();
  await screen("phone-video-saved", ".modal");
  await id("sl-phone-ok").click();
  await until("sent to the phone", async () => (await kindOf("reels")) === "phone" && (await kindOf("tiktok")) === "phone");
  if (musicAsk) await sharedNow();
  await screen("result-phone", ".modal");

  // ---------------------------------------------------------------- "Share from this computer": the last step by hand
  await id("sl-here-share").click();
  await until("by hand", async () => (await page.locator('[data-testid="shs-st-reels"][data-kind="hand"]').count()) && (await page.locator('[data-testid="shs-st-tiktok"][data-kind="hand"]').count()), 60000);
  await page.locator('[data-testid="shs-st-reels"] button').first().click();
  await id("help-reels").waitFor({ timeout: 20000 });
  await page.waitForTimeout(600);
  await screen("last-step", ".modal");
  await page.locator(".shs-done-btn").click();
  await id("sl-res-done").click();
  await page.waitForTimeout(400);
  await id("sl-share").click();
  await id("sl-result").waitFor();
  if (await id("sl-yes").count()) fail("the same video could be shared a second time");

  // ---------------------------------------------------------------- the same photos in a new video: not a second time either
  await page.goto(`${app}/#/slideshow`);
  await page.reload();
  await choose(id("sl-choose"), good);
  await until("the photos", async () => (await count()) === 10, 60000);
  await page.waitForTimeout(500);
  await id("sl-next").click();
  await ready("the twin");
  await id("sl-share").click();
  await id("sl-result").waitFor();
  if ((await kindOf("youtube")) !== "out" || (await id("sl-yes").count())) fail("a second video of the same photos could be shared");
  await id("sl-res-done").click();

  // ---------------------------------------------------------------- 3: a hundred photos, some blurred, dark or twice
  await page.goto(`${app}/#/slideshow`);
  await page.reload();
  at = await choose(id("sl-choose"), files("many"));
  await firstPreview();
  times.hundred_first = Date.now() - at;
  await until("a hundred photos", async () => (await count()) === 100, 180000);
  times.hundred = Date.now() - at;
  await id("sl-tidy").waitFor({ timeout: 20000 });
  const many = idNow();
  const poor = (await server(many)).tidy;
  if (poor.similar.length !== 6 || poor.blurry.length !== 3 || poor.dark.length !== 1) fail(`blurred, dark and double photos: ${JSON.stringify({ s: poor.similar.length, b: poor.blurry.length, d: poor.dark.length })}`);
  await screen("tidy", ".modal");
  await id("sl-tidy-yes").click();
  await until("ten photos less", async () => (await count()) === 90);
  await note("tidy").locator("button").first().click();
  await until("they are back", async () => (await count()) === 100);
  if (await id("sl-tidy").count()) fail("it asks a second time");
  await page.keyboard.press("Control+y");
  await until("without them again", async () => (await count()) === 90);
  await id("sl-many").waitFor({ timeout: 30000 });
  if ((await page.locator('[data-testid^="sl-many-"][data-tip="1"]').count()) !== 1) fail("there is no suggestion for many photos");
  await screen("many");
  const hundred = await server(many);
  if (hundred.length.total > 60) fail(`90 photos take ${hundred.length.total} seconds`);
  await id("sl-many-best").click();
  await until("the best twenty", async () => (await count()) === 20);
  await note("best").locator("button").first().click();
  await until("all of them again", async () => (await count()) === 90);
  say(`100 photos in ${times.hundred} ms (first preview ${times.hundred_first} ms)`);

  if (errors.length) fail(`errors on the page: ${errors.join("; ")}`);
  const w = (await server(pid)).words;
  console.log(JSON.stringify({ id: pid, many, titles: w.titles, title: second, words: w, language: v.language, frames, times, link, max: max.max, seconds: v.length.total, card_at: tl.outro_at, order: o0, text, on_phone: onPhone }));
} catch (e) {
  await page.screenshot({ path: join(shots, "failed.png"), fullPage: true }).catch(() => {});
  console.error(`slideshow check FAILED: ${e.message}${errors.length ? ` (page errors: ${errors.join("; ")})` : ""}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
