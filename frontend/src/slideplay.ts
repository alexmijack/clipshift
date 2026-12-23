// The live preview of a video from photos (1.2.117, 1.2.118): every frame is drawn in the browser, so each change shows at
// once. The same numbers as backend/sharkyclips/slideshow.py (timeline, reveal, zoom_at) and slideframes.py (moment,
// Painter.frame): change both sides together (test_slideshow.py and frontend/scripts/slideshow-check.mjs compare them).

export type SlideTransition = "crossfade" | "slide" | "zoom" | "dip";
export type SlideShape = "tall" | "wide";

export interface SlideZoom {
  z: number;
  fx: number;
  fy: number;
}

/** One part of the video: a photo, or (with `from`) before and after with the divider that moves between them. */
export interface SlideSegment {
  photo: number;
  from: number | null;
  start: number;
  len: number;
  tail: number;
}

export interface SlideTimeline {
  fps: number;
  frames: number;
  total: number;
  per_photo: number;
  xfade: number;
  segments: SlideSegment[];
  end: "card" | "logo" | null;
  outro_at: number | null;
  outro_frames: number;
  outro_xfade: number;
}

export interface SlideOverlay {
  key: string;
  kind: "tag" | "side" | "note" | "hook" | "mark";
  text: string;
  start: number;
  end: number;
  fade: number;
  side: "before" | "after" | null;
}

export const FPS = 30;
const END_S = { card: 3, logo: 1.5 };
const OUTRO_XFADE_S = 0.4;
const ZOOM_OUT = 0.22;

/** Python's round(): a half goes to the even number. */
function round(x: number): number {
  const f = Math.floor(x);
  const d = x - f;
  if (d !== 0.5) return Math.round(x);
  return f % 2 === 0 ? f : f + 1;
}

export function timeline(n: number, total: number, end: "card" | "logo" | null, xfade: number, pair: [number, number] | null): SlideTimeline {
  const frames = round(total * FPS);
  const logo = end ? round(END_S[end] * FPS) : 0;
  const pics = frames - logo;
  let parts: [number, number | null, number][];
  if (pair && n > 1) {
    const [a, b] = pair;
    const rest = Array.from({ length: n }, (_, k) => k).filter((k) => k !== a && k !== b);
    const first = rest.length ? Math.min(4.4 * FPS, pics * 0.38) : pics * 0.62;
    const last = rest.length ? Math.min(2.6 * FPS, pics * 0.24) : pics - first;
    const mid = rest.length ? (pics - first - last) / rest.length : 0;
    parts = [[b, a, first], ...rest.map((k) => [k, null, mid] as [number, null, number]), [b, null, last]];
  } else parts = Array.from({ length: n }, (_, k) => [k, null, pics / n]);
  const starts = [0];
  let at = 0;
  for (const p of parts) {
    at += p[2];
    starts.push(round(at));
  }
  if (parts.length) starts[starts.length - 1] = pics;
  const x = parts.length ? round(Math.min(xfade * FPS, Math.min(...parts.map((p) => p[2])) / 3)) : 0;
  const ox = end ? Math.floor(OUTRO_XFADE_S * FPS) : 0;
  return {
    fps: FPS,
    frames,
    total: frames / FPS,
    per_photo: n ? pics / n / FPS : 0,
    xfade: x,
    segments: parts.map((p, k) => ({ photo: p[0], from: p[1], start: starts[k], len: starts[k + 1] - starts[k], tail: k === parts.length - 1 ? ox : x })),
    end,
    outro_at: end ? pics : null,
    outro_frames: logo,
    outro_xfade: ox,
  };
}

const clamp = (x: number) => Math.min(1, Math.max(0, x));
const smooth = (a: number) => {
  const x = clamp(a);
  return x * x * (3 - 2 * x);
};

/** How much of "after" the divider shows (slideshow.reveal). */
export function reveal(p: number): number {
  const go = (a: number, b: number, x: number, y: number) => x + (y - x) * smooth((p - a) / (b - a));
  if (p < 0.46) return go(0.2, 0.46, 0, 0.62);
  if (p < 0.64) return go(0.46, 0.64, 0.62, 0.4);
  return go(0.64, 0.86, 0.4, 1);
}

export interface SlideScene {
  timeline: SlideTimeline;
  transition: SlideTransition;
  zooms: SlideZoom[];
  photo: (k: number) => CanvasImageSource | null;
  overlays: (SlideOverlay & { image: () => CanvasImageSource | null })[];
  /** the closing card, or the logo's frames on one picture */
  card: (() => CanvasImageSource | null) | null;
  sprite: { image: () => CanvasImageSource | null; w: number; h: number; cols: number };
}

/** What frame i shows (slideframes.moment): a and b are parts of the timeline. */
export function moment(tl: SlideTimeline, i: number) {
  const segs = tl.segments;
  let k = 0;
  while (k + 1 < segs.length && segs[k + 1].start <= i) k++;
  const at = (j: number) => (i - segs[j].start) / Math.max(1, segs[j].len + segs[j].tail - 1);
  let a = k;
  let b = -1;
  let mix = 0;
  if (k > 0 && i - segs[k].start < tl.xfade) {
    a = k - 1;
    b = k;
    mix = (i - segs[k].start + 1) / (tl.xfade + 1);
  }
  let logo = -1;
  if (tl.outro_at != null && i >= tl.outro_at) {
    logo = i - tl.outro_at;
    mix = Math.min(1, (logo + 1) / (tl.outro_xfade + 1));
    b = -1;
  }
  return { a, ap: segs.length ? at(a) : 0, b, bp: b >= 0 ? at(b) : 0, mix, logo };
}

const dividerAt = (s: SlideSegment, p: number, W: number) => W * (1 - reveal((p * (s.len + s.tail - 1)) / Math.max(1, s.len)));

/** Draws frame i. False = a picture of it wasn't there yet. */
export function drawFrame(ctx: CanvasRenderingContext2D, s: SlideScene, i: number, W = ctx.canvas.width, H = ctx.canvas.height): boolean {
  const tl = s.timeline;
  let full = true;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  if (!tl.segments.length) {
    ctx.clearRect(0, 0, W, H);
    return false;
  }
  const photo = (k: number, p: number, alpha: number, extra: number, dx: number, still: boolean) => {
    const im = s.photo(k);
    const m = s.zooms[k] ?? { z: 1, fx: 0.5, fy: 0.5 };
    const q = clamp(p);
    const z = still ? 1 : 1 + (m.z - 1) * (k % 2 === 0 ? q : 1 - q);
    const fx = m.fx * W;
    const fy = m.fy * H;
    ctx.globalAlpha = alpha;
    ctx.setTransform(z * extra, 0, 0, z * extra, (fx - z * fx) * extra + ((1 - extra) * W) / 2 + dx, (fy - z * fy) * extra + ((1 - extra) * H) / 2);
    if (im) ctx.drawImage(im, 0, 0, W, H);
    else {
      full = false;
      ctx.fillStyle = "#0b1020";
      ctx.fillRect(0, 0, W, H);
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 1;
  };
  const part = (j: number, p: number, alpha: number, extra = 1, dx = 0) => {
    const g = tl.segments[j];
    if (g.from == null) return photo(g.photo, p, alpha, extra, dx, false);
    const x = dividerAt(g, p, W);
    photo(g.from, 0, alpha, extra, dx, true);
    ctx.save();
    ctx.beginPath();
    ctx.rect(Math.round(x) + dx, 0, W, H);
    ctx.clip();
    photo(g.photo, 0, alpha, extra, dx, true);
    ctx.restore();
    if (x <= 0 || x >= W) return;
    const k = Math.min(W, H) / 1080;
    const y = H * 0.52;
    ctx.globalAlpha = alpha;
    ctx.fillStyle = "#fff";
    ctx.fillRect(x + dx - 4 * k, 0, 8 * k, H);
    ctx.beginPath();
    ctx.arc(x + dx, y, 50 * k, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "rgb(14,42,48)";
    for (const d of [-1, 1]) {
      ctx.beginPath();
      ctx.moveTo(x + dx + d * 34 * k, y);
      ctx.lineTo(x + dx + d * 12 * k, y - 17 * k);
      ctx.lineTo(x + dx + d * 12 * k, y + 17 * k);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  };
  ctx.imageSmoothingQuality = "high";
  i = Math.max(0, Math.min(tl.frames - 1, i));
  const m = moment(tl, i);
  const e = smooth(m.mix);
  if (m.logo >= 0) {
    if (e < 1) part(m.a, m.ap, 1);
    const im = s.card ? s.card() : s.sprite.image();
    if (im) {
      ctx.globalAlpha = e;
      if (s.card) ctx.drawImage(im, 0, 0, W, H);
      else {
        const sp = s.sprite;
        const f = Math.min(tl.outro_frames - 1, m.logo);
        ctx.drawImage(im, (f % sp.cols) * sp.w, Math.floor(f / sp.cols) * sp.h, sp.w, sp.h, 0, 0, W, H);
      }
      ctx.globalAlpha = 1;
    } else full = false;
  } else if (m.b < 0) part(m.a, m.ap, 1);
  else if (s.transition === "slide") {
    const dx = e * W;
    part(m.a, m.ap, 1, 1, -dx);
    part(m.b, m.bp, 1, 1, W - dx);
  } else if (s.transition === "dip") {
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, W, H);
    if (m.mix < 0.5) part(m.a, m.ap, Math.abs(1 - 2 * e));
    else part(m.b, m.bp, Math.abs(1 - 2 * e));
  } else {
    part(m.a, m.ap, 1, s.transition === "zoom" ? 1 + ZOOM_OUT * e : 1);
    part(m.b, m.bp, e);
  }
  for (const o of s.overlays) {
    if (i < o.start || i >= o.end) continue;
    const im = o.image();
    if (!im) {
      full = false;
      continue;
    }
    ctx.globalAlpha = Math.min(1, (i - o.start + 1) / o.fade, (o.end - i) / o.fade);
    if (o.side) {
      const g = tl.segments[0];
      const x = Math.round(dividerAt(g, i / Math.max(1, g.len + g.tail - 1), W));
      ctx.save();
      ctx.beginPath();
      if (o.side === "before") ctx.rect(0, 0, x, H);
      else ctx.rect(x, 0, W, H);
      ctx.clip();
      ctx.drawImage(im, 0, 0, W, H);
      ctx.restore();
    } else ctx.drawImage(im, 0, 0, W, H);
  }
  ctx.globalAlpha = 1;
  return full;
}

/** Asks for the pictures of frame i and of the next parts, so that they are there in time. */
export function lookAhead(s: SlideScene, i: number, frames = 75) {
  for (const g of s.timeline.segments)
    if (g.start <= i + frames && g.start + g.len + g.tail >= i) {
      s.photo(g.photo);
      if (g.from != null) s.photo(g.from);
    }
  for (const o of s.overlays) if (o.start <= i + frames && o.end >= i) o.image();
  if (s.timeline.outro_at != null && s.timeline.outro_at <= i + frames) (s.card ?? s.sprite.image)();
}

// ------------------------------------------------------------------ pictures: the ones near the moment shown, ready to draw

const KEEP = 60; // 100 photos with their texts, unpacked, would be more than a gigabyte
const pictures = new Map<string, { image: HTMLImageElement; ready: boolean }>();

/** The picture when it is there, else null (and `onReady` once it is). */
export function picture(url: string, onReady: () => void): HTMLImageElement | null {
  let p = pictures.get(url);
  if (p) {
    pictures.delete(url); // used now: it is the last one to go
    pictures.set(url, p);
  } else {
    const image = new Image();
    p = { image, ready: false };
    pictures.set(url, p);
    image.src = url;
    const me = p;
    image
      .decode()
      .then(() => {
        me.ready = true;
        onReady();
      })
      .catch(() => {
        window.setTimeout(() => {
          if (pictures.get(url) === me) pictures.delete(url); // asked again with the next draw
          onReady();
        }, 1500);
      });
    if (pictures.size > KEEP) pictures.delete(pictures.keys().next().value!);
  }
  return p.ready ? p.image : null;
}

const fetched = new Set<string>();
/** Brings all pictures of the video to this computer in the order they are shown, a few at a time. Returns "stop". */
export function bring(urls: string[]): () => void {
  let on = true;
  const todo = urls.filter((u) => !fetched.has(u));
  const next = async (): Promise<void> => {
    const u = on ? todo.shift() : undefined;
    if (!u) return;
    try {
      const r = await fetch(u);
      await r.blob();
      if (r.ok) fetched.add(u);
    } catch {
      /* asked again when it is shown */
    }
    return next();
  };
  void Promise.all([next(), next(), next()]);
  return () => {
    on = false;
  };
}
