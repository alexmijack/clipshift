// 1.2.93 Live preview = what is shared (backend/tests/e2e/timeline_check.py runs it on a fixture server, Edge).
//
//   node frontend/scripts/live-preview-check.mjs <base-url> <project-id> <clip-id> [shots]
//
// 1. The clip has no video yet: the Share board card plays the live preview (LiveClip, no render). Its canvas
//    is grabbed at fixed moments, and its sound is followed through the clip's bleep: the voice is ducked and
//    the tone raised exactly there (the live gains of the Web Audio graph), untouched outside it.
// 2. Then the clip is rendered with the very options the live preview used (GET .../live: the share render's
//    options) and the rendered video's frames at the same moments are compared with the live frames:
//    picture (layout + crop) nearly identical outside the text, caption block at about the same place.
//    A shifted copy of the render must differ clearly (the check can see a wrong crop).
// Prints LIVE_RESULT={...}; exit code 1 on any problem.
import { apiHeaders } from "./api-token.mjs";
import { mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";

const req = createRequire(join(process.cwd(), "index.js"));
const { chromium } = req("playwright");
const [base, pid, cid, shotDir] = process.argv.slice(2);
if (!base || !pid || !cid) throw new Error("usage: live-preview-check.mjs <base> <project> <clip> [shots]");
if (shotDir) mkdirSync(shotDir, { recursive: true });
const H = await apiHeaders(base);
const P = encodeURIComponent(pid);
const problems = [];
const bad = (m) => {
  problems.push(m);
  console.log(`  PROBLEM: ${m}`);
};
const MAX_PICTURE_DIFF = 14; // mean |difference| per channel (0-255) on a 90x160 copy, text bands left out
const MAX_CAPTION_DY = 12; // px of the 640-high canvas (~36 px of the 1920-high video)

const browser = await chromium.launch({ channel: process.env.TL_CHANNEL || "msedge", headless: true, args: ["--autoplay-policy=no-user-gesture-required"] });
const api = (await browser.newContext()).request;
await api.put(`${base}/api/easy/settings`, { data: { mode: "easy" }, headers: H });
const live = await (await api.get(`${base}/api/projects/${P}/candidates/${encodeURIComponent(cid)}/live`)).json();
const FPS = live.fps || 30;
const S = 640 / 1920;
const capY = live.text.cap_y * S;
const capX = live.text.cap_x * S;
console.log(`clip ${cid}: ${live.start}-${live.end}, layout ${live.text.layout}, captions ${live.live.options.subtitles}, bleeps ${JSON.stringify(live.bleep_src)}, gaps ${live.live.gaps.join(",") || "-"}`);
if ((live.keep ?? []).length !== 1) bad(`the fixture clip has ${live.keep.length} kept parts (the check expects one)`);
// moments on source frames, away from the start (the hook) and the end
const frame = (t) => (Math.floor(t * FPS) + 0.5) / FPS;
const span = live.end - live.start;
const TIMES = [0.35, 0.55, 0.8].map((f) => frame(live.start + span * f));

const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });
await ctx.addInitScript(() => {
  localStorage.setItem("cf-lang", "en");
  localStorage.setItem("cf-lang-set", "1");
  localStorage.setItem("sc-motion", "off");
  sessionStorage.setItem("sc-splash-shown", "1");
});
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
await page.goto(`${base}/#/p/${P}`, { waitUntil: "load" });
const card = page.locator(`.sh-card[data-clip="${cid}"]`);
await card.waitFor({ timeout: 30000 });
await card.scrollIntoViewIfNeeded();
const jobsBefore = (await (await api.get(`${base}/api/jobs`)).json()).filter((j) => j.kind === "render").length;
await card.locator(".sh-play").click();
await page.waitForSelector(`.sh-card[data-clip="${cid}"] [data-testid="sh-live"][data-live="ready"]`, { timeout: 20000 });
await page.waitForTimeout(800);
if (await page.locator(`.sh-card[data-clip="${cid}"] video.sh-video`).count()) bad("the card plays a plain video, not the live preview");
if (await page.locator(".swp-note, .sh-note").filter({ hasText: /final look/i }).count()) bad('the old "Preview: the final look is made when you share" note is still there');

// ---- 1a. the live frames
const SEL = `.sh-card[data-clip="${cid}"] .lc`;
const grab = (t) =>
  page.evaluate(
    async ([sel, t]) => {
      const box = document.querySelector(sel);
      const v = box.querySelector("video");
      v.pause();
      await new Promise((ok) => {
        v.addEventListener("seeked", ok, { once: true });
        v.currentTime = t;
      });
      await new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
      const c = document.createElement("canvas");
      c.width = 360;
      c.height = 640;
      c.getContext("2d").drawImage(box.querySelector("canvas"), 0, 0, 360, 640);
      return { t: v.currentTime, png: c.toDataURL("image/png") };
    },
    [SEL, t],
  );
const liveFrames = [];
for (const t of TIMES) liveFrames.push(await grab(t));
console.log(`live frames at ${liveFrames.map((f) => f.t.toFixed(3)).join(", ")}`);

// ---- 1b. the live bleep: follow the gains while the clip plays through it
const bl = (live.bleep_src ?? [])[0];
let bleep = null;
if (!bl || live.bleep_mode === "off") bad("the fixture clip has no bleep to check");
else {
  bleep = await page.evaluate(
    async ([sel, a, b]) => {
      const v = document.querySelector(sel).querySelector("video");
      v.muted = false;
      v.pause();
      await new Promise((ok) => {
        v.addEventListener("seeked", ok, { once: true });
        v.currentTime = Math.max(0, a - 0.7);
      });
      await v.play();
      const out = [];
      const t0 = performance.now();
      while (performance.now() - t0 < (b - a + 1.4) * 1000 + 600) {
        const g = v.scGains ? v.scGains() : null;
        out.push({ t: v.currentTime, g });
        await new Promise((ok) => setTimeout(ok, 30));
        if (v.currentTime > b + 0.5) break;
      }
      v.pause();
      return out;
    },
    [SEL, bl[0], bl[1]],
  );
  const inside = bleep.filter((s) => s.g && s.t > bl[0] + 0.08 && s.t < bl[1] - 0.08);
  const outside = bleep.filter((s) => s.g && (s.t < bl[0] - 0.12 || s.t > bl[1] + 0.12));
  const ducked = inside.filter((s) => s.g[0] < 0.15 && s.g[1] > 0.05).length;
  const clean = outside.filter((s) => s.g[0] > 0.9 && s.g[1] < 0.02).length;
  console.log(`bleep ${bl[0]}-${bl[1]}: ${ducked}/${inside.length} samples ducked inside, ${clean}/${outside.length} clean outside`);
  if (!bleep.some((s) => s.g)) bad("the live preview built no bleep sound graph");
  if (inside.length < 3 || ducked < inside.length * 0.8) bad(`inside the bleep the voice was ducked in ${ducked}/${inside.length} samples`);
  if (outside.length < 3 || clean < outside.length * 0.8) bad(`outside the bleep the sound was clean in ${clean}/${outside.length} samples`);
  bleep = { inside: inside.length, ducked, outside: outside.length, clean };
}
const jobsAfter = (await (await api.get(`${base}/api/jobs`)).json()).filter((j) => j.kind === "render").length;
if (jobsAfter !== jobsBefore) bad(`playing the live preview started ${jobsAfter - jobsBefore} render job(s)`);
if (shotDir) await card.locator(".sh-media").screenshot({ path: join(shotDir, "live-card.png") });

// ---- 2. render with the same options, compare frames
const r = await api.post(`${base}/api/projects/${P}/render`, { data: { clip_ids: [cid], options: live.live.options, hooks: { [cid]: live.live.hook } }, headers: H });
const job = (await r.json()).jobs?.[0];
if (!job) throw new Error(`render refused: ${r.status()}`);
let done = null;
for (let i = 0; i < 240 && !done; i++) {
  const js = await (await api.get(`${base}/api/jobs`)).json();
  const j = js.find((x) => x.id === job.id);
  if (j && ["done", "error", "cancelled"].includes(j.status)) done = j;
  else await new Promise((ok) => setTimeout(ok, 1000));
}
if (!done || done.status !== "done") throw new Error(`render ${done?.status ?? "timeout"}: ${JSON.stringify(done?.error ?? {})}`);
const proj = await (await api.get(`${base}/api/projects/${P}`)).json();
const clip = proj.clips[cid];
const url = `${base}/api/projects/${P}/clips/${cid}/video?v=${encodeURIComponent(clip.rendered_at || clip.file)}`;
console.log(`rendered ${clip.file}`);

const startFrame = Math.round(live.start * FPS);
const cmp = await page.evaluate(
  async ([url, lf, startFrame, FPS, capY, capX, hookY, hook]) => {
    const v = document.createElement("video");
    v.muted = true;
    v.src = url;
    v.preload = "auto";
    document.body.appendChild(v);
    await new Promise((ok, no) => {
      v.addEventListener("loadeddata", ok, { once: true });
      v.addEventListener("error", () => no(new Error("the rendered clip doesn't play")), { once: true });
    });
    const img = (png) =>
      new Promise((ok) => {
        const i = new Image();
        i.onload = () => ok(i);
        i.src = png;
      });
    const canvasOf = (src, w, h, dx = 0) => {
      const c = document.createElement("canvas");
      c.width = w;
      c.height = h;
      const g = c.getContext("2d");
      g.imageSmoothingEnabled = true;
      g.imageSmoothingQuality = "high";
      g.drawImage(src, dx, 0, w, h);
      return c;
    };
    const masked = (y) => Math.abs(y - capY) < 48 || (hook && y >= hookY - 12 && y <= hookY + 90);
    const diff = (a, b) => {
      // 90x160 copies, text bands left out (in 640 px rows)
      const da = canvasOf(a, 90, 160).getContext("2d").getImageData(0, 0, 90, 160).data;
      const db = canvasOf(b, 90, 160).getContext("2d").getImageData(0, 0, 90, 160).data;
      let s = 0;
      let n = 0;
      for (let y = 0; y < 160; y++) {
        if (masked(y * 4)) continue;
        for (let x = 0; x < 90; x++) {
          const i = (y * 90 + x) * 4;
          s += Math.abs(da[i] - db[i]) + Math.abs(da[i + 1] - db[i + 1]) + Math.abs(da[i + 2] - db[i + 2]);
          n += 3;
        }
      }
      return s / n;
    };
    // the caption block: white / gold letters with a dark outline right next to them, near the caption line
    const caption = (c) => {
      const d = c.getContext("2d").getImageData(0, 0, 360, 640).data;
      const lum = (i) => 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
      let sy = 0;
      let sx = 0;
      let n = 0;
      for (let y = Math.max(0, Math.round(capY - 110)); y < Math.min(640, capY + 110); y++)
        for (let x = 4; x < 356; x++) {
          const i = (y * 360 + x) * 4;
          if (lum(i) < 200) continue;
          let dark = false;
          for (let k = 2; k <= 4 && !dark; k++) dark = lum(i - 4 * k) < 45 || lum(i + 4 * k) < 45;
          if (dark) {
            sy += y;
            sx += x;
            n++;
          }
        }
      return n > 40 ? { y: sy / n, x: sx / n, n } : null;
    };
    const out = [];
    for (const f of lf) {
      const liveC = canvasOf(await img(f.png), 360, 640);
      let best = null;
      for (const off of [0, -1, 1]) {
        const tOut = (Math.round(f.t * FPS) - startFrame + off + 0.5) / FPS;
        await new Promise((ok) => {
          v.addEventListener("seeked", ok, { once: true });
          v.currentTime = Math.max(0, tOut);
        });
        await new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
        const rc = canvasOf(v, 360, 640);
        const dd = diff(liveC, rc);
        if (!best || dd < best.diff) best = { off, diff: dd, rc, tOut };
      }
      const shifted = canvasOf(best.rc, 360, 640, 18); // a crop 5 % off: must look clearly different
      out.push({
        t: f.t, tOut: best.tOut, off: best.off, diff: best.diff, shifted: diff(liveC, shifted),
        capLive: caption(liveC), capRender: caption(best.rc), render: best.rc.toDataURL("image/png"),
      });
    }
    return out;
  },
  [url, liveFrames, startFrame, FPS, capY, capX, live.text.hook_y * S, !!(live.live.hook || live.live.banner)],
);
const rows = [];
for (const c of cmp) {
  const dy = c.capLive && c.capRender ? Math.abs(c.capLive.y - c.capRender.y) : null;
  const dx = c.capLive && c.capRender ? Math.abs(c.capLive.x - c.capRender.x) : null;
  console.log(`t=${c.t.toFixed(3)} (render ${c.tOut.toFixed(3)}, frame ${c.off >= 0 ? "+" : ""}${c.off}): picture diff ${c.diff.toFixed(2)} (shifted ${c.shifted.toFixed(2)}), caption live ${c.capLive ? c.capLive.y.toFixed(1) : "-"} / render ${c.capRender ? c.capRender.y.toFixed(1) : "-"}`);
  if (c.diff > MAX_PICTURE_DIFF) bad(`t=${c.t.toFixed(2)}: the live picture differs from the render (${c.diff.toFixed(2)})`);
  if (c.shifted < c.diff + 4) bad(`t=${c.t.toFixed(2)}: the check can't tell a 5 % shifted crop (${c.shifted.toFixed(2)} vs ${c.diff.toFixed(2)})`);
  if (live.live.options.subtitles !== "none") {
    if (!c.capLive || !c.capRender) bad(`t=${c.t.toFixed(2)}: no caption found (live ${!!c.capLive}, render ${!!c.capRender})`);
    else if (dy > MAX_CAPTION_DY || dx > 30) bad(`t=${c.t.toFixed(2)}: caption at ${c.capLive.x.toFixed(0)},${c.capLive.y.toFixed(0)} live vs ${c.capRender.x.toFixed(0)},${c.capRender.y.toFixed(0)} rendered`);
  }
  rows.push({ t: +c.t.toFixed(3), diff: +c.diff.toFixed(2), shifted: +c.shifted.toFixed(2), caption_dy: dy == null ? null : +dy.toFixed(1), caption_dx: dx == null ? null : +dx.toFixed(1) });
  if (shotDir) {
    writeFileSync(join(shotDir, `live-${c.t.toFixed(2)}-render.png`), Buffer.from(c.render.split(",")[1], "base64"));
    const lf = liveFrames.find((f) => f.t === c.t);
    writeFileSync(join(shotDir, `live-${c.t.toFixed(2)}-live.png`), Buffer.from(lf.png.split(",")[1], "base64"));
  }
}
if (errors.length) bad(`page errors: ${errors.slice(0, 3).join(" | ")}`);
await browser.close();
const out = { clip: cid, frames: rows, bleep, bleep_src: live.bleep_src, start: live.start, rendered: clip.file };
console.log(`LIVE_RESULT=${JSON.stringify(out)}`);
if (problems.length) {
  console.log(`\n${problems.length} problem(s):\n- ${problems.join("\n- ")}`);
  process.exit(1);
}
console.log("\nLive preview = render.");
