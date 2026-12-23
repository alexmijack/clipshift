// 1.2.93 Live preview of a clip that has no video yet: what will be shared, drawn live in the browser
// from the source video - no render. One source of truth: the server's render plan made with the very
// options the clip is rendered with when it's shared (GET .../candidates/{cid}/live = studio.live_view):
//   picture   the plan's layout + facecam, cut with previewMath.ts (= clips.split_rects / zoom / shake)
//   text      captions, hook / headline banner where the renderer puts them (clips.render_geometry)
//   graphics  the placed animated graphics (clips.preview_graphics)
//   sound     the plan's own bleep_src: voice ducked + tone (previewAudio.ts = audiomix.apply_bleeps)
//   playback  cut parts skipped, speed-ups faster, loops over the clip's range
// What it can't draw (music, replay inserts, chat bubbles, ...) the plan lists in live.gaps: one short
// note on the card. Used by Quick pick, the Share board cards and the share sheet's phone preview.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, urls, type Candidate, type LiveView } from "../api";
import { usePreviewPlayback, useLiveBleeps, renderRange } from "../editing";
import { useI18n } from "../i18n";
import type { PreviewFx } from "../previewMath";
import { releaseAudio } from "../previewAudio";
import VerticalPreview from "./VerticalPreview";
import "../live.css";

const cache = new Map<string, { at: number; view: Promise<LiveView> }>();
const TTL = 20_000;

/** The live view of a clip (shared between the cards of one screen, refreshed after TTL). */
export function loadLive(pid: string, cid: string, fresh = false): Promise<LiveView> {
  const key = `${pid}\n${cid}`;
  const got = cache.get(key);
  if (got && !fresh && Date.now() - got.at < TTL) return got.view;
  const view = api.live(pid, cid);
  cache.set(key, { at: Date.now(), view });
  view.catch(() => cache.delete(key));
  return view;
}

export function useLiveView(pid: string, cid: string, on = true, rev = 0): { view: LiveView | null; failed: boolean } {
  const [view, setView] = useState<LiveView | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!on) return;
    let alive = true;
    loadLive(pid, cid, rev > 0) // 1.2.102: rev > 0 = the clip just changed (the Edit sheet): fetch it fresh
      .then((v) => alive && (setView(v), setFailed(false)))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [pid, cid, on, rev]);
  return { view: view && view.clip_id === cid ? view : null, failed };
}

/** "Music and the replay are added when it's made" (the language's own list). */
export function useGapNote(gaps: string[] | undefined): string {
  const { t, lang } = useI18n();
  if (!gaps?.length) return "";
  const names = gaps.map((g) => t(`live.gap_${g}`));
  let list = names.join(", ");
  try {
    list = new Intl.ListFormat(lang, { style: "long", type: "conjunction" }).format(names);
  } catch {
    /* old browser: commas */
  }
  return t("live.gaps", { list });
}

export default function LiveClip({
  pid,
  cid,
  start,
  end,
  playing,
  muted,
  title,
  preload = "auto",
  onBlocked,
  testid,
  showGaps = true,
  noteClass = "lc-note",
  rev = 0,
  seek = null,
}: {
  pid: string;
  cid: string;
  start: number;
  end: number;
  /** plays (loops over the clip) while true */
  playing: boolean;
  muted: boolean;
  title?: string;
  preload?: "auto" | "metadata" | "none";
  /** the browser refused sound before a click: it plays muted */
  onBlocked?: () => void;
  testid?: string;
  showGaps?: boolean;
  /** the gap note's class (Quick pick puts it under its top bar) */
  noteClass?: string;
  /** 1.2.102: bump to fetch the plan again (a switch in the Edit sheet changed the clip) */
  rev?: number;
  /** 1.2.102: jump to this source time (a new n = a new jump) */
  seek?: { t: number; n: number } | null;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const { t } = useI18n();
  const { view } = useLiveView(pid, cid, true, rev);
  const opts = view?.live.options ?? null;
  const range = useMemo(() => {
    const r = { start: view?.start ?? start, end: view?.end ?? end };
    return opts && view ? (renderRange(r, opts, view) ?? r) : r;
  }, [view, opts, start, end]);
  const clip = useMemo(() => ({ id: cid, start: range.start, end: range.end }) as Candidate, [cid, range.start, range.end]);
  const words = useMemo(
    () => (view ? view.words.filter((w) => !w.removed).map((w) => (w.shown != null ? { ...w, word: w.shown, censored: !!w.bleep } : w)) : []),
    [view],
  );
  const fx = useMemo<PreviewFx | null>(
    () =>
      view
        ? {
            level: view.zoom_level,
            pulses: view.pulses,
            keep: view.keep,
            loop: !!(view.live.options.loop && view.loop),
            shakes: view.fx?.shakes ?? [],
            punches: view.fx?.punches ?? [],
            fps: view.fps || 30,
            gfx: view.graphics ?? null,
          }
        : null,
    [view],
  );
  const bleeps = useMemo(() => (view && view.bleep_mode !== "off" ? (view.bleep_src ?? []) : []), [view]);
  const gapNote = useGapNote(view?.live.gaps);

  // the render's bleeps on the audio clock, cut parts skipped, speed-ups, the clip looped
  useLiveBleeps(video, view);
  const [replaying, setReplaying] = useState(false);
  usePreviewPlayback(video, playing, view, range.end, () => {}, range.start, undefined, setReplaying);

  useEffect(() => {
    const v = video.current;
    if (v) v.muted = muted;
  }, [muted]);

  useEffect(() => {
    const v = video.current;
    if (!v) return;
    if (!playing) {
      v.pause();
      return;
    }
    if (v.currentTime < range.start - 0.05 || v.currentTime > range.end) v.currentTime = range.start;
    v.muted = muted;
    v.play().catch((e: DOMException) => {
      // 1.2.99: only NotAllowedError means "no sound before a click"; a play() cut short by the next seek or a
      // pause (AbortError, often on a busy PC) is not a block: it used to mute the clip and show "Tap for sound"
      if (e?.name !== "NotAllowedError") return;
      // the browser allows sound only after a click: play muted
      v.muted = true;
      onBlocked?.();
      v.play().catch(() => {});
    });
  }, [playing, range.start, range.end]); // eslint-disable-line react-hooks/exhaustive-deps

  // the paused card shows the clip's first frame (the canvas draws on "seeked")
  useEffect(() => {
    const v = video.current;
    if (!v || playing) return;
    const go = () => {
      if (v.currentTime < range.start - 0.05 || v.currentTime > range.end) v.currentTime = range.start;
    };
    if (v.readyState >= 1) go();
    else v.addEventListener("loadedmetadata", go, { once: true });
    return () => v.removeEventListener("loadedmetadata", go);
  }, [playing, range.start, range.end]);

  useEffect(() => {
    const v = video.current;
    if (v && seek) v.currentTime = seek.t;
  }, [seek?.n]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const v = video.current;
    return () => {
      if (v) releaseAudio(v);
    };
  }, []);

  return (
    <div
      className="lc"
      data-testid={testid}
      data-live={view ? "ready" : "loading"}
      data-replays={view?.replays?.length ?? 0}
      data-replaying={replaying ? "1" : undefined}
      role={title ? "img" : undefined}
      aria-label={title || undefined}
    >
      <video
        ref={video}
        className="lc-src"
        src={`${urls.source(pid)}#t=${start.toFixed(2)}`}
        preload={preload}
        playsInline
        muted={muted}
        aria-hidden="true"
        tabIndex={-1}
      />
      {view && opts ? (
        <VerticalPreview
          video={video}
          clip={clip}
          range={range}
          options={opts}
          facecam={view.live.facecam}
          words={words}
          lang={view.live.language}
          hookText={view.live.hook}
          fx={fx}
          brand={view.brand ? view.brand_preset : null}
          text={view.text}
          banner={view.live.banner}
          question={view.live.question}
          bleeps={bleeps}
        />
      ) : (
        <img className="lc-poster" src={urls.clipPoster(pid, cid, `${start}-${end}`)} alt="" />
      )}
      {replaying && (
        <span className="lc-replay" aria-hidden="true">
          {t("fx.replay_badge")}
        </span>
      )}
      {showGaps && gapNote && (
        <span className={noteClass} data-testid="live-gaps">
          {gapNote}
        </span>
      )}
    </div>
  );
}
