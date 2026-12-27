# ClipShift - notes for Claude Code

ClipShift (called ClipForge before 1.2.1) is a free, local stream-highlight clipper: Python backend
(`backend/`, package `sharkyclips`, CLI `backend/cli.py`), React/Vite UI (`frontend/`, the built
`frontend/dist` is committed), installers in `installer/`. GitHub: `alexmijack/clipshift`, site `https://clipshift.ru/`.

## Permanent rules

### 1. Versioning (every update / phase)

- Every update or phase bumps the **patch** version by 0.0.1 (1.2.0 -> 1.2.1 -> 1.2.2 ...), unless
  the user asks for a different bump.
- The version lives in **one place: `VERSION`** at the repo root. The backend (`sharkyclips.__version__`,
  the UI via `/api/meta` and `/api/app`), the CLI, the updater and both installers read it. Never
  write the version anywhere else by hand (the READMEs are the one exception: README.md and the 11
  README.<lang>.md carry the version badge and the installer download link; update all 12,
  `test_readme.py` checks it). README media: `python docs/demo/capture_readme.py --site` (real app,
  synthetic demo, fresh settings folder; social preview: `docs/demo/make_social_preview.py`).
- Every bump gets a **CHANGELOG.md** entry `## [x.y.z] - YYYY-MM-DD`, written in **simple English
  first** (max B2, no file names, no code, no developer jargon): a 1-2 line summary paragraph, then
  the details under `### New` / `### Improved` / `### Fixed`. Then Turkish after `<!-- lang:tr -->`
  (summary + `### Yeni` / `### İyileştirmeler` / `### Düzeltmeler`), then es / pt / de / fr / hu /
  ru / ar / zh / ja, each after `<!-- lang:xx -->` inside `<details><summary>Language</summary> ...
  </details>`, translated from the English (summary first; group headings in that language, see
  `welcome.GROUP_HEADINGS`). The app's "What's new in x.y.z" popup (once per version, config
  `seen_version`) and the **Updates** page (every version, `welcome.release_history`, "New" badge
  until opened, config `updates_seen`) show the block of the UI language, English fallback.
  `test_updates_page.py` checks the format, so write it for users, not developers.
- Build the UI (`npm run build`) AFTER the VERSION bump: the bundle carries the version it was
  built from (`test_committed_ui_build_matches_version` fails otherwise; a build made before the
  bump caused the 1.2.47 / 1.2.49 "updated to an older version" bar).
- Also rebuild the website after the bump (`python docs/sitegen/build.py`): the committed `docs/site` must
  offer VERSION (`test_website.py`). The live site updates itself (1.2.78): installer.yml's "Publish the
  website" job attaches `website-<v>.zip` (real sizes + SHA-256), the site repo's hourly workflow puts it live,
  `site-check.yml` goes red daily when the live site != the newest release. Check by hand:
  `python docs/sitegen/check_release.py --site https://clipshift.ru/`.
- Before tagging, run EVERY CI check locally (1.2.93 owner rule): axe, layout, preview, release-note
  length / language checks (`test_updates_page.py`, `test_welcome.py`), i18n, ruff, the golden paths
  (`golden_path.py`, `swipe_check.py`, `timeline_check.py`, `manual-clip-check.mjs`). A check that can't run
  locally: push to main first and tag only once CI is green. No half-fix releases for one feature.
- Then: commit, `git tag vX.Y.Z` on that release commit, `git push`, `git push origin vX.Y.Z`
  and `gh release create vX.Y.Z --verify-tag` (from the tag, notes = the CHANGELOG entry).
  The updater offers only a strictly higher VERSION (semver) and never goes back.

### 2. "Under construction" flag (every work session)

- At the **start** of every work session, create `~/.sharkyclips/dev_in_progress.json`:
  `{"started_at": "<UTC ISO time>", "task": "<short task description>"}`
  (on Windows: `%USERPROFILE%\.sharkyclips\dev_in_progress.json`; honour `SHARKYCLIPS_HOME`).
- While it exists, the running app shows a slim "Update in progress - under construction" banner on
  every screen (task + start time), and starting heavy jobs asks first.
- **Remove it** when the work is committed and pushed, **and also when the session fails or is
  abandoned**. A flag older than 12 hours counts as stale: the banner hides and Settings shows a
  small note with a Remove button (`welcome.py`, `STALE_HOURS`).

### 3. Restart the running app after a release

- After the push, the user's running ClipShift still runs the OLD Python code behind the new
  UI files (1.2.9 and 1.2.22 "bugs" were exactly that). So after every release: find the servers
  on ports 8000-8010 (`/api/app` shows `version`), and for each one still on the old version
  check `/api/jobs`: if nothing is queued / running, `POST /api/update/restart` (the supervisor
  restarts it on the new code) and wait until `/api/app` reports the new version. If jobs are
  running, don't interrupt them: tell the user (the UI shows a "restart to finish the update"
  bar). Only then test on the user's app or report the release as done.

### 4. Safe deletes (every command, every session)

- Destructive commands (delete, move, cleanup, `rm`, `rm -rf`, `Remove-Item`, `del`, `rmdir`,
  `shutil.rmtree`, `git clean`, overwriting moves) may ONLY target throwaway test / temp folders
  created in the SAME session (e.g. a `mkdtemp` folder, the scratchpad, a pytest `tmp_path`).
- NEVER run them on `~/.sharkyclips` (or `%USERPROFILE%\.sharkyclips`, `SHARKYCLIPS_HOME` when it
  points at a real folder), the user's projects / workspace folder, their videos, Downloads, or
  anything outside the repo and the temp folders. Inside the repo only files this session created.
  The app's own deletes go through `trash.py`; the user's data is never cleaned up by hand.
- Before ANY delete: print the resolved absolute path (symlinks / junctions / `..` followed), check
  it against this rule, and stop if it does not clearly pass. Never delete a path built from an
  empty or unset variable, a wildcard at a folder root, or the temp root itself.
- Tests clean up with `backend/tests/safe_delete.py` (`safe_rmtree`, `safe_unlink`,
  `check_target`): it prints the resolved path and raises `UnsafeDelete` for anything not strictly
  inside the system temp folder or inside a protected folder (`~/.sharkyclips`, Videos, Downloads,
  `~/ClipShift`, the repo). `conftest.py` also routes every `shutil.rmtree` during tests through
  the same check (`test_safe_delete.py`).

### 5. No long jobs on the owner's PC (every session)

- No benchmark, test run or other job may take more than **30 minutes** on the owner's PC. Checks that
  need longer run in CI, or the result is **estimated** from a shorter run (and marked "estimated"
  wherever it is shown).
- Never start a long job (anything that may take more than a few minutes, or keeps the GPU / CPU busy)
  without saying so in the plan first: what it is, how long it should take, and its hard time limit.
- Give every such job a hard stop (timeout) at 30 minutes, run it only while no game is running, and stop
  it (with any local AI server it started, e.g. Ollama's `llama-server`) as soon as a game starts. The owner
  plays on this PC: a leftover benchmark once made a game run at 1-2 fps (phase D7, 2026-11-28).
- Before ANY heavy step (test suite, render, model, golden path) run `.venv/Scripts/python scripts/game_guard.py`
  (1.2.90): it checks every game ClipShift knows (Delta Force, LoL, ... + the owner's own list), not lobbies,
  not a LoL end-of-game screen; exit 3 = a game runs: don't start (`--wait` waits). conftest (>=150 tests),
  quick-check --full/--layout, golden_path.py and swipe_check.py call it themselves.
- Option "run during the game": the default is OFF (stop when a game starts). Only when the owner says so
  in that session ("maç sırasında çalıştır") may jobs keep running while a game runs: then at below-normal
  priority, fewer test workers (`-n 4`), the 30-minute limit still holds, and it ends with that session.

### 6. Stop only your own processes, by PID (every command, every session)

- Never kill processes by name or image (`taskkill /IM`, `Stop-Process -Name`, `pkill`, `killall`,
  `Get-Process ollama | Stop-Process`, ...): not Ollama / `llama-server`, ffmpeg, python, node,
  browsers (Chrome, Edge, msedge), OBS, games or anything else. The owner's own copies may be running.
- Only stop a process this session started itself, by the PID it got when it started it (note the PID
  at start; `taskkill /PID <pid> /T`, `Stop-Process -Id <pid>`, `proc.kill()`). Before stopping it,
  check that the PID still belongs to that same command (name + command line), since Windows reuses PIDs.
- Never touch the owner's running ClipShift or its jobs: no killing its server, its ffmpeg / Whisper /
  LLM workers or its browsers, no cancelling its jobs. The only allowed action is rule 3's
  `POST /api/update/restart`, and only when `/api/jobs` shows nothing queued or running.

## Tools

Installed for the user (`--scope user`), not part of the repo. The permanent rules above always win over
what a skill or agent says (safe deletes, no long jobs, no commit / push / tag outside the release steps).

- **Context7** (MCP): look up the current docs before writing code against an outside API or library.
- **Playwright** (MCP; headless Edge, only `127.0.0.1` / `localhost`): proof of UI changes on a fixture
  server. It does not replace the layout / axe / golden path checks. `webapp-testing` (skill) = the same
  idea as a Python script.
- **superpowers** (plugin): multi-step phases: plan -> test first -> build -> review. Not for small fixes.
- **planning-with-files** (plugin): long tasks, the plan stays on disk across context resets.
- **code-reviewer** (agent): before every release, next to `product-supervisor` and `security-auditor`.
  `test-automator`: new or flaky tests. `accessibility-tester`: new screens and dialogs (after axe).
- Never commit their working files: `task_plan.md`, `findings.md`, `progress.md`, `.planning/`,
  `.playwright-mcp/`, `docs/superpowers/`.

## Working here

- Tests: `.venv/Scripts/python -m pytest -q` (from the repo root; tests use a throwaway
  `SHARKYCLIPS_HOME` and set `SHARKYCLIPS_NO_MIGRATE=1`). Lint: `.venv/Scripts/python -m ruff check backend`.
- Fast local loop (1.2.75, `docs/test-speed.md`): `.venv/Scripts/python scripts/quick-check.py`
  (lint + tests of the changed files, parallel), `--layout [--screens a,b]` adds a small layout
  smoke set, `--full` the whole suite (`-n 6 --dist loadfile`: more workers run the dev PC out of
  memory). The full layout matrix runs only in CI, in 4 shards (`LAYOUT_SHARD=i/n`).
- Frontend: `cd frontend && npm run build` (also typechecks), `node scripts/check-i18n.mjs` (every
  key in all 12 locales of `UI_LANGUAGES`: en, tr, es, pt, de, fr, hu, ru, ar, zh, ja, pl; 1.2.98: also flags a sentence left in English and `{placeholders}` English lacks). Commit the rebuilt `frontend/dist`.
- Layout check (CI job "Layout"): `python frontend/scripts/layout-fixture.py <dir>`, serve with
  `SHARKYCLIPS_HOME=<dir>/home ... --port 8799`, then `LAYOUT_CHANNEL=msedge node
  frontend/scripts/layout-check.mjs http://127.0.0.1:8799 <project-id> [shots]` (`LAYOUT_QUICK=1`
  for a fast pass). It fails on overlapping panels, squeezed lists, cut-off content and sideways
  page scroll on every screen at 1024-1920 px, 700-1080 px high and phone width.
- Preview check (same CI job, same server): `node frontend/scripts/preview-check.mjs
  http://127.0.0.1:8799 <project-id>` compares the 9:16 live preview's pixels with the server's
  render plan (crop rects + zoom / shake samples) for split / crop / fit. The preview's cut and
  zoom math lives in `frontend/src/previewMath.ts`, a copy of `clips.split_rects`,
  `zoom.factor_out` and `fx.shake_at`: change both sides together (`test_preview_math.py`).
- Accessibility check (same CI job, same server): `node frontend/scripts/axe-check.mjs
  http://127.0.0.1:8799 <project-id>` runs axe-core (WCAG 2.1 A/AA + best practices) on the main
  screens and dialogs in both themes and the delete -> undo flow. Re-run one layout case fast with
  `LAYOUT_SIZES=1024x700 LAYOUT_LANGS=tr`.
- Tests never write to real folders: `conftest.py` points `SHARKYCLIPS_DOWNLOADS` and
  `SHARKYCLIPS_QUEUE_HOME` into the throwaway home (`test_isolation.py`).
- Deleting goes through `trash.py` (30-day `<workspace>/_trash`, Restore, Empty): never remove
  project files or originals directly, and never delete posts on the platforms unless the user ticks it.
- Automatic TikTok (1.2.42) = `tiktok_browser.py` driving TikTok Studio in ClipShift' own
  Playwright profile (`<settings>/browser/tiktok-profile`, headed, off-screen, `--enable-automation`
  dropped). The LOGIN (1.2.43) is never automated: the installed chrome.exe started plain via
  `procs.launch_app` (visible, out of the server's job) on that profile; the automation only checks
  after every process on the profile is gone (TikTok answers an automated login window with
  "too many attempts"; navigator.webdriver stays true under Playwright's --remote-debugging-pipe even
  without --enable-automation). Fake browser for tests: `SHARKYCLIPS_TT_LOGIN_CMD`. Selectors are
  TikTok's `data-e2e` attributes, never texts. On a CAPTCHA / verification / login wall / unknown
  screen it stops and falls back to by hand: never add code that solves or bypasses those. Tests
  run against `backend/tests/fake_tiktok_studio.py` (keep it in step with real TikTok Studio
  changes); env `SHARKYCLIPS_TT_STUDIO`, `SHARKYCLIPS_TT_HEADLESS=1` (tests only), `_TT_PACE`,
  `_TT_TYPE_MS`, `_TT_TIMEOUT_SCALE`.
- Assisted upload (1.2.70, TikTok's default mode "assist", Instagram optional) = `assist.py` (the
  user's own browser started plain on a ClipShift profile, no debugging port: `--remote-debugging-port`
  alone turns navigator.webdriver on) + the "ClipShift Helper" extension in `assist_ext/` (written to
  `<settings>/browser/assist-extension` with its own key; Edge/Opera/Brave load it via `--load-extension`,
  Chrome needs the one-time Load unpacked guide) + `web/assist_api.py` (tasks, `/api/assist/ext/*` behind
  that key, the post job). It fills in and STOPS: never add code that clicks Post / Share
  (`test_assisted_upload.py` checks the extension code). Tests: fake extension reports + real headless Edge
  against `fake_tiktok_studio.py` / `fake_instagram.py`; `SHARKYCLIPS_ASSIST_DEFAULT=semi` in conftest.
  Decisions: `docs/assisted-upload.md`.
- Photo slideshow (1.2.72, 1.2.117 "Video from photos", 1.2.118 for small businesses, users over 50) = `slideshow.py` (data v3, undo, timeline, tidy / best 20,
  logo outro) + `slidekinds.py` (5 kinds, their signs and pace) + `photovision.py` (faces / things / `subject()` = what stands out; blurred, dark, double) +
  `slideframes.py` (the video, frame by frame; `overlays()` = every text; tall `c01`, wide `c02`) + `slidebiz.py` (the business once: logo, closing card) +
  `slidewords.py` (local vision model; hand-written craft words, hashtags, one certain title; plain texts as fallback) + `phonelink.py` (its own tiny server on the home
  network: one code = one phone, 25 min, only this video's photos in / video out, never the app's API) + `web/slideshow_api.py`; UI `pages/Slideshow.tsx`,
  `components/Slide*.tsx`. `frontend/src/slideplay.ts` is a copy of `slideframes.moment` / `Painter` / `slideshow.timeline`: change both together. Meta
  `kind: "slideshow"`; the stream lists and "Render all accepted" skip it. No music here (chosen in the app). Arabic signs: ASS Spacing must stay 0. Rules of its
  screens (>= 16 px, buttons >= 48 px, one main button, no technical word, messages stay) and the whole flow with an emulated phone: `backend/tests/e2e/slideshow_check.py`
  (golden path step 8; `--lang tr --ai --photos <dir>`, `SLIDES_VIEW=390x800`; `SHARKYCLIPS_PHONE_LINK_IP=127.0.0.1` in tests, "" = no network). HEIC via `pi-heif`
  (no GPL x265). Decisions: `docs/slideshow-2.md`. Made-up phone photos: `docs/demo/slidephotos.py`. A fixture server must set `SHARKYCLIPS_DOWNLOADS` too.
- Non-kill moments (1.2.77) = `highlights/signals/voice.py` (CPU pitch + loudness vs the speaker's own
  baseline: `voice_excited`, `scream`, `silence_break`), the `funny` / `fail` trigger lists (11 languages,
  `funny_line` / `fail_line`), the "talk" profile inside Gaming mode (`modes.detect_profile`: Just Chatting /
  IRL from category or title), `candidates.smart_window` (pre-roll from the build-up) + `clean_sentence_end` /
  `trim_dead_tail`, `candidates.headline` (the card's one reason, `frontend/src/headline.ts`) and spoken
  markers (`markers.find_spoken`, config `marker_phrases`: found in the transcript afterwards, no live mic).
  Measure engine changes with `docs/phase-d8/compare_picks.py` on shadow copies (never on the real projects).
- Phase D9 (1.2.78): caption words = `vocab.py` (per game, Whisper `hotwords` = your words + game names only,
  never slang: it made Whisper hear "EZ" in "okay"; correction inside `proof.fix_words`, Turkish endings
  "Reyna'yı"); translated burned captions = `clips.prepare_translation` (local LLM, original captions on failure);
  4 new caption styles + "Vary my style" = `edit/captionlook.py` (bundled OFL fonts via `fontsdir`); sample
  project = `sample.py` + `assets/sample/` (never publishable); YouTube errors with codes + browser cookies +
  one-click yt-dlp update = `ytdlp_tool.py`, `web/import_api.py`. Decisions: `docs/phase-d9.md`.
- One clip touches only itself (1.2.87, `test_no_rerender.py`): a clip's bleeps are "current" by
  `bleepcheck.clip_fingerprint` (its own words / voice words / deep-check items / fixes / edits; stored as
  `bleep_fp2`, old clips upgraded lazily while the old whole-project `bleep_fp` still matches), never by a
  file's mtime. A swear check of some clips adds to `swearscan.json` (`run_scan(merge=True)`, checked parts
  are not re-listened), never replaces it. Finished jobs never re-make a clip that has a video
  (`keep_existing=True`), and a shared clip's video is only re-made when the user edits that clip
  (`easy.is_shared`). A setting change applies to new / re-made clips only.
- LoL match data (1.2.89) = `game/lolive.py` (recorder thread started with the server: while "League of
  Legends.exe" runs it polls the game's Live Client Data API on 127.0.0.1, 2999 first, else the match
  process' listening ports; self-signed cert; match file `lol-match_<time>.events.json` into
  `<settings>/lol_matches/` only (1.2.101: never the recording folder; old files there are moved in by
  `lolive.adopt_from`, a deleted project takes the match files only it used into `<project>/match_data`); spectator / replay not recorded; diagnostics
  `/api/lol/status`, `<settings>/lol_matches/recorder.json`, log lines "LoL match data: ...") +
  `game/lolmatch.py` (video start from file name / mtime-length / creation time / OBS record start; only
  "high" / "medium" confidence is used, kept in `<project>/game_events.json`; the "game" signal then skips
  OCR). Tests: `fake_lol_client.py` (openssl makes a throwaway cert); conftest sets
  `SHARKYCLIPS_LOL_EVENTS=0` and `SHARKYCLIPS_LOL_DEFAULT_PORT=0` (never read a real game from a test).
  3 title options = `titles/options.py` (`publish.title_options`); a tap = the Easy clip pref title
  (`/title-pick`), never a highlights.json write.
- Swipe to pick (1.2.90) = `web/deck.py` (`<project>/deck.json`: pick / skip + undo log; skip is only a mark, the
  board's "Skipped" filter) + `components/SwipeDeck.tsx`; Share opens the normal ShareSheet. A swipe never starts a job.
  LoL match end = `game/matchend.py` (recorder GameEnd / API silent, else an idle process). E2E:
  `backend/tests/e2e/swipe_check.py` (fake YouTube; it must NOT keep golden_path's SHARKYCLIPS_NO_GOVERNOR: that
  also stops the publish loop) + `frontend/scripts/swipe-check.mjs`; CI runs it in the golden-path action.
- Live preview + match timeline (1.2.93): `GET .../candidates/{cid}/live` (`studio.live_view`: the plan from
  `platforms_api._render_options`, the renderer's `text_geometry`, `live.gaps` = what the preview can't show) +
  `components/LiveClip.tsx` (Quick pick, board, share sheet; never renders). Timeline = `game/loltimeline.py`
  (every match event in video time, side me / ally / enemy from the recorder's `roster`; stored as
  `game_events.json` "timeline") + `web/timeline_api.py` (events, clips, talk / laugh peaks, markers; POST
  `/timeline/range` = build-up per kind + `smart_end`, 5-180 s) + `components/MatchTimeline.tsx` (clusters,
  N / P, zoom). E2E: `backend/tests/e2e/timeline_check.py` (timeline-check.mjs + live-preview-check.mjs, 3 h /
  500 marks fixture; `--gif` remakes `docs/timeline-live-preview.gif`); CI runs it in the golden-path action.
- "Why this score?" (1.2.94) = `scorewhy.py` + `web/score_api.py` + `components/ScoreWhy.tsx`: the panel's parts are
  `analyze.SCORE_WEIGHTS` / `score_from_parts` (the same function `viral_score` uses; never a second copy, never an
  LLM "why"), points rounded to add up to the card's score (`card_score`: the sum for the clip as cut now). The
  suggestion = a `shaping.nudge` button tried without saving, shown only when it gains >= 1 point. E2E:
  `backend/tests/e2e/score_check.py` (+ `--gif docs/score-panel.gif`); CI runs it in the golden-path action.
- Speed + tray (1.2.98): the import announces its project early (`ingest(on_project=)`, preliminary meta
  `importing: True`), `prefetch.py` starts the game HUD scan next to Whisper (GPU only, never a guess over LoL match
  data; `game.scan` in-flight registry, `exclusive=False`), `compute_hype(on_partial=)` writes a "first look"
  highlights.json (`preliminary: True`, p-ids) before the slow game signal: `state.refuse_first_look` blocks share /
  deck / edit / render on it. The bottleneck left is the per-clip LLM analysis (render waits for all clips). Measure
  with `scripts/pipeline_bench.py` (`--weak --cut`, `--lol-history`). Tray: `close_to_tray` (default on),
  `start_with_windows` (Startup shortcut `launch --tray --hidden`, `SHARKYCLIPS_STARTUP_DIR` in tests); E2E
  `backend/tests/e2e/tray_check.py` (fake LoL exe via `SHARKYCLIPS_LOL_GAME_EXE`; moves real windows, run by hand).
- Simple flow (1.2.102): no Pro switch (`components/Easy.tsx` SimpleViewButton; the full-tools view = ui_mode "pro",
  opened from Settings > Advanced; `easy.ui_mode` moves everyone to easy once, config `ui_simple_flow`). Board ticks =
  deck.json pick / skip (`share.mark_checked`: score >= 70 / manual / else the best one; POST `/api/deck/{p}/check`),
  nothing ticked = Share off (never "all new"). Card = preview, score, title, tick, Edit (`components/ClipEditSheet.tsx`);
  Quick pick / manual clip in the board's "More" menu (`fixture-state.mjs` boardAction / tickAll / restoreDeck). Replay:
  `easy.FX_DEFAULTS` off, clip pref `replay` (Edit), `fx.REPLAY_MIN_PRIORITY` big moments only, limit fallback
  `shortsfmt.clip_max_s()`; the live preview plays it (`studio.live_replays`, `usePreviewPlayback`). Stuck game note =
  `game/stuckgame.py` (VRAM per process, no window / match over, never closes; env `SHARKYCLIPS_STUCK_GAMES=0` / `_FAKE`).
  E2E: `frontend/scripts/simple-flow-check.mjs` (fixture c11 has a big moment) + golden path's tick -> Share step.
- One-click share everywhere (1.2.103) = `official.py` (ClipShift' own TikTok / Instagram apps: `SWITCH` per platform,
  OFF until the platform approves; keys only from the CI secret `SHARKYCLIPS_OFFICIAL_APPS_JSON` -> installer, never the
  repo; tests: env `SHARKYCLIPS_OFFICIAL_API=tiktok,reels` + `SHARKYCLIPS_OFFICIAL_APPS`) + `platforms.official_start` /
  `official_connected` / `simple` / `meta_on()` (every old `META_AUTOMATION` read) / `purge_stats` (30 days, all on
  Disconnect: the privacy policy promises it). Instagram's redirect = the website relay `docs/sitegen/connect/` (port in
  the OAuth state). Instagram defaults to "assist" like TikTok. YouTube signed out = queued (`waiting.reason
  "reconnect"`, `publishing.resume_after_reconnect`), never failed; `youtube.keep_fresh` renews every 6 h. Settings shows
  `components/SimpleAccounts.tsx` only. Approval texts: `docs/platform-approval/`. Tests: `test_one_click_publish.py`.
- Laughter model (1.2.107): an analysis never downloads a model itself. `highlights/signals/laughter.py` `start_download()`
  (import start, the signal's `check`, app start when a `.part` is left) fetches ced-mini in a daemon thread through
  `downloads.fetch` (resume, retries reset on progress); until then the signal is skipped. State: `/api/laugh-model`,
  `components/LaughModel.tsx`. Tests: `SHARKYCLIPS_NO_LAUGH_DOWNLOAD=1` in conftest, `test_laugh_model.py`.
- Sharing goes first (1.2.108): job lane "share" (exports / covers / a shared clip's queued render + swear check,
  `jobs.hurry_clip`) runs next to the "gpu" lane; `gpugate.py` decides who may hold a heavy model (the analysis parks
  at `governor.checkpoint`, its Whisper moves out and back, never restarts). Lock rule: `gpugate._cv` is the LAST lock;
  never call `acquire()` / `room()` / a checkpoint while holding another lock (else `governor.holding_lock()`).
  `jobs.DATA_KINDS` = never two per project across lanes; `memory.py` keeps one heavy model per slot. `shortsfmt.ensure`
  = the only door before a Short's upload (exact 1080x1920, SAR 1:1, no rotation, <= 180 s to the frame, else fixed or
  refused); the full video never goes through it. After the upload `shortscheck.py` asks `youtube.com/shorts/<id>` (200 =
  Short, redirect = normal video; `SHARKYCLIPS_SHORTS_CHECK=0` in tests). Share files in tests are real clips
  (`backend/tests/shortfile.py`). Measure: `scripts/pipeline_bench.py <video> --share-during`.
- Long video (1.2.109) = `longvision.py` (one cheap picture scan: gray screen, shop, loading) -> `longfacts.py` (words, sound,
  match data, settings) -> `longedit.py` (the plan: what stays, why each cut; pure math, no edge inside a word) ->
  `longsound.py` (the whole sound in one pass: bleeps, 30 ms crossfades, -14 LUFS / -1.5 dB) -> `longrender.py` (picture cut to the
  frame, sound by samples; `<project cache>/long/`, kept file = the plan's digest) -> `longchapters.py`; jobs + endpoints
  `web/longedit_api.py` (`go_on()` at start continues a plan / render cut off by a restart), texts from the match's certain
  facts = `titles/longtext.py` + `longmeta.py` (plain titles in 12 languages as the fallback), cover / upload still `fullvideo.py`. Mode `long_video` edited | raw | off. It runs after the
  clips in the "gpu" lane and steps back for a share or a new import; `picked()`: an old project is never ticked by itself.
  UI `components/LongVideo.tsx` (card), `LongSheet.tsx`, `LongSettings.tsx` (Easy Settings > Advanced AND the full Settings).
  Question at the end of a Short = `question.py` (off by default; config `comment_question`, clip prefs `question` /
  `question_text`; written in English first, then put into the content language; last 2.5 s, drawn by `clips.build_ass` and the live preview alike). E2E: golden path step 7
  (`frontend/scripts/long-video-check.mjs`). Tests: `test_long_video.py`, `test_question.py`.
- UI 2.0 (1.2.112): view transitions = `frontend/src/vt.ts` (`viewTransition(kind, update, {from,to})`, one shared name `vt-hero`,
  `html[data-vt]`; pages load through `screen()` in App.tsx, never React `lazy`: it shows an empty frame), slim bar = `scrolled.ts`, all
  looks in `ui2.css` (loaded last). Glass = prefs `glass` (default on), `html[data-glass]`, colours `--glass-*` in themes.css, blur only
  on pseudo elements. Windows' "reduce motion" always wins (`motion.tsx`, `data-calm`). Checks: `ui2-check.mjs` (contrast from pixels),
  `tick-race-check.mjs` (board answers that arrive late and out of order must never undo a newer tick).
- Chapter names + long video share (1.2.113): `titles/chapterbook.py` = hand-written names per situation (12 languages), `titles/chapternames.py`
  = which of them are TRUE for a chapter (`happened` -> `options`), the local AI only picks by feeling; free AI names (checked) only where
  nothing is certain. Never let the small model write game chapters itself (it made nonsense). Your names: `mine`, kept by "write again"
  (`long_chapters` job, `fullvideo.rename_chapters`). The card's "Share to YouTube" asks in one line (`lv-ask`). One recording goes up once:
  `fullvideo.source_key` / `out_before` (registry), `again` = you said yes. The full upload waits between chunks while a clip uploads
  (`fullvideo_api._clips_first`); after a restart `resume_upload` hands it back to the publish loop when it can't go on.
- Instagram sign-in (1.2.114) = Meta's Unified Login (new apps can't have "Instagram Login"): `platforms.official_start` opens
  facebook.com/dialog/oauth with `official.REELS_CONFIG` (no scope: the configuration holds the permissions, `UNIFIED_SCOPES` = what the
  texts and the policy name), relay -> callback -> `_unified_finish` (code exchange on graph.facebook.com with the META app id + secret) ->
  `me/assigned_instagram_accounts` -> a `graph: "facebook"` token. The keys in the CI secret are the Meta app's, not the Instagram app's.
  The old Instagram Login (`ig_start`, own developer app) stays. Facts and links: `docs/platform-approval/meta.md`, section 3.
- Share everywhere (1.2.116): board button `share-everywhere` -> `ShareSheet everywhere` (no compose; undo -> one result screen) ->
  `/api/share/{p}/publish {"everywhere": true}`: `share._fix_all`, a platform that can't go is left out (`left`: code + params), each
  platform starts in its own try (YouTube first). Facebook = platform `facebook` (`fbpage.py`, Pages only, the Meta sign-in of `reels`:
  `_pending["ig"]["for"]`, access revoked with the last of the two). Owner mode: `official.BEFORE_APPROVAL` (Meta: keys present =
  Connect shows, no switch); `adopt_official` takes over a pasted token of our own app; `connect_failed` / `giveup` = "waiting for
  Meta's approval". No official connection = `web/helped.py` (clipboard + upload page + Explorer in ONE call, only with a ready file;
  `SHARKYCLIPS_HELP_LOG` in tests writes instead of acting) + `HelpSteps` (Handoff.tsx). "assist" only where the Helper really is
  (`assist.has_helper`: Edge / Opera / Brave load it, Chrome only once it has spoken), never open a page nobody fills in. E2E: golden
  path step 6 (`frontend/scripts/share-everywhere-check.mjs`). Tests: `test_share_everywhere.py`.
- Own free key (1.2.119) = `services.py` (the user's OWN Zernio key: Instagram + TikTok; Upload-Post: Facebook; API v2 only, endpoints in
  `findings`-checked docs, key via `secretstore`, never in logs / answers / job params; `keep_fresh_soon` in its own thread) + `web/servicepost.py`
  (post mode "service": every step on disk before the next, one Idempotency-Key, `sent` = only followed, never by hand while unsure;
  `check_first` = "look at your account": only that platform's own Retry posts again, never "Retry all" / Share) + `components/OwnKeys.tsx`.
  Order: official connection > own developer app > service > `hand_mode()`. TikTok via Zernio is public only ("only me" impossible, draft =
  inbox). Fake server `backend/tests/fake_services.py`; E2E `own_keys_check.py`. Never embed the owner's key.
- Easy mode + first start (1.2.119): config `ui_big` -> `html[data-big="on"]`, `big.css` loaded last (16 px / 48 px; off = identical);
  `components/Welcome.tsx` (one question, two cards, `EmptyScreen`), `plainerror.ts` (server errors in plain words, 12 languages; the original
  goes into the report). Turkish texts use "siz" everywhere (app, site, README). E2E `first_start_check.py` (+ `big-check.mjs`). Promise text
  for platforms: "YouTube: one click. TikTok, Instagram, Facebook: ready, last step yours; with your own free Zernio account IG + TikTok go
  by themselves" (never an unconditional "one click everywhere").
- Browser checks on a shared fixture server set up their own state and put it back (`frontend/scripts/fixture-state.mjs`:
  mode checked after setting, settings / review / clips made by hand restored, also on a crash); prove order
  independence with `node frontend/scripts/run-shuffled.mjs <url> <pid> [rounds] [seed]`.
- Icons/logo come from `installer/make_icons.py` (one geometry; `frontend/src/components/Brand.tsx`
  and `backend/sharkyclips/web/splash.html` copy the same paths).
- Settings folder: `~/.sharkyclips` (`config.config_dir()`); `migrate.py` moves an old `~/.clipforge`
  over on start and renames old Windows shortcuts / the Apps & features entry.
- The dev PC (RTX 5070 Laptop, 8 GB) is a test machine only: never hardcode it. Whisper and the LLM
  never share the GPU. Browser tests: Playwright with `channel: "msedge"`, headless.
- README media (screenshots, GIF, social preview) show only the synthetic demo stream from
  `docs/demo/make_demo.py` (no third-party content); `docs/capture.mjs` retakes them from a server
  on a FRESH settings folder.
- Never make the GitHub repo public; the user does that.
