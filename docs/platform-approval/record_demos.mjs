// Browser half of docs/platform-approval/record_demos.py (run by it, never alone): records one review video in
// Microsoft Edge (headless, 1920x1080) against SharkyClips on a throwaway settings folder with fake platforms.
//
//   node docs/platform-approval/record_demos.mjs tiktok|instagram|google '<json: app, pid, out, privacy>'
//
// Each step shows a caption bar (the screencast.md captions) and a visible pointer. When the browser needs the
// posted clip's numbers it prints "NEED numbers" and waits for "OK" on stdin (record_demos.py fills them in on
// the fake platform and restarts the app, whose first publish-loop tick fetches them).
// cfg.real (record_real.py): the platform's real consent page. This browser never opens it; it prints
// "NEED consent <url>", a plain browser shows the page to the account's owner, and the film of that window is put
// into the video here (cuts: [from, to, "consent"]).
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = createRequire(resolve("frontend/package.json"))("playwright");
const [scenario, raw] = process.argv.slice(2);
const cfg = JSON.parse(raw);
const { app, pid, out, privacy } = cfg;
mkdirSync(out, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const W = 1280, H = 720; // CSS pixels; x1.5 = 1920x1080 frames, so the text is big enough to read
const stdin = createInterface({ input: process.stdin });
const lines = stdin[Symbol.asyncIterator]();

// the flag: without it the recording is 1280x720 in a corner of a gray 1920x1080 frame
const browser = await chromium.launch({ channel: "msedge", headless: true, args: ["--force-device-scale-factor=1.5"] });
const ctx = await browser.newContext({
  viewport: { width: W, height: H },
  deviceScaleFactor: 1.5,
  recordVideo: { dir: out, size: { width: 1920, height: 1080 } },
  extraHTTPHeaders: cfg.header[1] ? { [cfg.header[0]]: cfg.header[1] } : {}, // the stand-in consent pages answer only this browser
});
await ctx.addInitScript(() => {
  // the app would open the sign-in page in a tab of its own too: the recorder shows it in its place instead
  window.open = () => ({ closed: false, close() {}, focus() {}, location: {} });
  try {
    if (location.port && location.protocol === "http:") {
      localStorage.setItem("cf-theme", "dark");
      localStorage.setItem("cf-lang", "en");
      localStorage.setItem("cf-lang-set", "1");
      sessionStorage.setItem("sc-splash-shown", "1");
    }
  } catch {}
  const ensure = () => {
    if (!document.body || document.getElementById("demo-pointer")) return;
    const p = document.createElement("div");
    p.id = "demo-pointer";
    p.style.cssText =
      "position:fixed;left:-40px;top:-40px;width:22px;height:22px;z-index:2147483647;pointer-events:none;" +
      "transition:transform .12s;filter:drop-shadow(0 1px 2px rgba(0,0,0,.6))";
    p.innerHTML =
      '<svg viewBox="0 0 24 24" width="22" height="22"><path d="M3 2l7.5 19 2.6-7.9L21 10.5z" fill="#fff" stroke="#111" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    document.body.appendChild(p);
    const c = document.createElement("div");
    c.id = "demo-caption";
    c.style.cssText =
      "position:fixed;left:50%;bottom:22px;transform:translateX(-50%);max-width:min(1100px,92vw);z-index:2147483646;" +
      "pointer-events:none;background:rgba(10,14,24,.9);color:#fff;font:600 19px/1.4 'Segoe UI',system-ui,sans-serif;" +
      "padding:12px 22px;border-radius:12px;box-shadow:0 6px 24px rgba(0,0,0,.35);text-align:center;display:none";
    document.body.appendChild(c);
    const step = document.createElement("div");
    step.id = "demo-step";
    step.style.cssText =
      "position:fixed;right:14px;top:12px;z-index:2147483646;pointer-events:none;background:rgba(10,14,24,.82);" +
      "color:#cfe3ff;font:600 13px 'Segoe UI',system-ui,sans-serif;padding:5px 11px;border-radius:8px;display:none";
    document.body.appendChild(step);
    document.addEventListener("mousemove", (e) => {
      p.style.left = e.clientX - 3 + "px";
      p.style.top = e.clientY - 2 + "px";
    }, true);
    document.addEventListener("mousedown", () => (p.style.transform = "scale(.8)"), true);
    document.addEventListener("mouseup", () => (p.style.transform = ""), true);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ensure);
  else ensure();
  new MutationObserver(ensure).observe(document, { childList: true, subtree: true });
});
const page = await ctx.newPage();
const videoStart = Date.now(); // the recording starts with the page
const cuts = []; // [from, to] seconds of the video to leave out (long waits), done by record_demos.py
const at = () => (Date.now() - videoStart) / 1000;
let mouse = { x: W / 2, y: H / 2 };
let caption = "", stepTag = "";

async function paint() {
  await page.waitForLoadState("domcontentloaded");
  await page.waitForFunction(() => !!document.getElementById("demo-caption"), null, { timeout: 15000 });
  await page.evaluate(([c, s, m]) => {
    const el = document.getElementById("demo-caption");
    el.textContent = c;
    el.style.display = c ? "block" : "none";
    const st = document.getElementById("demo-step");
    st.textContent = s;
    st.style.display = s ? "block" : "none";
    const p = document.getElementById("demo-pointer");
    p.style.left = m.x - 3 + "px";
    p.style.top = m.y - 2 + "px";
  }, [caption, stepTag, mouse]);
}
async function cap(text, step = stepTag, hold = 0) {
  caption = text;
  stepTag = step;
  await paint();
  if (hold) await sleep(hold);
}
async function go(url, sel, ms = 900) {
  await page.goto(url, { waitUntil: "load" });
  if (sel) await page.waitForSelector(sel, { timeout: 60000 });
  await page.evaluate(() => document.fonts.ready);
  await paint();
  await sleep(ms);
}
async function moveTo(loc) {
  await loc.scrollIntoViewIfNeeded();
  const b = await loc.boundingBox();
  if (!b) throw new Error("no box for " + loc);
  const x = b.x + Math.min(b.width / 2, 60), y = b.y + b.height / 2;
  await page.mouse.move(x, y, { steps: 18 });
  mouse = { x, y };
  await sleep(350);
}
async function click(loc, after = 700) {
  await moveTo(loc);
  await loc.click();
  await sleep(after);
}
async function settled() {
  await page.waitForLoadState("load");
  await page.evaluate(() => document.fonts.ready).catch(() => {});
  await paint();
}
async function shot(name) {
  await page.screenshot({ path: join(out, `${name}.png`) }).catch(() => {});
}
async function scrollTo(sel, top = 90) {
  await page.evaluate(([s, t]) => {
    const el = document.querySelector(s);
    if (el) window.scrollBy({ top: el.getBoundingClientRect().top - t, behavior: "smooth" });
    const box = el && el.closest(".modal-body, .modal, [role=dialog]");
    if (box && box !== el) box.scrollBy({ top: el.getBoundingClientRect().top - box.getBoundingClientRect().top - t, behavior: "smooth" });
  }, [sel, top]);
  await sleep(900);
}
const DARK = "data:text/html,<body style='margin:0;background:%230b1020'></body>"; // dark, like the app
const NAME = { tiktok: "TikTok", reels: "Instagram", youtube: "YouTube" };

// ------------------------------------------------------------------ shared steps

async function intro(anchor, text) {
  await go(`${app}/#/`, ".ez-create, .ez-drop", 600);
  await cap(text, "1", 4500);
  await go(`${privacy}#${anchor}`, "h1", 300);
  await cap(text, "1", 1800);
  await page.evaluate(() => window.scrollBy({ top: 140, behavior: "smooth" }));
  await cap(text, "1", 3500);
}

// Connect: the app asks its server to open the platform's page (in the recording that opens nothing); the
// recorder takes the URL from the answer and opens it in this tab, so one video shows the whole flow.
async function connect(p, waitSel) {
  const api = p === "youtube" ? "/api/youtube/connect" : `/api/platforms/${p}/official/connect`;
  const answer = page.waitForResponse((r) => r.url().endsWith(api) && r.request().method() === "POST", { timeout: 30000 });
  return {
    async open() {
      const r = await answer;
      const { url } = await r.json();
      await sleep(900);
      if (cfg.real) {
        const from = at();
        await page.goto(DARK);
        console.log("NEED consent " + url);
        const ok = await lines.next();
        if (ok.value !== "OK") throw new Error("the account was not connected: " + ok.value);
        await page.goto(`${app}/#/settings`, { waitUntil: "load" });
        await page.waitForSelector(".sacc-list", { timeout: 60000 });
        await paint();
        await sleep(1500);
        cuts.push([from, at() - 0.2, "consent"]);
        return false;
      }
      await page.goto(url, { waitUntil: "load" });
      await page.waitForSelector(waitSel, { timeout: 30000 });
      await settled();
      return true; // a stand-in page: the steps on it are driven here
    },
  };
}

function row(p) {
  return page.locator(".sacc-row").filter({ has: page.locator(".sacc-name", { hasText: new RegExp(`^${NAME[p]}$`) }) });
}

async function openAccounts(text, step) {
  await go(`${app}/#/settings`, ".sacc-list", 400);
  await scrollTo(".sacc", 80);
  await cap(text, step, 2600);
}

async function boardAndShare(clipIndex, platform, text, step) {
  await go(`${app}/#/p/${pid}`, ".share-grid .sh-card", 1200);
  await cap(text, step, 1500);
  // only this clip ticked
  const all = page.locator('[data-testid="share-select-all"]');
  if (await all.count()) {
    if ((await all.getAttribute("data-all")) !== "1") await all.click();
    await page.waitForSelector('[data-testid="share-select-all"][data-all="1"]');
    await all.click();
    await page.waitForFunction(() => ![...document.querySelectorAll('[data-testid="sh-tick"]')].some((e) => e.checked));
  }
  await click(page.locator('[data-testid="sh-tick"]').nth(clipIndex), 900);
  await click(page.locator('[data-testid="share-go"]'), 1500);
  await page.waitForSelector(".shs-tiles", { timeout: 30000 });
  await paint();
  // only this platform on
  for (const p of ["youtube", "tiktok", "reels"]) {
    const tile = page.locator(".shs-tile").filter({ has: page.locator(".shs-tile-name", { hasText: new RegExp(`^${NAME[p]}$`) }) });
    if (!(await tile.count())) continue;
    const on = (await tile.getAttribute("aria-pressed")) === "true";
    if (on !== (p === platform)) {
      await click(tile, 500);
    }
  }
  await sleep(800);
}

async function shareAndWait(platform, text, step) {
  const consent = page.locator(".shs-consent input");
  if (await consent.count()) await click(consent, 600);
  await cap(text, step);
  await click(page.locator('[data-testid="shs-go"]'), 2500);
  const now = page.locator(".shs-count-btns button").last();
  if (await now.count()) await click(now, 800);
  await page.waitForSelector(".shs-result", { timeout: 60000 });
  await paint();
  await sleep(2500);
  // the post goes out on the app's next publish-loop round (up to a few minutes): that wait is cut out
  const done = () => {
    const t = [...document.querySelectorAll(".shs-st-text")].map((e) => e.textContent.trim());
    return t.length > 0 && t.every((x) => x === "Shared" || x.startsWith("Didn't work"));
  };
  const quick = await page.waitForFunction(done, null, { timeout: 8000, polling: 300 }).then(() => true, () => false);
  if (!quick) {
    await cap(text + " (The waiting time is shortened in this video.)", step, 3500);
    const from = at();
    await page.waitForFunction(done, null, { timeout: 330000, polling: 500 });
    const to = at() - 2.0;
    if (to - from > 4) cuts.push([from, to]);
  }
  const st = await page.locator(".shs-st-text").allTextContents();
  if (st.some((x) => x.startsWith("Didn't work"))) throw new Error("the post failed: " + st.join(" | "));
  await sleep(2500);
  await shot(`${platform}-result`);
}

async function disconnect(p, text, step) {
  await openAccounts(text, step);
  if (cfg.keepConnected) { // the owner's everyday account: show the button, don't press it
    await moveTo(row(p).locator("button", { hasText: "Disconnect" }));
    await sleep(4000);
    await shot(`${p}-disconnect-button`);
    return;
  }
  page.once("dialog", (d) => d.accept());
  await click(row(p).locator("button", { hasText: "Disconnect" }), 1800);
  await cap(text, step, 2500);
  await shot(`${p}-disconnected`);
}

async function numbers(text, step) {
  // the app restarts and its first publish-loop round reads the numbers: that wait (on an empty page, so the
  // app shows no "can't reach the server" note meanwhile) is cut out of the video
  await cap(text + " (Later: the time until the numbers come in is cut out.)", step, 3000);
  const from = at();
  await page.goto(DARK);
  console.log("NEED numbers");
  const ok = await lines.next();
  if (ok.value !== "OK") throw new Error("no numbers from record_demos.py");
  await page.goto(`${app}/#/library`, { waitUntil: "load" });
  await page.waitForSelector(".ez-lib-grid, h1", { timeout: 60000 });
  await paint();
  await sleep(1500); // the screen recording runs a little behind the page: cut past the white page too
  cuts.push([from, at() - 0.2]);
  await sleep(600);
  await cap(text, step, 600);
  const live = page.locator("button, [role=tab]").filter({ hasText: /^Live/ }).first();
  if (await live.count()) await click(live, 1500);
  const meta = page.locator(".ez-lib-meta").first();
  if (await meta.count()) {
    await scrollTo(".ez-lib-grid", 120);
    await moveTo(meta);
  }
  await shot("numbers");
}

// ------------------------------------------------------------------ TikTok

async function tiktok() {
  await intro("tiktok", "SharkyClips is a free desktop app for streamers. Privacy policy and terms: the \"TikTok data\" section.");
  await openAccounts("Settings > Accounts: TikTok is not connected. The user connects TikTok once.", "2");
  const c = await connect("tiktok", "#authorize");
  await click(row("tiktok").locator("button.btn-primary"), 200);
  if (await c.open()) {
    await cap("TikTok's consent screen: user.info.basic, video.upload, video.publish.", "3", 3000);
    await moveTo(page.locator("li").nth(1));
    await sleep(1500);
    await click(page.locator("#authorize"), 400);
    await page.waitForLoadState("load");
    await settled();
    await cap("Connected. The token is stored encrypted on this computer.", "4", 2600);
  }
  await openAccounts("user.info.basic: the app shows which TikTok account is connected. The token is stored encrypted on this computer.", "4");
  await shot("tiktok-connected");

  await boardAndShare(0, "tiktok", "The user picks a clip and presses Share.", "5");
  await cap("The user picks a clip and presses Share. TikTok stays on.", "5", 2500);
  await page.waitForSelector(".mp-tt", { timeout: 30000 });
  await scrollTo(".mp-tt", 70);
  await cap("TikTok's posting rules, on the share screen: the account it posts to (picture, username, nickname)...", "6", 2800);
  const sel = page.locator(".mp-tt select");
  await moveTo(sel);
  await cap("...\"Who can see this video\" is empty until the user picks it...", "6", 2600);
  // before the audit TikTok only takes "Only me"
  await sel.selectOption(cfg.real ? "SELF_ONLY" : "PUBLIC_TO_EVERYONE");
  await sleep(1200);
  await cap("...comments / duet / stitch: all off until the user ticks them, greyed out if turned off in TikTok...", "6", 600);
  const boxes = page.locator(".mp-tt-allow input[type=checkbox]");
  if (await boxes.count()) await moveTo(boxes.first());
  await sleep(2200);
  await cap("...the commercial content disclosure: switched on, the labels show; switched off again...", "6", 400);
  const disclose = page.locator(".mp-tt-disclose [role=switch], .mp-tt-disclose input[type=checkbox]").first();
  await click(disclose, 1000);
  const yourBrand = page.locator(".mp-tt-brand input[type=checkbox]").first();
  if (await yourBrand.count()) await click(yourBrand, 1800);
  await shot("tiktok-disclosure");
  if (await yourBrand.count()) await click(yourBrand, 600);
  await click(disclose, 1200);
  await scrollTo(".shs-consent", 260);
  await moveTo(page.locator(".shs-consent"));
  await cap("...and TikTok's Music Usage Confirmation, with the preview of the clip on the left.", "6", 3500);
  await shot("tiktok-panel");
  await shareAndWait("tiktok", "The user agrees and presses Share. video.publish: Direct Post (FILE_UPLOAD). video.upload / video.publish: the app checks the status until the post is live.", "7");
  await cap("Shared. The app shows the link to the post on the user's TikTok.", "8", 3500);
  await disconnect("tiktok", "Settings > Accounts > TikTok > Disconnect revokes the token and deletes the data on this computer.", "9");
}

// ------------------------------------------------------------------ Instagram

async function instagram() {
  await intro("instagram", "SharkyClips is a free desktop app for streamers. Privacy policy (\"Instagram data\") and data deletion instructions.");
  await openAccounts("Settings > Accounts: Instagram is not connected. The user connects Instagram once.", "2");
  const c = await connect("reels", "#allow");
  await click(row("reels").locator("button.btn-primary"), 200);
  if (await c.open()) {
    await cap("Meta's consent screen (log in with Instagram or Facebook): instagram_basic, instagram_content_publish, instagram_manage_insights.", "3", 3200);
    await moveTo(page.locator("li").nth(1));
    await sleep(1500);
    await click(page.locator("#allow"), 100);
    await page.waitForLoadState("load").catch(() => {});
    await settled().catch(() => {});
    await cap("Meta hands a one-time code back to the app on this computer, and the sign-in is finished.", "4", 2600);
  }
  await openAccounts("instagram_basic: the app shows the connected account (username and picture). The token is stored encrypted on this computer.", "4");
  await shot("instagram-connected");

  await boardAndShare(0, "reels", "The user picks a clip and presses Share with Instagram on.", "5");
  const who = page.locator('[data-testid="shs-who-reels"]');
  if (await who.count()) await moveTo(who);
  await cap("instagram_basic: the share screen shows the account the clip goes to.", "5", 3500);
  await shot("instagram-account");
  await click(page.locator(".shs-more-btn"), 900);
  const capField = page.locator('[data-testid="share-text-input"]').first();
  if (await capField.count()) {
    await scrollTo('[data-testid="share-text-input"]', 160);
    await moveTo(capField);
  }
  await cap("The caption is shown first, and the user can edit it.", "5", 3500);
  await shot("instagram-caption");
  await shareAndWait("reels", "instagram_content_publish: container, upload, publish. Uploading -> Processing -> Shared.", "6");
  await cap("Shared. The app shows the link to the Reel on the user's professional account.", "7", 3500);
  await numbers("instagram_manage_insights: views of Reels posted with SharkyClips.", "8");
  await sleep(3000);
  await disconnect("reels", "Settings > Accounts > Instagram > Disconnect deletes the token and the numbers from this computer.", "9");
}

// ------------------------------------------------------------------ Google (YouTube)

async function google() {
  await intro("youtube", "SharkyClips is a free desktop app for streamers. Privacy policy: \"YouTube data\" (YouTube API Services).");
  await openAccounts("Settings > Accounts: YouTube is not connected. Connecting is optional; the user presses Connect.", "2");
  const c = await connect("youtube", "#account");
  await click(row("youtube").locator("button.btn-primary"), 1200);
  // the app first explains Google's screens (the app is still in Google's review)
  const tipGo = page.locator(".modal button.btn-primary, [role=dialog] button.btn-primary").last();
  if (await tipGo.count()) {
    await cap("Before Google's page opens, the app says what the user will see there.", "2", 3200);
    await shot("google-tip");
    await click(tipGo, 300);
  }
  if (await c.open()) {
  await cap("Google's sign-in: the user picks the Google account of their YouTube channel.", "3", 2800);
  await click(page.locator("#account"), 300);
  await page.waitForSelector("#allow", { timeout: 30000 });
  await settled();
  await cap("Google's consent screen: one scope, youtube (\"Manage your YouTube account\").", "3", 3000);
  await moveTo(page.locator("li").first());
  await cap("Used to upload and schedule the user's clips, change or cancel those uploads, and show their results.", "3", 4200);
  await click(page.locator("#allow"), 300);
  await page.waitForLoadState("load").catch(() => {});
  await settled().catch(() => {});
  await cap("Back in SharkyClips: the sign-in is finished on this computer.", "4", 2500);
  }
  await openAccounts("YouTube is connected: the app shows the channel (channels.list). The token is stored encrypted on this computer only.", "4");
  await shot("google-connected");

  await boardAndShare(0, "youtube", "The user picks one of their own clips and presses Share with YouTube on.", "5");
  await cap("The user checks the title, the text and the channel it goes to.", "5", 3500);
  await shot("google-share");
  // a later time: the clip is uploaded as private with that release time, and nothing is public in this recording
  await click(page.locator(".shs-more-btn"), 900);
  await scrollTo("#shs-more", 120);
  await click(page.locator("#shs-more [role=radio]").nth(1), 900);
  const day = new Date(Date.now() + 20 * 3600 * 1000);
  day.setHours(18, 0, 0, 0);
  if (day.getTime() < Date.now() + 2 * 3600 * 1000) day.setDate(day.getDate() + 1);
  const pad = (n) => String(n).padStart(2, "0");
  await page.locator("#shs-more input[type=datetime-local]").fill(
    `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}T${pad(day.getHours())}:00`);
  await cap("The user can pick a later time: the clip is uploaded as private with that release time.", "5", 3500);
  await shot("google-when");
  await scrollTo('[data-testid="shs-go"]', 300);
  await click(page.locator('[data-testid="shs-go"]'), 2500);
  const now = page.locator(".shs-count-btns button").last();
  if (await now.count()) await click(now, 800);
  await page.waitForSelector(".shs-result", { timeout: 60000 });
  await cap("Nothing was sent before the user pressed the button. Now the clip is uploaded (videos.insert).", "6", 3000);
  const from = at();
  console.log("NEED uploaded");
  const up = await lines.next();
  if (up.value !== "OK") throw new Error("the clip was not uploaded: " + up.value);
  if (at() - from > 4) cuts.push([from + 1, at() - 1]);
  await shot("youtube-result");
  await cap("Uploaded as private. YouTube makes it public at the time the user picked.", "6", 3500);

  await click(page.locator(".modal button", { hasText: /^Done$/ }).last(), 1200);
  await cap("The user can change or cancel a planned clip: the app then changes or deletes that one video (videos.update, videos.delete).", "7", 3500);
  const off = page.locator(".sh-card button", { hasText: "Unschedule" }).first();
  await click(off, 800);
  await cap("Cancelled by the user: the private video is deleted from the channel. The app never touches videos it didn't upload.", "7", 4500);
  console.log("NEED cancelled");
  const gone = await lines.next();
  if (gone.value !== "OK") throw new Error("the planned clip was not cancelled: " + gone.value);
  await shot("google-cancelled");

  await go(`${app}/#/studio/brand`, "#channel-style", 900);
  await scrollTo("#channel-style", 80);
  await cap("Channel style (optional): only after the user starts it, the app reads the titles, descriptions, tags and views of the user's own videos, read-only.", "8", 5000);
  await click(page.locator("#channel-style button.btn-primary").first(), 800);
  const reading = at();
  await page.waitForSelector("#channel-style .cstyle-grid, #channel-style .notice-error", { timeout: 120000 }).catch(() => {});
  if (at() - reading > 6) cuts.push([reading + 2, at() - 1]); // a channel with many videos takes a while
  if (await page.locator("#channel-style .cstyle-grid").count()) await scrollTo("#channel-style .cstyle-grid", 130);
  await cap("The analysis stays on this computer, is refreshed weekly, and is used to suggest titles in the user's own style.", "8", 5000);
  await shot("google-style");
  await disconnect("youtube", "Settings > Accounts > YouTube > Disconnect revokes the token at Google and deletes the YouTube numbers and the Channel style data from this computer.", "9");
}

const t0 = Date.now();
let failed = null;
try {
  if (scenario === "tiktok") await tiktok();
  else if (scenario === "instagram") await instagram();
  else if (scenario === "google") await google();
  else throw new Error("unknown scenario " + scenario);
  await cap("", "", 800);
} catch (e) {
  failed = e;
  await shot("error");
  console.log("ERROR " + (e?.stack || e));
}
const film = page.video();
await ctx.close();
console.log("VIDEO " + (await film.path()));
await browser.close();
console.log("CUTS " + JSON.stringify(cuts));
console.log(JSON.stringify({ scenario, seconds: Math.round((Date.now() - t0) / 1000), ok: !failed }));
process.exit(failed ? 1 : 0);
