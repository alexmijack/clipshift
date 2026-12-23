// Golden path, browser part (1.2.80, docs/core-flow-fix.md). Run by backend/tests/e2e/golden_path.py.
//   node frontend/scripts/golden-path.mjs <app-url> <video-file> <screenshot-dir> [budget-seconds]
// Easy mode: drop the video on the drop zone -> the project page opens at once with progress ->
// the steps move on -> clip cards with titles are on the page -> one clip is lengthened on its
// timeline and made again (1.2.82) -> a manual clip is cut with the keys, its texts typed and opened
// in the share sheet (1.2.85). 1.2.102 the simple flow: the best clips come ticked -> one is unticked
// (nothing ticked = Share is off) -> Share -> the sheet's one confirm line ("2 clips go to YouTube") ->
// the button -> the ticked clips go to (fake) YouTube in one go. Fails on any page error, on a
// drop that "disappears", or on a failed step. Last stdout line: {"project_id": ..., "clips": n}.
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";

const req = createRequire(import.meta.url);
const { chromium } = req("playwright");
const [app, video, shots, budgetArg] = process.argv.slice(2);
const budget = Number(budgetArg || 1200) * 1000;
mkdirSync(shots, { recursive: true });
const t0 = Date.now();
const say = (m) => console.log(`[page ${((Date.now() - t0) / 1000).toFixed(1)}s] ${m}`);
const fail = (m) => {
  throw new Error(m);
};

const browser = await chromium.launch({ channel: process.env.LAYOUT_CHANNEL || "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1366, height: 820 } });
const pageErrors = [];
page.on("pageerror", (e) => pageErrors.push(e.message));
page.on("console", (m) => m.type() === "error" && !/favicon|ERR_ABORTED|net::/.test(m.text()) && pageErrors.push(m.text()));
let n = 0;
const shot = (name) => page.screenshot({ path: `${shots}/${String(++n).padStart(2, "0")}-${name}.png` });

try {
  await page.goto(app + "/", { waitUntil: "networkidle" });
  await page.waitForSelector(".ez-drop", { timeout: 30000 });
  await shot("easy-home");

  // 1. drop the video (a real File, dropped on the zone like a user does), or GOLDEN_HOW=picker: the file picker
  if (process.env.GOLDEN_HOW === "picker") {
    await page.locator(".ez-create input[type=file]").setInputFiles(video);
  } else {
  await page.evaluate(() => {
    const i = document.createElement("input");
    i.type = "file";
    i.id = "__golden";
    i.hidden = true;
    document.body.append(i);
  });
  await page.locator("#__golden").setInputFiles(video);
  await page.evaluate(() => {
    const f = document.getElementById("__golden").files[0];
    const dt = new DataTransfer();
    dt.items.add(f);
    const zone = document.querySelector(".ez-drop");
    for (const type of ["dragenter", "dragover", "drop"]) zone.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
  });
  }
  say((process.env.GOLDEN_HOW === "picker" ? "picked " : "dropped ") + video.split(/[\\/]/).pop());
  // a developer's "update in progress" flag asks before heavy jobs (CLAUDE.md rule 2): say yes
  const ask = page.getByRole("dialog");
  if (await ask.waitFor({ timeout: 1500 }).then(() => true, () => false)) {
    say("confirmed: " + ((await ask.textContent()) || "").slice(0, 60));
    await ask.getByRole("button").last().click();
  }

  // 2. the project page opens at once and shows progress (the 1.2.16-1.2.79 bug: nothing did)
  await page.waitForURL(/#\/p\/[^/]+$/, { timeout: 60000 }).catch(() => fail("the drop did not open a project (the video 'disappeared')"));
  const pid = decodeURIComponent(page.url().split("#/p/")[1]);
  say("project opened: " + pid);
  await page.waitForSelector(".ez-progress, .sh-card, .ez-error", { timeout: 20000 }).catch(() => fail("the project page shows neither progress nor an error"));
  await shot("project-progress");
  if (process.env.GOLDEN_OPEN_ONLY === "1") { // the rest is followed through the API by the caller
    console.log(JSON.stringify({ project_id: pid, clips: null }));
    await browser.close();
    process.exit(0);
  }

  // 3. follow the steps until the clips are there (or a step fails, shown on the page)
  const view = () => page.evaluate(async (id) => (await fetch(`/api/easy/projects/${encodeURIComponent(id)}`)).json(), pid);
  let last = "";
  let v;
  for (;;) {
    if (Date.now() - t0 > budget) fail(`clips not ready in ${budget / 1000} s (last steps: ${last})`);
    v = await view();
    const steps = (v.steps || []).map((s) => `${s.key}:${s.status}`).join(" ");
    const ready = (v.clips || []).filter((c) => c.render?.has_video).length;
    const now = `${v.state} | ${steps} | rendered ${ready}/${(v.clips || []).length}`;
    if (now !== last) {
      say(now);
      last = now;
    }
    if (v.state === "error") {
      await shot("error");
      const shown = await page.locator(".ez-error").count();
      fail(`a step failed: ${JSON.stringify(v.error)} (shown on the page: ${shown ? "yes" : "NO"})`);
    }
    if (v.state === "empty" && !(v.steps || []).some((s) => s.status === "active")) fail("no clips were found in the sample");
    if (v.state === "ready" && ready > 0 && !(v.steps || []).some((s) => s.status === "active")) break;
    await page.waitForTimeout(3000);
  }

  // 4. the clips are on the page, with titles
  await page.waitForSelector(".sh-card", { timeout: 30000 }).catch(() => fail("clips are ready but the page shows none"));
  const cards = await page.locator(".sh-card").count();
  const titles = await page.locator(".sh-card").evaluateAll((els) => els.map((e) => (e.getAttribute("aria-labelledby") && document.getElementById(e.getAttribute("aria-labelledby"))?.textContent?.trim()) || ""));
  if (!titles.some((x) => x.length > 3)) fail("clip cards have no titles");
  say(`${cards} clip cards on the page, e.g. "${titles[0]}"`);
  await shot("clips");

  // 4b. (1.2.102) the simple flow: best clips ticked -> untick one -> Share -> confirm line -> one upload
  const ticks = () => page.locator('.sh-card [data-testid="sh-tick"]').evaluateAll((els) => els.map((e) => ({ id: e.closest(".sh-card").getAttribute("data-clip"), on: e.checked })));
  let tk = await ticks();
  if (!tk.some((x) => x.on)) fail("no clip came ticked (the best clips should)");
  say(`ticked by default: ${tk.filter((x) => x.on).map((x) => x.id).join(", ")} of ${tk.length}`);
  const unticked = tk[0].id; // the first card: it is lengthened below and shared through the API afterwards
  if (!tk[0].on) await page.locator(`.sh-card[data-clip="${unticked}"] [data-testid="sh-tick"]`).check();
  await page.locator(`.sh-card[data-clip="${unticked}"] [data-testid="sh-tick"]`).uncheck();
  await page.waitForTimeout(400);
  tk = await ticks();
  if (!tk.some((x) => x.on)) {
    // nothing ticked: Share is off (the old "nothing picked = every new clip" is gone)
    if (!(await page.locator('[data-testid="share-go"]').isDisabled())) fail("Share is not off with nothing ticked");
    say("nothing ticked: Share is off");
    const other = tk.find((x) => x.id !== unticked);
    if (!other) fail("only one clip: can't share another one");
    await page.locator(`.sh-card[data-clip="${other.id}"] [data-testid="sh-tick"]`).check();
    await page.waitForTimeout(400);
    tk = await ticks();
  }
  const going = tk.filter((x) => x.on).map((x) => x.id);
  // the ticks are kept on the server: a reload shows the same
  await page.reload({ waitUntil: "networkidle" });
  await page.waitForSelector(".sh-card");
  await page.waitForFunction((want) => {
    const on = [...document.querySelectorAll('.sh-card [data-testid="sh-tick"]')].filter((e) => e.checked).map((e) => e.closest(".sh-card").getAttribute("data-clip"));
    return on.length === want.length && want.every((w) => on.includes(w));
  }, going, { timeout: 15000 }).catch(() => fail("the ticks did not survive a reload"));
  await page.locator('[data-testid="share-go"]').click();
  await page.locator('[data-testid="shs-go"]').waitFor({ timeout: 20000 }).catch(() => fail("Share did not open the share sheet"));
  for (const tile of await page.locator(".shs-tile").all()) {
    const name = (await tile.textContent()) || "";
    const on = (await tile.getAttribute("aria-pressed")) === "true";
    if (name.includes("YouTube") !== on) await tile.click();
  }
  const line = page.locator('[data-testid="shs-confirm"]');
  await line.waitFor({ timeout: 20000 }).catch(() => fail("the share sheet shows no confirm line"));
  const lineText = (await line.textContent()) || "";
  if (!lineText.includes(String(going.length)) || !lineText.includes("YouTube")) fail(`the confirm line says "${lineText}" (want ${going.length} clips to YouTube)`);
  say(`confirm line: "${lineText.trim()}"`);
  await shot("share-confirm");
  await page.locator('[data-testid="shs-go"]').click();
  for (;;) {
    if (Date.now() - t0 > budget) fail("the ticked clips did not go up in time");
    const b = await page.evaluate(async (id) => (await fetch(`/api/share/${encodeURIComponent(id)}`)).json(), pid);
    const st = Object.fromEntries(b.clips.map((c) => [c.id, c.status.kind]));
    if (going.some((g) => st[g] === "failed")) fail("an upload failed: " + JSON.stringify(st));
    if (st[unticked] !== "not_shared") fail(`the unticked clip ${unticked} was sent too (${st[unticked]})`);
    if (going.every((g) => st[g] === "shared")) break;
    await page.waitForTimeout(2000);
  }
  await page.keyboard.press("Escape");
  say(`shared from the page: ${going.join(", ")}; ${unticked} stayed back`);

  // 5. (1.2.82) edit: the first card's "Edit" -> Lengthen / shorten -> the end handle 5 s later on the
  // timeline (past the found cut) -> Save -> the clip is made again with the new end
  const card = page.locator(`.sh-card[data-clip="${unticked}"]`);
  const cid = unticked;
  const before = (await view()).clips.find((c) => c.id === cid);
  await card.locator('[data-testid="sh-edit-open"]').click();
  await page.locator('[data-testid="clip-edit"]').waitFor({ timeout: 10000 }).catch(() => fail("Edit did not open the clip's sheet"));
  await page.locator('[data-testid="sh-edit"]').click();
  const handle = page.locator('[data-testid="ce-handle-end"]');
  await handle.waitFor({ timeout: 20000 }).catch(() => fail("the clip timeline did not open"));
  await shot("timeline");
  await handle.focus();
  await page.keyboard.press("Shift+ArrowRight");
  const save = page.locator('[data-testid="ce-save"]');
  await page.waitForFunction(() => !document.querySelector('[data-testid="ce-save"]')?.disabled, null, { timeout: 30000 })
    .catch(() => fail("Save stays disabled after moving the end handle (no source video?)"));
  await save.click();
  await handle.waitFor({ state: "detached", timeout: 20000 }).catch(() => fail("the timeline did not close after Save"));
  let edited;
  for (;;) {
    if (Date.now() - t0 > budget) fail("the edited clip was not made again in time");
    edited = (await view()).clips.find((c) => c.id === cid);
    if (edited && edited.end > before.end + 1 && edited.render?.has_video && edited.render?.status === "ready") break;
    if (edited?.render?.status === "error") fail("the edited clip failed to render: " + JSON.stringify(edited.render));
    await page.waitForTimeout(2000);
  }
  say(`edited ${cid}: end ${before.end.toFixed(2)} -> ${edited.end.toFixed(2)} s, made again`);
  await shot("edited");

  // 6. (1.2.85) the manual golden path: "Manual clip" above the cards -> the full video plays ->
  // keys pick the range (Space, I, arrows, O) -> Preview -> "Let the AI write" (no AI here: the fields
  // stay empty and say why) -> type the texts (Turkish letters) -> Share opens the share sheet
  const manual = await (async () => {
    const ids0 = new Set((await view()).clips.map((c) => c.id));
    await page.locator('[data-testid="share-more"]').click(); // 1.2.102: in the board's "More" menu
    await page.locator('[data-testid="ce-new"]').first().click();
    await page.locator('[data-testid="ce-handle-end"]').waitFor({ timeout: 20000 }).catch(() => fail("the manual clip editor did not open"));
    await page.waitForFunction(() => {
      const v = document.querySelector(".ce-src");
      return v && v.readyState >= 2;
    }, null, { timeout: 30000 }).catch(() => fail("the full video does not load in the manual clip editor"));
    await shot("manual-open");
    // nothing typed yet, nothing focused that takes keys
    await page.locator(".ce-lede").click();
    await page.keyboard.press("ArrowRight"); // 1 s on
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("i"); // start = 2 s
    for (let i = 0; i < 9; i++) await page.keyboard.press("ArrowRight");
    await page.keyboard.press("o"); // end = 11 s
    const start = await page.locator('[data-testid="ce-start"]').inputValue();
    const end = await page.locator('[data-testid="ce-end"]').inputValue();
    if (start !== "0:02.0" || end !== "0:11.0") fail(`keys did not set the range (start ${start}, end ${end})`);
    const len = (await page.locator('[data-testid="ce-length"]').textContent())?.trim();
    if (len !== "0:09") fail(`the length shows ${len}, not 0:09`);
    await page.keyboard.press(" "); // play
    await page.waitForTimeout(800);
    await page.keyboard.press(" "); // pause
    await page.locator('[data-testid="ce-preview"]').click();
    await page.waitForTimeout(1200);
    await page.locator('[data-testid="ce-preview"]').focus();
    await page.keyboard.press(" ");
    await shot("manual-preview");
    if (!(await page.locator('[data-testid="ce-texts-ai"]').isChecked())) fail('"Let the AI write" is not the default');
    const saveBtn = page.locator('[data-testid="ce-save"]');
    await saveBtn.dblclick(); // a double click makes ONE clip
    await page.locator('[data-testid="mc-ai"]').waitFor({ timeout: 30000 }).catch(() => fail("the texts step did not open after Save"));
    const state = await page.locator('[data-testid="mc-ai"]').getAttribute("data-state");
    say("manual clip saved; AI state: " + state);
    await page.locator('[data-testid="mc-title"]').waitFor({ timeout: 20000 });
    if (state !== "writing" && (await page.locator('[data-testid="mc-title"]').inputValue()) !== "") fail("without the AI the title should start empty");
    const title = "Kaçan an: ĞÜŞİÖÇ çok iyi";
    await page.locator('[data-testid="mc-title"]').fill(title);
    await page.locator('[data-testid="mc-desc"]').fill("Bunu ben seçtim.");
    await page.locator('[data-testid="mc-tags"]').fill("kaçan an, delta force");
    await shot("manual-texts");
    await page.locator('[data-testid="mc-share"]').click();
    await page.locator('[data-testid="shs-go"]').waitFor({ timeout: 20000 }).catch(() => fail("Share did not open the share sheet"));
    // the title box stays empty + disabled until the sheet's texts load (then it re-mounts with them)
    await page.locator('[data-testid="share-title-input"]:not([disabled])').waitFor({ timeout: 20000 }).catch(() => fail("the share sheet's title never loaded"));
    await shot("manual-sheet");
    const shown = await page.locator('[data-testid="share-title-input"]').inputValue();
    if (shown !== title) fail(`the share sheet shows "${shown}", not the typed title`);
    await page.keyboard.press("Escape");
    const after = (await view()).clips.filter((c) => !ids0.has(c.id));
    if (after.length !== 1) fail(`a double click made ${after.length} clips`);
    const m = after[0];
    if (Math.abs(m.start - 2) > 0.05 || Math.abs(m.end - 11) > 0.05) fail(`the manual clip is ${m.start}-${m.end}, not 2-11`);
    for (;;) {
      if (Date.now() - t0 > budget) fail("the manual clip was not made in time");
      const c = (await view()).clips.find((x) => x.id === m.id);
      if (c?.render?.has_video && c.render.status === "ready") break;
      if (c?.render?.status === "error") fail("the manual clip failed to render: " + JSON.stringify(c.render));
      await page.waitForTimeout(2000);
    }
    await page.waitForSelector(`.sh-card[data-clip="${m.id}"] [data-testid="sh-manual-badge"]`, { timeout: 20000 }).catch(() => fail("the manual clip card has no Manual badge"));
    await shot("manual-card");
    say(`manual clip ${m.id} ${m.start}-${m.end} s made, titled "${title}"`);
    return { id: m.id, start: m.start, end: m.end, title };
  })();

  if (pageErrors.length) fail("page errors: " + pageErrors.slice(0, 5).join(" | "));
  console.log(JSON.stringify({ project_id: pid, clips: cards, page_shared: going, unticked, edited: { id: cid, start: edited.start, end: edited.end, before: before.end }, manual }));
  await browser.close();
} catch (e) {
  say("FAIL " + e.message);
  await shot("failure").catch(() => {});
  await browser.close();
  process.exit(1);
}
