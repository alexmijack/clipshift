// 1.2.93 Match timeline: the whole video on one strip, under the full video (project page, Easy project
// page, manual clip screen). Lanes: LoL events (when match data was matched to the video: kill, death,
// multikill 2-5, ace, baron, dragon, first blood; yours stand out from your team's and the enemy's),
// the clips of the project, talk / laugh / shout peaks and the moments you marked live (Ctrl+Alt+C).
//   hover / focus  a short line: "Pentakill — 24:13 (Viktor)"
//   click          the video jumps a few seconds before the moment
//   Clip from here the range filled in around the moment (server: timeline_api.clip_range), then the
//                  normal manual-clip flow (5 s - 180 s, 3 titles, the AI writes the texts)
//   N / P          next / previous moment (also Arrow keys on a mark); +/- zoom; Ctrl+wheel zooms,
//                  Shift+wheel / the slider scrolls a zoomed strip
// Marks that would overlap at this zoom become one group button ("6"): a click zooms into it. Only the
// groups / marks of the visible window are in the DOM, the playhead moves by transform (no React render
// per frame): a 3-hour video with hundreds of marks stays smooth (timeline-check.mjs measures it).
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { ApiError, req } from "../api";
import { blockedByDialog, typing } from "../editing";
import { fmtTime } from "../format";
import { useI18n } from "../i18n";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import "../timeline.css";

export type TlKind = "kill" | "death" | "multikill" | "ace" | "baron" | "dragon" | "first_blood";
export type TlSide = "me" | "ally" | "enemy" | "other";
export interface TlEvent {
  id: string;
  t: number;
  kind: TlKind;
  side: TlSide;
  mine: boolean;
  who: string | null;
  champion: string | null;
  n?: number;
  start?: number;
  steal?: boolean;
}
export interface TimelineData {
  project_id: string;
  duration: number;
  game: { kind: "lol"; champion: string | null; teams: boolean } | null;
  events: TlEvent[];
  clips: { id: string; start: number; end: number; rank: number | null; manual: boolean; title: string }[];
  peaks: { t: number; kind: "talk" | "laugh" | "shout"; score: number }[];
  markers: { t: number; source: string }[];
  limits: { min_s: number; max_s: number };
  has_source: boolean;
}

export const timelineApi = {
  get: (pid: string) => req<TimelineData>("GET", `/api/projects/${encodeURIComponent(pid)}/timeline`),
  range: (pid: string, body: { t: number; kind: string; start?: number }) =>
    req<{ start: number; end: number; t: number; kind: string }>("POST", `/api/projects/${encodeURIComponent(pid)}/timeline/range`, body),
};

type Layer = TlKind | "talk" | "laugh" | "shout" | "marker" | "clips";
type Lane = "game" | "voice" | "marks";
interface Mark {
  id: string;
  t: number;
  start?: number;
  lane: Lane;
  layer: Layer;
  side: TlSide | null;
  n?: number;
  label: string;
}

const SEEK_BEFORE = 3; // a click on a mark: the video starts this long before the moment
const MIN_PX = 16; // marks closer than this on screen become one group
const MIN_SPAN = 20; // the most zoomed-in view, seconds
const GAME_LAYERS: TlKind[] = ["multikill", "kill", "death", "ace", "baron", "dragon", "first_blood"];

/** The tiny pictures of the marks (24x24 viewBox). */
function Glyph({ layer, n }: { layer: Layer; n?: number }) {
  // the number is drawn by CSS (data-n): the button's name ("Pentakill - 24:13 ...") already says it
  if (layer === "multikill") return <span className="mtl-n" data-n={n ?? 2} aria-hidden="true" />;
  const p: Record<string, string> = {
    kill: "M12 3v5M12 16v5M3 12h5M16 12h5M12 8a4 4 0 1 0 0 8a4 4 0 1 0 0-8z",
    death: "M12 3a7 7 0 0 0-7 7v4l2 2v3h10v-3l2-2v-4a7 7 0 0 0-7-7zM9 11h.01M15 11h.01M10 19v-2M14 19v-2",
    ace: "M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 16.6 6.6 19.5l1.2-6L3.3 9.3l6.1-.7z",
    baron: "M4 18h16l-1.5-9-4.5 4-2-6-2 6-4.5-4z",
    dragon: "M12 3c1 4 6 6 6 11a6 6 0 0 1-12 0c0-3 2-4 2-7 2 1 3 3 3 5 1-2 1-6 1-9z",
    first_blood: "M12 3c3 5 6 8 6 12a6 6 0 0 1-12 0c0-4 3-7 6-12z",
    talk: "M4 5h16v10H9l-5 4z",
    laugh: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18zM8 13c1 2 2.5 3 4 3s3-1 4-3zM9 9h.01M15 9h.01",
    shout: "M3 10v4h4l6 4V6L7 10zM16 8c1.5 1 2 2.5 2 4s-.5 3-2 4M19 5c2.5 2 3 4.5 3 7s-.5 5-3 7",
    marker: "M6 21V4h11l-2 4 2 4H6",
  };
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" focusable="false">
      <path d={p[layer] ?? p.marker} />
    </svg>
  );
}

function clusterize(marks: Mark[], a: number, b: number, width: number): { x: number; items: Mark[] }[] {
  const out: { x: number; items: Mark[] }[] = [];
  const k = width / Math.max(1e-6, b - a);
  for (const m of marks) {
    if (m.t < a || m.t > b) continue;
    const x = (m.t - a) * k;
    const last = out[out.length - 1];
    if (last && x - last.x < MIN_PX) last.items.push(m);
    else out.push({ x, items: [m] });
  }
  return out;
}

export default function MatchTimeline({
  pid,
  video,
  onSeek,
  onClip,
  rev = 0,
  clipLabel,
  hideClips = false,
  embedded = false,
  media,
}: {
  pid: string;
  /** the full video (its time drives the playhead) */
  video: RefObject<HTMLVideoElement | null>;
  onSeek: (t: number) => void;
  /** "Clip from here": the filled-in range */
  onClip: (r: { start: number; end: number }) => void;
  /** a new value reloads the marks (a clip was made) */
  rev?: number;
  clipLabel?: string;
  /** the manual clip screen draws the clips on its own trim timeline already */
  hideClips?: boolean;
  /** inside another dialog / page part (the clip editor): a labelled group, not a second page landmark */
  embedded?: boolean;
  /** shown under the heading, above the strip (the Easy page's full video) */
  media?: ReactNode;
}) {
  const { t, num } = useI18n();
  const toast = useToast();
  const [data, setData] = useState<TimelineData | null>(null);
  const [failed, setFailed] = useState(false);
  const [view, setView] = useState<[number, number] | null>(null);
  const [mineOnly, setMineOnly] = useState(false);
  const [hidden, setHidden] = useState<Set<Layer>>(new Set());
  const [active, setActive] = useState<string | null>(null);
  const [hover, setHover] = useState<{ x: number; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [width, setWidth] = useState(800);
  const box = useRef<HTMLElement>(null);
  const headId = `mtl-h-${useId().replace(/:/g, "")}`;
  const Root = embedded ? "div" : "section";
  const strip = useRef<HTMLDivElement>(null);
  const live = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    let alive = true;
    let timer = 0;
    // 1.2.112: one lost answer (a busy PC) used to hide the whole section for good: ask again first
    const load = (left: number) =>
      timelineApi
        .get(pid)
        .then((d) => {
          if (!alive) return;
          setData(d);
          setFailed(false);
          setView((v) => v ?? [0, Math.max(1, d.duration)]);
        })
        .catch(() => {
          if (!alive) return;
          if (left > 0) timer = window.setTimeout(() => load(left - 1), 1500 * (4 - left));
          else setFailed(true);
        });
    load(3);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [pid, rev]);

  useLayoutEffect(() => {
    const el = strip.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(Math.max(120, el.clientWidth)));
    ro.observe(el);
    setWidth(Math.max(120, el.clientWidth));
    return () => ro.disconnect();
  }, [data]);

  const dur = Math.max(1, data?.duration ?? 1);
  const [a, b] = view ?? [0, dur];
  const sideWord = useCallback(
    (s: TlSide | null) => (s === "me" ? t("tl.side_me") : s === "ally" ? t("tl.side_ally") : s === "enemy" ? t("tl.side_enemy") : ""),
    [t],
  );
  const kindName = useCallback(
    (e: { layer: Layer; n?: number; steal?: boolean }) => {
      if (e.layer === "multikill") return t(`tl.multi_${Math.max(2, Math.min(5, e.n ?? 2))}`);
      if ((e.layer === "baron" || e.layer === "dragon") && e.steal) return t(`tl.${e.layer}_steal`);
      return t(`tl.${e.layer}`);
    },
    [t],
  );

  // every mark, with its line ("Pentakill — 24:13 (Viktor) · You")
  const marks = useMemo<Mark[]>(() => {
    if (!data) return [];
    const out: Mark[] = [];
    for (const e of data.events) {
      const what = kindName({ layer: e.kind, n: e.n, steal: e.steal });
      const who = e.champion || e.who;
      const time = fmtTime(e.t);
      let label = who ? t("tl.label_who", { what, time, who }) : t("tl.label", { what, time });
      const sw = sideWord(e.side);
      if (sw) label += ` · ${sw}`;
      out.push({ id: e.id, t: e.t, start: e.start, lane: "game", layer: e.kind, side: e.side, n: e.n, label });
    }
    data.peaks.forEach((p, i) =>
      out.push({ id: `p${i}`, t: p.t, lane: "voice", layer: p.kind, side: null, label: t("tl.label", { what: t(`tl.${p.kind}`), time: fmtTime(p.t) }) }),
    );
    data.markers.forEach((m, i) =>
      out.push({ id: `m${i}`, t: m.t, lane: "marks", layer: "marker", side: null, label: t("tl.label", { what: t("tl.marker"), time: fmtTime(m.t) }) }),
    );
    return out.sort((x, y) => x.t - y.t);
  }, [data, t, kindName, sideWord]);

  const shown = useMemo(
    () => marks.filter((m) => !hidden.has(m.layer) && !(mineOnly && m.lane === "game" && m.side !== "me")),
    [marks, hidden, mineOnly],
  );
  const lanes = useMemo(() => {
    const by: Record<Lane, Mark[]> = { game: [], voice: [], marks: [] };
    for (const m of shown) by[m.lane].push(m);
    return {
      game: clusterize(by.game, a, b, width),
      voice: clusterize(by.voice, a, b, width),
      marks: clusterize(by.marks, a, b, width),
    };
  }, [shown, a, b, width]);
  const layersHere = useMemo(() => {
    const s = new Set<Layer>();
    for (const m of marks) s.add(m.layer);
    return s;
  }, [marks]);
  const activeMark = shown.find((m) => m.id === active) ?? null;

  const x = (tt: number) => ((tt - a) / Math.max(1e-6, b - a)) * width;
  const clampView = useCallback(
    (lo: number, hi: number): [number, number] => {
      let span = Math.max(Math.min(MIN_SPAN, dur), Math.min(dur, hi - lo));
      if (!Number.isFinite(span)) span = dur;
      let s = Math.max(0, Math.min(lo, dur - span));
      if (!Number.isFinite(s)) s = 0;
      return [s, s + span];
    },
    [dur],
  );
  const zoom = useCallback(
    (factor: number, at?: number) => {
      setView((v) => {
        const [lo, hi] = v ?? [0, dur];
        const c = at ?? (video.current?.currentTime != null && video.current.currentTime >= lo && video.current.currentTime <= hi ? video.current.currentTime : (lo + hi) / 2);
        const span = (hi - lo) * factor;
        const f = (c - lo) / Math.max(1e-6, hi - lo);
        return clampView(c - span * f, c - span * f + span);
      });
    },
    [clampView, dur, video],
  );
  const showAt = useCallback(
    (tt: number) =>
      setView((v) => {
        const [lo, hi] = v ?? [0, dur];
        if (tt >= lo + (hi - lo) * 0.04 && tt <= hi - (hi - lo) * 0.04) return v;
        const span = hi - lo;
        return clampView(tt - span / 2, tt + span / 2);
      }),
    [clampView, dur],
  );

  const say = (text: string) => {
    if (live.current) live.current.textContent = text;
  };
  const pick = (m: Mark, seek = true) => {
    setActive(m.id);
    say(m.label);
    if (seek) onSeek(Math.max(0, m.t - SEEK_BEFORE));
    showAt(m.t);
  };
  const step = (dir: 1 | -1) => {
    if (!shown.length) return;
    const cur = activeMark?.t ?? video.current?.currentTime ?? 0;
    const i = activeMark ? shown.indexOf(activeMark) : -1;
    let m: Mark | undefined;
    if (i >= 0) m = shown[i + dir];
    else m = dir > 0 ? shown.find((s) => s.t > cur + SEEK_BEFORE + 0.01) : [...shown].reverse().find((s) => s.t < cur - 0.01);
    if (m) pick(m);
  };

  // N / P from anywhere on the page (not while typing, not under another dialog)
  const keyRef = useRef<(e: KeyboardEvent) => void>(() => {});
  keyRef.current = (e: KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || typing(e)) return;
    const own = box.current?.closest('[aria-modal="true"]') ?? box.current;
    if (blockedByDialog(e, own)) return;
    const k = e.key.toLowerCase();
    if (k === "n" || k === "p") {
      e.preventDefault();
      step(k === "n" ? 1 : -1);
    }
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => keyRef.current(e);
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  // the strip's own keys: arrows between marks, +/- zoom, 0 = the whole video, Home / End
  const onStripKey = (e: React.KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      e.stopPropagation();
      step(e.key === "ArrowRight" ? 1 : -1);
    } else if (e.key === "+" || e.key === "=") {
      e.preventDefault();
      zoom(0.5);
    } else if (e.key === "-") {
      e.preventDefault();
      zoom(2);
    } else if (e.key === "0") {
      e.preventDefault();
      setView([0, dur]);
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      const m = e.key === "Home" ? shown[0] : shown[shown.length - 1];
      if (m) pick(m);
    }
  };

  // after N / P / arrows the focus follows to the mark's button (or its group)
  useEffect(() => {
    if (!active || !box.current?.contains(document.activeElement)) return;
    const el = box.current.querySelector<HTMLElement>(`[data-ids~="${active}"]`);
    if (el && document.activeElement !== el) el.focus({ preventScroll: true });
  }, [active, lanes]);

  const onWheel = (e: React.WheelEvent) => {
    if (!data) return;
    if (e.ctrlKey || e.metaKey) {
      // (the page zoom is stopped by the non-passive listener below: preventDefault here only warns)
      const r = strip.current!.getBoundingClientRect();
      zoom(e.deltaY > 0 ? 1.25 : 0.8, a + ((e.clientX - r.left) / r.width) * (b - a));
    } else if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      const d = (e.shiftKey ? e.deltaY : e.deltaX) / width;
      setView(clampView(a + d * (b - a), b + d * (b - a)));
    }
  };
  // Ctrl+wheel: the page must not zoom (a passive React listener can't stop it)
  useEffect(() => {
    const el = strip.current;
    if (!el) return;
    const stop = (e: WheelEvent) => (e.ctrlKey || e.metaKey) && e.preventDefault();
    el.addEventListener("wheel", stop, { passive: false });
    return () => el.removeEventListener("wheel", stop);
  }, [data]);

  const clipHere = async () => {
    const v = video.current;
    const at = activeMark ?? null;
    const body = at
      ? { t: at.t, kind: at.layer === "clips" ? "seek" : at.layer, ...(at.start != null ? { start: at.start } : {}) }
      : { t: v?.currentTime ?? a, kind: "seek" };
    setBusy(true);
    try {
      const r = await timelineApi.range(pid, body);
      onClip({ start: r.start, end: r.end });
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };

  const toggle = (l: Layer) =>
    setHidden((h) => {
      const n = new Set(h);
      if (n.has(l)) n.delete(l);
      else n.add(l);
      return n;
    });

  if (failed || (data && !data.has_source)) return null;
  if (!data) {
    return (
      <Root className="mtl" role={embedded ? "group" : undefined} aria-busy="true" aria-label={t("tl.title")}>
        <div className="skeleton" style={{ height: 96 }} />
      </Root>
    );
  }

  const ticks = (() => {
    const span = b - a;
    const steps = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
    const want = span / Math.max(2, Math.floor(width / 90));
    const st = steps.find((s) => s >= want) ?? 3600;
    const out: number[] = [];
    for (let v = Math.ceil(a / st) * st; v <= b; v += st) out.push(v);
    return out;
  })();
  const zoomed = b - a < dur - 0.5;
  const filterLayers: Layer[] = [
    ...GAME_LAYERS.filter((l) => layersHere.has(l)),
    ...(["talk", "laugh", "shout", "marker"] as Layer[]).filter((l) => layersHere.has(l)),
    ...(!hideClips && data.clips.length ? (["clips"] as Layer[]) : []),
  ];
  const clipsShown = !hideClips && !hidden.has("clips");
  const firstLane: Lane = data.game && lanes.game.length ? "game" : lanes.marks.length ? "marks" : "voice";
  const groupLabel = (items: Mark[]) =>
    t("tl.group", { n: num(items.length), from: fmtTime(items[0].t), to: fmtTime(items[items.length - 1].t) });
  const laneRow = (lane: Lane, title: string) => {
    const groups = lanes[lane];
    return (
      <div className={`mtl-lane lane-${lane}`} role="group" aria-label={title}>
        {groups.map((g) => {
          const one = g.items.length === 1 ? g.items[0] : null;
          const ids = g.items.map((m) => m.id).join(" ");
          const isActive = !!active && g.items.some((m) => m.id === active);
          const best = one ?? g.items.find((m) => m.side === "me") ?? g.items[0];
          const label = one ? one.label : groupLabel(g.items);
          return (
            <button
              key={`${lane}-${g.items[0].id}`}
              type="button"
              className={`mtl-mark k-${best.layer}${best.side ? ` s-${best.side}` : ""}${one ? "" : " is-group"}${isActive ? " is-active" : ""}`}
              style={{ transform: `translateX(${g.x}px)` }}
              data-ids={ids}
              data-t={best.t}
              tabIndex={isActive || (!active && g === groups[0] && lane === firstLane) ? 0 : -1}
              aria-label={label}
              aria-current={isActive ? "true" : undefined}
              onMouseEnter={() => setHover({ x: g.x, text: label })}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover({ x: g.x, text: isActive && activeMark ? activeMark.label : label })}
              onBlur={() => setHover(null)}
              onClick={(e) => {
                e.stopPropagation();
                if (one) pick(one);
                else {
                  const lo = g.items[0].t;
                  const hi = g.items[g.items.length - 1].t;
                  if (hi - lo < 1 || b - a <= MIN_SPAN + 0.5) pick(best);
                  else {
                    const pad = Math.max(4, (hi - lo) * 0.25);
                    setView(clampView(lo - pad, hi + pad));
                    setActive(best.id);
                    say(groupLabel(g.items));
                  }
                }
              }}
            >
              {one ? <Glyph layer={one.layer} n={one.n} /> : <span className="mtl-n" data-n={g.items.length > 99 ? "99+" : num(g.items.length)} aria-hidden="true" />}
            </button>
          );
        })}
      </div>
    );
  };
  return (
    <Root className="mtl" ref={box as RefObject<HTMLDivElement>} role={embedded ? "group" : undefined} aria-labelledby={headId} data-testid="match-timeline">
      <div className="mtl-head">
        <h2 className="mtl-title" id={headId}>
          <Icon name="list" size={16} /> {t("tl.title")}
        </h2>
        <div className="mtl-tools">
          {data.game && (
            <label className="mtl-mine">
              <input type="checkbox" checked={mineOnly} onChange={(e) => setMineOnly(e.target.checked)} data-testid="tl-mine" /> {t("tl.only_mine")}
            </label>
          )}
          <button type="button" className="btn btn-sm btn-ghost icon-btn" onClick={() => zoom(2)} disabled={!zoomed} aria-label={t("tl.zoom_out")} title={`${t("tl.zoom_out")} (−)`} data-testid="tl-zoom-out">
            <Icon name="minus" />
          </button>
          <button type="button" className="btn btn-sm btn-ghost icon-btn" onClick={() => zoom(0.5)} disabled={b - a <= Math.min(MIN_SPAN, dur) + 0.5} aria-label={t("tl.zoom_in")} title={`${t("tl.zoom_in")} (+)`} data-testid="tl-zoom-in">
            <Icon name="plus" />
          </button>
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => setView([0, dur])} disabled={!zoomed} data-testid="tl-zoom-fit">
            {t("tl.zoom_fit")}
          </button>
        </div>
      </div>
      {media}
      {filterLayers.length > 1 && (
        <div className="mtl-filters" role="group" aria-label={t("tl.filters")}>
          {filterLayers.map((l) => (
            <button
              key={l}
              type="button"
              className={`mtl-chip k-${l}`}
              aria-pressed={!hidden.has(l)}
              onClick={() => toggle(l)}
              data-testid={`tl-filter-${l}`}
            >
              <span className="mtl-chip-dot" aria-hidden="true">
                {l === "clips" ? null : <Glyph layer={l} n={5} />}
              </span>
              {l === "multikill" ? t("tl.multikills") : l === "clips" ? t("tl.clips") : t(`tl.${l}`)}
            </button>
          ))}
        </div>
      )}

      <div
        className="mtl-strip"
        ref={strip}
        onWheel={onWheel}
        onKeyDown={onStripKey}
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const tt = a + ((e.clientX - r.left) / r.width) * (b - a);
          setActive(null);
          onSeek(Math.max(0, Math.min(dur, tt)));
        }}
        data-testid="tl-strip"
        data-view={`${a.toFixed(2)},${b.toFixed(2)}`}
        data-width={width}
      >
        <div className="mtl-axis" aria-hidden="true">
          {ticks.map((v) => (
            <span key={v} style={{ transform: `translateX(${x(v)}px)` }}>
              {fmtTime(v)}
            </span>
          ))}
        </div>
        {data.game ? laneRow("game", t("tl.lane_game")) : null}
        {clipsShown && (
          <div className="mtl-lane lane-clips" role="group" aria-label={t("tl.clips")}>
            {data.clips
              .filter((c) => c.end >= a && c.start <= b)
              .map((c) => {
                const l = Math.max(0, x(c.start));
                const w = Math.max(3, Math.min(width, x(c.end)) - l);
                const name = c.title || (c.manual ? t("mc.badge") : `#${c.rank}`);
                const label = t("tl.clip_label", { name, from: fmtTime(c.start), to: fmtTime(c.end) });
                return (
                  <button
                    key={c.id}
                    type="button"
                    tabIndex={-1}
                    className={`mtl-clip${c.manual ? " is-manual" : ""}`}
                    style={{ transform: `translateX(${l}px)`, width: w }}
                    aria-label={label}
                    data-clip={c.id}
                    onMouseEnter={() => setHover({ x: l + w / 2, text: label })}
                    onMouseLeave={() => setHover(null)}
                    onClick={(e) => {
                      e.stopPropagation();
                      setActive(null);
                      onSeek(c.start);
                      say(label);
                    }}
                  />
                );
              })}
          </div>
        )}
        {laneRow("marks", t("tl.marker"))}
        {laneRow("voice", t("tl.lane_voice"))}
        <Playhead video={video} a={a} b={b} width={width} />
        {hover && (
          <span className="mtl-tip" role="tooltip" style={{ transform: `translateX(${Math.max(70, Math.min(width - 70, hover.x))}px)` }} data-testid="tl-tip">
            {hover.text}
          </span>
        )}
      </div>
      {zoomed && (
        <input
          type="range"
          className="mtl-scroll"
          min={0}
          max={Math.max(0, dur - (b - a))}
          step={Math.max(0.1, (b - a) / 50)}
          value={a}
          onChange={(e) => {
            const s = Number(e.target.value);
            setView(clampView(s, s + (b - a)));
          }}
          aria-label={t("tl.scroll")}
          aria-valuetext={`${fmtTime(a)} – ${fmtTime(b)}`}
          data-testid="tl-scroll"
        />
      )}
      <div className="mtl-foot">
        <p className="mtl-now" aria-live="polite" ref={live} data-testid="tl-live" />
        <span className="mtl-hint muted">{t("tl.hint")}</span>
        <button type="button" className="btn btn-sm btn-primary" onClick={clipHere} disabled={busy} data-testid="tl-clip-here">
          {busy ? <span className="spinner" /> : <Icon name="scissors" />} {clipLabel ?? t("tl.clip_here")}
        </button>
      </div>
      {!data.game && !marks.length && !data.clips.length && <p className="muted mtl-empty">{t("tl.empty")}</p>}
    </Root>
  );
}

/** The playhead: moved by transform on every frame while the video plays (no React render). */
function Playhead({ video, a, b, width }: { video: RefObject<HTMLVideoElement | null>; a: number; b: number; width: number }) {
  const el = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const v = video.current;
    let raf = 0;
    const put = () => {
      const tt = v?.currentTime ?? 0;
      const node = el.current;
      if (node) {
        const inside = tt >= a && tt <= b;
        node.style.opacity = inside ? "1" : "0";
        node.style.transform = `translateX(${((tt - a) / Math.max(1e-6, b - a)) * width}px)`;
      }
    };
    const loop = () => {
      put();
      if (v && !v.paused) raf = requestAnimationFrame(loop);
    };
    const kick = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(loop);
    };
    const evs = ["play", "seeked", "timeupdate", "loadedmetadata"];
    evs.forEach((e) => v?.addEventListener(e, kick));
    kick();
    return () => {
      cancelAnimationFrame(raf);
      evs.forEach((e) => v?.removeEventListener(e, kick));
    };
  }, [video, a, b, width]);
  return <span className="mtl-head-line" ref={el} aria-hidden="true" data-testid="tl-playhead" />;
}
