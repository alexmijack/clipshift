import { useEffect, useId, useRef, useState } from "react";
import { useI18n } from "../i18n";
import { motion } from "../motion";
import { CS_C_PATH, CS_S_PATH, MARK_RX } from "./Brand";

// Launch sequence (1.2.88, CS mark 1.2.115, ~1.4 s + a 0.56 s exit; click / any key skips):
//   the gradient tile springs in -> the white C and S settle on it -> a ring pulses out and a
//   light sweeps across -> the letters of the wordmark close in -> accent rule + slogan -> the
//   logo and the wordmark fly into the header (shared element), the app fades in underneath.
// It never adds waiting time: it plays while the app loads, runs faster (HURRY) once the app is
// ready, and when loading takes longer than the sequence the logo breathes until it is ready.
// The launcher's splash page (backend/sharkyclips/web/splash.html, same markup + CSS) plays the
// intro while the server starts, then opens the app with ?splash=done; index.html paints the
// last frame (#boot-launch) and this component flies it into the header. Keep all three in sync
// (test_launch_intro.py checks the markup).

export const SEQ_MS = 1400; // the sequence, at normal speed
export const HURRY = 1.5; // playback rate once the app is ready before the sequence is over
const MAX_WAIT_MS = 8000; // never hold the app longer than this, ready or not
const START_MAX_MS = 700; // the longest the in-app intro waits in the dark for the app's first render
const FLY_MS = 560;
const FLY_FAST_MS = 280; // after a skip
const SESSION_KEY = "sc-splash-shown";
const EASE = "cubic-bezier(0.2, 0.7, 0.2, 1)";

function shownThisSession(): boolean {
  try {
    return sessionStorage.getItem(SESSION_KEY) === "1";
  } catch {
    return false;
  }
}

function markShown() {
  try {
    sessionStorage.setItem(SESSION_KEY, "1");
  } catch {
    /* private mode */
  }
}

function center(r: DOMRect) {
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
}

/** Fly the launch logo + wordmark into the header, fade the rest. Calls done() at the end. */
export function handoff(root: HTMLElement, done: () => void, own = false, fast = false) {
  const html = document.documentElement;
  const level = motion();
  const finish = () => {
    html.classList.remove("launch-handoff", "boot-handover");
    if (own) root.remove(); // index.html's copy; React removes its own
    done();
    window.setTimeout(() => html.classList.remove("app-enter"), 900);
  };
  root.classList.remove("launch-breathe");
  if (level !== "full") {
    root.animate([{ opacity: 1 }, { opacity: 0 }], { duration: level === "off" ? 0 : 260, fill: "forwards" })
      .finished.then(finish, finish);
    return;
  }
  const fly_ms = fast ? FLY_FAST_MS : FLY_MS;
  const mark = root.querySelector<HTMLElement>(".launch-mark");
  const word = root.querySelector<HTMLElement>(".launch-word-text");
  const headMark = document.querySelector<SVGElement>(".topbar .brand-mark svg");
  const headWord = document.querySelector<HTMLElement>(".topbar .brand-name");
  html.classList.add("launch-handoff", "app-enter");
  const opts: KeyframeAnimationOptions = { duration: fly_ms, easing: EASE, fill: "forwards" };
  const anims: Animation[] = [];
  const fly = (el: Element | null, target: Element | null, scaleBy: "width" | "height") => {
    if (!el || !target) return;
    const a = el.getBoundingClientRect();
    const b = target.getBoundingClientRect();
    if (!a.width || !b.width || getComputedStyle(target).display === "none") {
      // no target (the header hides its wordmark on narrow windows): lift and fade out
      anims.push(
        el.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(-8px) scale(0.98)" }], {
          duration: fast ? 160 : 260,
          easing: "ease-out",
          fill: "forwards",
        }),
      );
      return;
    }
    const ca = center(a);
    const cb = center(b);
    const s = scaleBy === "width" ? b.width / a.width : b.height / a.height;
    anims.push(
      el.animate(
        [{ transform: "translate(0, 0) scale(1)" }, { transform: `translate(${cb.x - ca.x}px, ${cb.y - ca.y}px) scale(${s})` }],
        opts,
      ),
    );
  };
  fly(mark, headMark, "width");
  fly(word, headWord, "height");
  root
    .querySelectorAll(".launch-slogan, .launch-hint, .launch-rule, .launch-glow, .launch-ring, .launch-sheen-box")
    .forEach((el) =>
      anims.push(el.animate([{ opacity: getComputedStyle(el).opacity }, { opacity: 0 }], { duration: fast ? 140 : 200, fill: "forwards", easing: "ease-out" })),
    );
  anims.push(
    root.animate([{ backgroundColor: getComputedStyle(root).backgroundColor }, { backgroundColor: "transparent" }], {
      duration: fast ? 240 : 400,
      delay: fast ? 40 : 120,
      easing: "ease-out",
      fill: "forwards",
    }),
  );
  root.style.pointerEvents = "none";
  Promise.all(anims.map((a) => a.finished)).then(finish, finish);
}

const LETTERS = "ClipShift".split("");

/** The launch markup: the same in splash.html and index.html (#boot-launch). */
export function LaunchStage({ slogan, hint, idBase }: { slogan: string; hint?: string; idBase: string }) {
  return (
    <>
      <div className="launch-stage">
        <div className="launch-mark-wrap">
          <div className="launch-glow" aria-hidden="true" />
          <div className="launch-ring" aria-hidden="true" />
          <div className="launch-mark" aria-hidden="true">
            <svg className="launch-l launch-tile" viewBox="0 0 64 64">
              <defs>
                <linearGradient id={`${idBase}-mark`} x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0" className="launch-mark-a" />
                  <stop offset="0.5" className="launch-mark-b" />
                  <stop offset="1" className="launch-mark-c" />
                </linearGradient>
                <linearGradient id={`${idBase}-gloss`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" className="launch-gloss-a" />
                  <stop offset="0.55" className="launch-gloss-b" />
                </linearGradient>
              </defs>
              <rect x="2" y="2" width="60" height="60" rx={MARK_RX} fill={`url(#${idBase}-mark)`} />
              <rect x="2" y="2" width="60" height="60" rx={MARK_RX} fill={`url(#${idBase}-gloss)`} />
              <rect x="2.5" y="2.5" width="59" height="59" rx={MARK_RX - 0.5} fill="none" stroke="var(--mark-ink)" strokeOpacity="0.18" />
              <path className="launch-letter-c" d={CS_C_PATH} />
              <path className="launch-letter-s" d={CS_S_PATH} />
            </svg>
            <div className="launch-l launch-sheen-box">
              <div className="launch-sheen" />
            </div>
          </div>
        </div>
        <div className="launch-word" dir="ltr">
          <span className="launch-word-text" role="img" aria-label="ClipShift">
            {LETTERS.map((c, i) => (
              <span key={i} aria-hidden="true">
                {c}
              </span>
            ))}
          </span>
        </div>
        <div className="launch-rule" aria-hidden="true" />
        <p className="launch-slogan">{slogan}</p>
      </div>
      {hint && <span className="launch-hint">{hint}</span>}
    </>
  );
}

/** In-app launch: plays once per browser session (the launcher's splash page counts), or
 * takes over index.html's last frame after the launcher's splash page. `ready` = the app has
 * what it needs to show its first screen. */
export default function Launch({ onDone, ready = true }: { onDone: () => void; ready?: boolean }) {
  const { t } = useI18n();
  const idBase = useId().replace(/:/g, "");
  const ref = useRef<HTMLDivElement>(null);
  const [mode] = useState<"handover" | "skip" | "play">(() => {
    if (document.documentElement.classList.contains("boot-handover") && document.getElementById("boot-launch"))
      return "handover";
    document.getElementById("boot-launch")?.remove(); // index.html's copy is only for the hand-over
    if (shownThisSession() || motion() === "off") return "skip";
    return "play";
  });
  const started = useRef(false);
  const readyRef = useRef(ready);
  const onReady = useRef<() => void>(() => {});
  readyRef.current = ready;

  useEffect(() => {
    if (ready) onReady.current();
  }, [ready]);

  useEffect(() => {
    markShown();
    if (mode === "skip") {
      document.getElementById("boot-launch")?.remove();
      onDone();
      return;
    }
    if (mode === "handover") {
      const url = new URL(window.location.href);
      url.searchParams.delete("splash");
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
      const boot = document.getElementById("boot-launch")!;
      // Wait one frame so the header is laid out, plus the web fonts (max 300 ms).
      const go = () => {
        if (started.current) return;
        started.current = true;
        requestAnimationFrame(() => handoff(boot, onDone, true));
      };
      Promise.race([document.fonts?.ready ?? Promise.resolve(), new Promise((r) => setTimeout(r, 300))]).then(go);
      return;
    }
    const root = ref.current!;
    const full = motion() === "full";
    // A clock that follows the playback rate: the sequence ends at SEQ_MS of *its* time.
    let rate = 1;
    let v0 = 0;
    let t0 = performance.now();
    let ended = false;
    let endTimer = 0;
    // Full motion starts in the dark (.launch-wait, rendered paused) until the app's first burst
    // of work is over: it is ready (and rendered), or START_MAX_MS passed. Nothing jumps then.
    let waiting = full;
    const virt = () => v0 + (performance.now() - t0) * rate;
    const leave = (fast: boolean) => {
      if (started.current) return;
      started.current = true;
      window.clearTimeout(endTimer);
      window.clearTimeout(maxTimer);
      window.clearTimeout(waitTimer);
      root.classList.remove("launch-wait");
      if (fast) root.classList.add("launch-static"); // jump to the last frame (skip)
      requestAnimationFrame(() => handoff(root, onDone, false, fast));
    };
    const atEnd = () => {
      ended = true;
      if (readyRef.current) leave(false);
      else if (full) root.classList.add("launch-breathe"); // still loading: breathe, don't freeze
    };
    // Reduced motion: the last frame fades in (0.25 s), then the app as soon as it is ready.
    const seq = full ? SEQ_MS : 250;
    const schedule = () => {
      window.clearTimeout(endTimer);
      endTimer = window.setTimeout(atEnd, Math.max(0, (seq - virt()) / rate));
    };
    const begin = () => {
      if (!waiting || started.current) return;
      waiting = false;
      window.clearTimeout(waitTimer);
      t0 = performance.now();
      v0 = 0;
      if (readyRef.current) {
        rate = HURRY;
        root.getAnimations({ subtree: true }).forEach((a) => (a.playbackRate = HURRY));
      }
      root.classList.remove("launch-wait");
      performance.mark?.("sc-launch-begin"); // the layout / frame checks measure from here
      schedule();
    };
    onReady.current = () => {
      if (started.current) return;
      if (waiting) {
        requestAnimationFrame(() => window.setTimeout(begin, 0)); // after the app's render
        return;
      }
      if (ended) return leave(false);
      if (!full || rate !== 1) return;
      v0 = virt();
      t0 = performance.now();
      rate = HURRY;
      root.getAnimations({ subtree: true }).forEach((a) => a.updatePlaybackRate(HURRY));
      schedule();
    };
    const waitTimer = window.setTimeout(begin, full ? START_MAX_MS : 0);
    if (!full) schedule();
    const maxTimer = window.setTimeout(() => leave(false), MAX_WAIT_MS);
    if (readyRef.current) onReady.current();
    const skip = () => leave(true);
    const key = (e: KeyboardEvent) => {
      if (!e.repeat) skip();
    };
    root.addEventListener("click", skip);
    window.addEventListener("keydown", key);
    return () => {
      window.clearTimeout(endTimer);
      window.clearTimeout(maxTimer);
      window.clearTimeout(waitTimer);
      onReady.current = () => {};
      window.removeEventListener("keydown", key);
      root.removeEventListener("click", skip);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (mode !== "play") return null;
  return (
    <div className={motion() === "full" ? "launch launch-wait" : "launch"} ref={ref} role="status" aria-live="polite" aria-label="ClipShift">
      <LaunchStage slogan={t("brand.slogan")} hint={t("splash.skip")} idBase={idBase} />
    </div>
  );
}
