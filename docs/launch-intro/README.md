# Launch intro (1.2.88)

![The new intro, launcher path, Classic dark](intro-1.2.88.gif)

The opening animation of ClipShift: calm, short, original. No sound, no film or brand references.

| Time (normal speed) | What happens |
|---|---|
| 0.08 - 0.70 s | the water line opens from the centre |
| 0.12 - 0.82 s | a thin accent line (gold in Classic dark) draws the fin, then fades |
| 0.50 - 1.00 s | the fin fills in under it, a soft water-coloured glow sits behind the logo |
| 0.66 - 1.28 s | a light sweeps across the fin |
| 0.60 - 1.40 s | the letters of "ClipShift" close in (the tracking tightens) and settle |
| 0.95 - 1.46 s | a short accent rule, then the slogan in the app language |
| + 0.56 s | the logo flies into the header, the app fades in |

Rules (code: `frontend/src/components/Launch.tsx`, CSS: the splash block of `frontend/src/styles.css`,
launcher copy: `backend/sharkyclips/web/splash.html`, checked by `backend/tests/test_launch_intro.py`):

- It never adds waiting time. It plays while the server / app loads. Once the app is ready it runs
  1.5x faster to its end. If loading takes longer than the sequence, the logo breathes (2.8 s
  cycle, scale 1 - 1.035) until the app is ready, never longer than 8 s.
- Every moving part is its own layer (an HTML element or a whole `<svg>`) and only `transform` and
  `opacity` animate, so the compositor keeps it smooth while the app loads. The one exception is the
  stroke draw of the 112 px outline. The in-app copy waits in the dark until the app's first render
  is done (max 0.7 s), so the draw never competes with it.
- A click or any key skips it (about 0.3 s to the app). It plays once per browser session: not on
  reload, not on page changes. Reduced motion: a 0.25 s fade of the last frame, nothing moves.
- Colours come from the theme tokens (`--l-*`), so it follows Classic / Ocean / High contrast, light
  and dark, and the accent colour.

## Before / after

![Before (1.2.87, top) and after (1.2.88, bottom)](before-after.png)

Measured on the dev PC (headless Edge, 1280 x 800, synthetic fixture project, server already running;
medians of 6 runs after one warm-up run; "dropped" = main-thread frames past 16.7 ms during the
visible intro, a stricter measure than what the compositor shows):

| | 1.2.87 | 1.2.88 |
|---|---|---|
| Open the app in the browser (until the intro is gone) | 2644 ms | **1688 ms** |
| Launcher path (splash page -> app -> header) | 2593 ms | **1656 ms** |
| Dropped frames during the intro (6 runs) | 16 (worst frame 141 ms) | **0** (worst 12 ms) |
| Same with the CPU slowed down 4x: open | 2956 ms | **2199 ms** |
| Same with the CPU slowed down 4x: dropped frames (4 runs) | 20 | **0** |

Checked: 3 presets x light / dark at 1024 x 700, 1280 x 800 and 1920 x 1080; the slogan of all 11
languages at 360 x 740, 1280 x 800 and 1920 x 1080 (in the app and on the launcher page: one line,
nothing cut off); skip by click and by key; reduced motion; no replay after reload or a page change;
the breathing loop with a server that does not answer.

Frames: [0.45 s](frame-0450-ms.png) · [0.70 s](frame-0700-ms.png) · [0.95 s](frame-0950-ms.png) ·
[1.50 s](frame-1500-ms.png)
