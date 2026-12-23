// 1.2.82 (phase 11): the trim timeline's rules, kept apart from the drawing so they stay simple.
// The limit itself comes from the server (shortsfmt.clip_limits via /api/meta): one place for
// Shorts / Reels / TikTok. The server checks the same limit again on save.

export type Handle = "start" | "end" | "move";

export interface RangeLimits {
  /** the longest a clip may be (the shortest platform limit), seconds */
  max: number;
  /** the shortest a clip may be, seconds */
  min: number;
  /** the full video's length, seconds */
  duration: number;
}

export interface Moved {
  start: number;
  end: number;
  /** the handle stopped at the platforms' limit ("max") or the shortest clip ("min") */
  hit: "max" | "min" | null;
}

const r2 = (x: number) => Math.round(x * 100) / 100;

/** Move one handle (or the whole range, "move": t = the new start) to t. Never longer than
 * lim.max, never shorter than lim.min, never outside the video. */
export function moveRange(handle: Handle, start: number, end: number, t: number, lim: RangeLimits): Moved {
  const dur = Math.max(lim.duration, 0);
  const min = Math.min(lim.min, dur);
  const max = Math.max(lim.max, min);
  let hit: Moved["hit"] = null;
  let s = start;
  let e = end;
  if (handle === "start") {
    s = Math.max(0, Math.min(t, e - min));
    if (t > e - min) hit = "min";
    if (e - s > max) {
      s = e - max;
      hit = "max";
    }
  } else if (handle === "end") {
    e = Math.min(dur, Math.max(t, s + min));
    if (t < s + min) hit = "min";
    if (e - s > max) {
      e = s + max;
      hit = "max";
    }
  } else {
    const len = Math.min(e - s, max);
    s = Math.max(0, Math.min(t, dur - len));
    e = s + len;
  }
  return { start: r2(s), end: r2(e), hit };
}

/** A first range for a clip made by hand: `len` seconds from t (inside the video and the limit). */
export function newRange(t: number, len: number, lim: RangeLimits): { start: number; end: number } {
  const l = Math.max(lim.min, Math.min(len, lim.max, lim.duration));
  const s = Math.max(0, Math.min(t, lim.duration - l));
  return { start: r2(s), end: r2(s + l) };
}

/** The part of the video the timeline shows: the range with room around it to grow. */
export function viewAround(start: number, end: number, duration: number, pad?: number): [number, number] {
  const p = pad ?? Math.max(15, Math.min(60, (end - start) * 0.8));
  return [Math.max(0, start - p), Math.min(duration, end + p)];
}

/** "33:29.1" (or "1:02:03.4"). */
export function clock(sec: number): string {
  const s = Math.max(0, sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = (s % 60).toFixed(1).padStart(4, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

/** 1.2.85: a typed time -> seconds: "1:02:03.4", "2:15", "2:15,5", "135.5" (null when it isn't a time). */
export function parseClock(text: string): number | null {
  const s = text.trim().replace(",", ".");
  if (!s) return null;
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(s) && !/^\d*\.\d+$/.test(s)) return null;
  const parts = s.split(":");
  let sec = 0;
  for (const p of parts) sec = sec * 60 + Number(p);
  return Number.isFinite(sec) ? Math.round(sec * 1000) / 1000 : null;
}
