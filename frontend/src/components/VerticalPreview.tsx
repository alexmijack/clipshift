import { useEffect, useMemo, useRef, type RefObject } from "react";
import { urls, type BrandPreset, type Candidate, type ClipOptions, type Facecam, type Word } from "../api";
import { captionAt, groupWords, joinerFor, upper } from "../captions";
import { coverRect, gfxPillPath, gfxStateAt, OUT_W, SPLIT_TOP as OUT_SPLIT, splitRects, toMain, zoomRect, zoomsAt, type GfxPlanView, type PreviewFx, type Rect } from "../previewMath";
import { motion } from "../motion";
import { ASS_EM, ASS_WEIGHT, EXPORT } from "../exportLook";

// Canvas size (9:16). The picture is cut and zoomed with previewMath.ts = what the renderer
// does (backend/sharkyclips/clips.py at 1080x1920); captions / hook / brand are drawn on top.
const W = 360;
const H = 640;
const S = W / OUT_W; // scale from the 1080-wide render to this canvas
const SPLIT_TOP = OUT_SPLIT * S;

interface Props {
  video: RefObject<HTMLVideoElement | null>;
  clip: Candidate | null;
  /** the clip's (edited) start / end */
  range?: { start: number; end: number } | null;
  options: ClipOptions;
  facecam: Facecam | null;
  words: Word[];
  lang: string | null;
  hookText: string;
  /** smart zoom + meme shake / punch from the render plan (null: none) */
  fx?: PreviewFx | null;
  brand?: BrandPreset | null;
  /** 1.2.93: where the renderer puts the text (clips.render_geometry, safe zone included); null: the layout defaults */
  text?: TextGeo | null;
  /** 1.2.93: the headline banner (replaces the hook for the whole clip), "" = none */
  banner?: string;
  /** 1.2.109: the question at the end: its text, and from which moment of the recording it shows */
  question?: { text: string; from: number | null } | null;
  /** 1.2.93: source-time bleeps: the renderer's "#@!" icon is drawn while one plays */
  bleeps?: [number, number][] | null;
}

/** 1.2.93: the renderer's text geometry on the 1080x1920 canvas (studio.live_view "text"). */
export interface TextGeo {
  layout: string;
  cap_x: number;
  cap_y: number;
  hook_y: number;
  banner_y: number;
  question_y?: number;
  scale: number;
  margin_l: number;
  margin_r: number;
}

export function resolveLayout(layout: ClipOptions["layout"], facecam: Facecam | null) {
  if (layout === "auto") return facecam ? "split" : "fit";
  if (layout === "split" && !facecam) return "fit";
  return layout;
}

function blit(ctx: CanvasRenderingContext2D, v: CanvasImageSource, r: Rect, dx: number, dy: number, dw: number, dh: number) {
  if (r[2] > 0 && r[3] > 0) ctx.drawImage(v, r[0], r[1], r[2], r[3], dx, dy, dw, dh);
}

const paths = new Map<string, Path2D>();
function path2d(d: string): Path2D {
  let p = paths.get(d);
  if (!p) paths.set(d, (p = new Path2D(d)));
  return p;
}

/** Draw the graphic on screen at main time tm (graphics.ass_lines does the same per frame).
 * reduced: the OS / app asks for less motion: a plain fade, no slide or pop. Returns a short
 * description of what is drawn (the preview check reads it), "" for nothing. */
function drawGfx(ctx: CanvasRenderingContext2D, gp: GfxPlanView, tm: number, reduced: boolean): string {
  for (const g of gp.items) {
    const st = gfxStateAt(g, tm, gp.style, gp.simple || reduced, gp.fps);
    if (!st || st.alpha <= 0) continue;
    const b = g.box;
    ctx.save();
    ctx.translate(b.x * S, (b.y + st.dy) * S);
    ctx.scale(st.scale * S, st.scale * S);
    ctx.translate(-b.w / 2, -b.h / 2);
    ctx.globalAlpha = st.alpha * gp.bg_alpha;
    ctx.fillStyle = gp.colors.bg;
    ctx.fill(path2d(gfxPillPath(b.w, b.h, b.r)));
    ctx.globalAlpha = st.alpha;
    if (g.icon && b.icon) {
      ctx.save();
      ctx.translate(b.icon_x, (b.h - b.icon) / 2);
      ctx.scale(b.icon / 100, b.icon / 100);
      for (const layer of gp.icons[g.icon] ?? []) {
        ctx.fillStyle = layer.tone === "fg" ? gp.colors.fg : gp.colors.bg;
        ctx.fill(path2d(layer.d));
      }
      ctx.restore();
    }
    ctx.fillStyle = gp.colors.ink;
    ctx.font = `bold ${b.font}px Arial, "Helvetica Neue", sans-serif`;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.direction = "ltr";
    ctx.fillText(st.text, b.text_x, b.h / 2);
    ctx.restore();
    return JSON.stringify({ kind: g.kind, text: st.text, alpha: st.alpha, scale: st.scale, dy: st.dy, x: b.x, y: b.y });
  }
  return "";
}

export default function VerticalPreview({ video, clip, range, options, facecam, words, lang, hookText, fx, brand, text, banner = "", question = null, bleeps }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const tiny = useMemo(() => {
    const c = document.createElement("canvas");
    c.width = 27;
    c.height = 48;
    return c;
  }, []);
  const groups = useMemo(
    () => (options.subtitles === "none" ? [] : groupWords(words, options.subtitles, lang)),
    [words, options.subtitles, lang],
  );
  const logo = useMemo(() => {
    if (!brand?.logo) return null;
    const img = new Image();
    img.src = urls.brandLogo(brand.id, brand.rev);
    return img;
  }, [brand?.id, brand?.logo, brand?.rev]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const cv = canvas.current;
    const v = video.current;
    if (!cv || !v) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = W * dpr;
    cv.height = H * dpr;
    const ctx = cv.getContext("2d")!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const layout = resolveLayout(options.layout, facecam);
    const start = range?.start ?? clip?.start ?? 0;
    const end = range?.end ?? clip?.end ?? 0;
    const prim = brand?.caption_color || EXPORT.caption;
    const high = brand?.caption_highlight || EXPORT.highlight;
    const outline = brand?.caption_outline || EXPORT.outline;
    const fontFam = `${brand?.caption_font ? `"${brand.caption_font}", ` : ""}Arial, "Noto Sans Arabic", "Microsoft YaHei", sans-serif`;
    let raf = 0;

    const draw = () => {
      ctx.fillStyle = EXPORT.canvas;
      ctx.fillRect(0, 0, W, H);
      const vw = v.videoWidth;
      const vh = v.videoHeight;
      const t = v.currentTime;
      const inClip = !!clip && t >= start - 0.05 && t <= end + 0.05;
      // zoom factors, all from scratch for this frame (nothing carries over between frames or clips)
      const z = zoomsAt(t, inClip ? fx ?? null : null);
      if (v.readyState >= 2 && vw && vh) {
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = "high";
        ctx.save();
        if (z.shake.z > 1.0001) {
          // meme shake / punch: the renderer zooms the whole picture (not the captions)
          const k = z.shake.z;
          const left = (0.5 - 0.5 / k + z.shake.dx) * W;
          const top = (0.5 - 0.5 / k + z.shake.dy) * H;
          ctx.setTransform(dpr * k, 0, 0, dpr * k, -left * dpr * k, -top * dpr * k);
        }
        const whole: Rect = [0, 0, vw, vh];
        if (layout === "crop") {
          blit(ctx, v, zoomRect(coverRect(whole, W, H), z.full), 0, 0, W, H);
        } else if (layout === "fit") {
          const tc = tiny.getContext("2d")!;
          blit(tc, v, coverRect(whole, tiny.width, tiny.height), 0, 0, tiny.width, tiny.height);
          ctx.drawImage(tiny, 0, 0, W, H);
          ctx.fillStyle = EXPORT.fitDim;
          ctx.fillRect(0, 0, W, H);
          const scale = Math.min(W / vw, H / vh);
          const dw = vw * scale;
          const dh = vh * scale;
          blit(ctx, v, zoomRect(whole, z.full), (W - dw) / 2, (H - dh) / 2, dw, dh);
        } else if (facecam) {
          // the renderer's exact crops (clips.split_rects): the cam rect is scaled to the panel,
          // the gameplay rect center-cropped to it, then each zoomed around its focus point
          const { cam, game } = splitRects(vw, vh, facecam);
          const bottomH = H - SPLIT_TOP;
          blit(ctx, v, zoomRect(cam, z.cam, 0.45), 0, 0, W, SPLIT_TOP);
          blit(ctx, v, zoomRect(coverRect(game, W, bottomH), z.scene), 0, SPLIT_TOP, W, bottomH);
        }
        ctx.restore();
      }

      if (inClip && clip) {
        // captions
        const cap = options.subtitles === "none" ? null : captionAt(groups, t, end);
        if (cap) {
          const capY = text ? text.cap_y * S : layout === "split" ? SPLIT_TOP : 1390 * S;
          const capX = text ? text.cap_x * S : W / 2;
          const st = options.subtitles;
          const bold = st === "bold";
          const loud = st === "pop" || st === "neon"; // 1.2.78 styles drawn in capitals
          const fs = text?.scale ?? 1; // clips.ass_for sz(): every size times the safe zone's scale
          const size =
            (bold ? 86 : st === "pop" ? 104 : st === "neon" ? 84 : st === "boxed" ? 78 : st === "typewriter" ? 66 : st === "clean" ? 62 : 56) * S * fs;
          ctx.font = `${options.subtitles === "minimal" ? 500 : ASS_WEIGHT} ${size * ASS_EM}px ${fontFam}`;
          ctx.textBaseline = "middle";
          ctx.direction = lang === "ar" ? "rtl" : "ltr";
          ctx.textAlign = "center";
          const shown = st === "typewriter" ? cap.words.slice(0, cap.active + 1) : cap.words; // words appear as spoken
          const texts = shown.map((w) => (bold || loud ? upper(w, lang) : w));
          const joiner = joinerFor(lang);
          const full = texts.join(joiner);
          const fw = ctx.measureText(full).width;
          if (st === "boxed") {
            const padX = 18 * S * 1.4;
            const padY = 18 * S;
            ctx.fillStyle = high;
            ctx.fillRect(capX - fw / 2 - padX, capY - size / 2 - padY, fw + padX * 2, size + padY * 2);
            ctx.fillStyle = EXPORT.hookText;
            ctx.fillText(full, capX, capY);
          } else if (st === "neon") {
            ctx.save();
            ctx.shadowColor = high;
            ctx.shadowBlur = 16;
            ctx.lineWidth = 4 * S * 2;
            ctx.strokeStyle = high;
            ctx.strokeText(full, capX, capY);
            ctx.restore();
            ctx.fillStyle = prim;
            ctx.fillText(full, capX, capY);
          } else if (options.subtitles === "clean") {
            ctx.fillStyle = EXPORT.cleanBox;
            const padX = 14 * S * 1.4;
            const padY = 14 * S;
            ctx.beginPath();
            ctx.roundRect(capX - fw / 2 - padX, capY - size / 2 - padY, fw + padX * 2, size + padY * 2, 6);
            ctx.fill();
            ctx.fillStyle = prim;
            ctx.fillText(full, capX, capY);
          } else if (bold && lang !== "ar") {
            // word by word so the spoken word can be highlighted
            ctx.textAlign = "left";
            let x = capX - fw / 2;
            ctx.lineJoin = "round";
            ctx.lineWidth = 7 * S * 2 * fs;
            const redBleep = options.bleep_visual !== false;
            texts.forEach((w, i) => {
              const piece = i < texts.length - 1 ? w + joiner : w;
              ctx.strokeStyle = outline;
              ctx.strokeText(w, x, capY);
              ctx.fillStyle = redBleep && cap.bleeped[i] ? EXPORT.bleepRed : i === cap.active ? high : prim;
              ctx.fillText(w, x, capY);
              x += ctx.measureText(piece).width;
            });
          } else {
            const thick = bold || st === "pop" || st === "typewriter";
            ctx.lineJoin = "round";
            ctx.lineWidth = (thick ? 7 : 2) * S * 2 * fs;
            ctx.strokeStyle = thick ? outline : EXPORT.thinOutline;
            ctx.strokeText(full, capX, capY);
            ctx.fillStyle = prim;
            ctx.fillText(full, capX, capY);
          }
        }
        // hook
        // (a seamless loop shows it for the last moment too: it is already there when the clip starts over)
        if (banner) {
          // 1.2.93 headline banner (clips.ass_for "banner" style): the whole clip, top-aligned at banner_y,
          // the brand kit's highlight colour as the box, navy ink, 62 px, box padding 20
          const by = (text ? text.banner_y : layout === "split" ? 768 - 66 : layout === "fit" ? 330 : 120) * S;
          const bx = text ? text.cap_x * S : W / 2;
          const size = 62 * S * (text?.scale ?? 1);
          const pad = 20 * S;
          ctx.font = `${ASS_WEIGHT} ${size * ASS_EM}px ${fontFam}`;
          ctx.direction = lang === "ar" ? "rtl" : "ltr";
          ctx.textAlign = "center";
          ctx.textBaseline = "top";
          const bw = ctx.measureText(banner).width;
          ctx.fillStyle = brand?.caption_highlight || EXPORT.highlight;
          ctx.fillRect(bx - bw / 2 - pad, by - pad / 2, bw + pad * 2, size * 1.18 + pad);
          ctx.fillStyle = EXPORT.hookText;
          ctx.fillText(banner, bx, by + size * 0.09);
        }
        // the hook text at the start, and 1.2.109 the question at the end (question.py: never both at once)
        const box = (words: string, y: number) => {
          const hookY = y * S;
          const hookX = text ? text.cap_x * S : W / 2;
          const hs = text?.scale ?? 1;
          const size = 64 * S * hs;
          ctx.font = `${ASS_WEIGHT} ${size * ASS_EM}px ${fontFam}`;
          ctx.direction = /[\u0600-\u06ff]/.test(words) ? "rtl" : "ltr";
          ctx.textAlign = "center";
          ctx.textBaseline = "top";
          // wrap to max width (the hook style's margins: geo.margin_l / margin_r + 20, box border 22)
          // (libass wraps a \pos line at the frame minus the margins; the box border doesn't count)
          const maxW = W - ((text?.margin_l ?? 70) + (text?.margin_r ?? 70) + 40) * S;
          const lines: string[] = [];
          let line = "";
          for (const word of words.split(/\s+/)) {
            const test = line ? `${line} ${word}` : word;
            if (ctx.measureText(test).width > maxW && line) {
              lines.push(line);
              line = word;
            } else line = test;
          }
          if (line) lines.push(line);
          const lh = size * 1.18;
          const pad = 22 * S * hs;
          ctx.fillStyle = EXPORT.hookBox;
          lines.forEach((l, i) => {
            const lw = ctx.measureText(l).width;
            ctx.fillRect(hookX - lw / 2 - pad, hookY + i * lh - pad / 2, lw + pad * 2, lh + pad);
          });
          ctx.fillStyle = EXPORT.hookText;
          lines.forEach((l, i) => ctx.fillText(l, hookX, hookY + i * lh + (lh - size) / 2));
        };
        const asks = !!question?.text && question.from !== null && t >= question.from && t <= end;
        if (asks) box(question!.text, text?.question_y ?? text?.hook_y ?? 120);
        else if (!banner && options.hook && hookText && (t - start < 3.2 || (options.loop && !question?.text && t <= end && end - t < 0.8)))
          box(hookText, text ? text.hook_y : layout === "fit" ? 330 : 120);
      }

      // 1.2.93: the renderer's bleep icon ("#@!" in a red box) while a bleep plays
      if (inClip && bleeps?.length && options.bleep_icon !== false && options.bleep_visual !== false) {
        const on = bleeps.some(([a, b]) => b - a >= 0.05 && t >= a && t < Math.max(b, a + 0.35));
        if (on) {
          const sc = text?.scale ?? 1;
          const ix = (OUT_W - 120 * sc) * S;
          const iy = (layout === "split" ? (text ? text.cap_y : 768) - 150 * sc : 260 * sc) * S;
          const size = 46 * sc * S; // the "bleepicon" style at rest (\fscx100): Fontsize 46, box border 12
          ctx.font = `${ASS_WEIGHT} ${size * ASS_EM}px Arial, sans-serif`;
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.direction = "ltr";
          const iw = ctx.measureText("#@!").width;
          const pad = 12 * sc * S;
          ctx.fillStyle = EXPORT.bleepRed;
          ctx.fillRect(ix - iw / 2 - pad, iy - size / 2 - pad, iw + pad * 2, size + pad * 2);
          ctx.fillStyle = EXPORT.caption;
          ctx.fillText("#@!", ix, iy);
        }
        cv.dataset.bleep = on ? "1" : "";
      }

      // 1.2.58 animated graphics: the server's placed items, the renderer's per-frame look
      const gp = fx?.gfx;
      const tmain = inClip && gp && fx ? toMain(t, fx.keep) : null;
      let shown = "";
      if (gp && tmain != null) shown = drawGfx(ctx, gp, tmain, motion() !== "full");
      cv.dataset.gfx = shown;

      // brand kit: logo watermark + @handle (same placement as the renderer)
      if (brand) {
        const m = 40 * S;
        const right = brand.logo_pos === "tr" || brand.logo_pos === "br";
        const top = brand.logo_pos === "tl" || brand.logo_pos === "tr";
        let lh = 0;
        if (logo && logo.complete && logo.naturalWidth) {
          const lw = (W * brand.logo_size) / 100;
          lh = (lw * logo.naturalHeight) / logo.naturalWidth;
          ctx.globalAlpha = brand.logo_opacity;
          ctx.drawImage(logo, right ? W - lw - m : m, top ? m : H - lh - m, lw, lh);
          ctx.globalAlpha = 1;
        }
        if (brand.handle && brand.show_handle) {
          ctx.font = `${ASS_WEIGHT} ${38 * S * ASS_EM}px ${fontFam}`;
          ctx.textAlign = right ? "right" : "left";
          ctx.textBaseline = top ? "top" : "bottom";
          ctx.direction = "ltr";
          const y = top ? m + lh + (lh ? 10 * S : 0) : H - m - lh - (lh ? 10 * S : 0);
          ctx.lineWidth = 3 * S * 2;
          ctx.strokeStyle = EXPORT.thinOutline;
          ctx.strokeText(`@${brand.handle}`, right ? W - m : m, y);
          ctx.fillStyle = EXPORT.handle;
          ctx.fillText(`@${brand.handle}`, right ? W - m : m, y);
        }
      }
    };

    const loop = () => {
      draw();
      if (!v.paused && !v.ended) raf = requestAnimationFrame(loop);
    };
    const kick = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(loop);
    };
    const events = ["play", "seeked", "loadeddata", "timeupdate", "pause"];
    events.forEach((e) => v.addEventListener(e, kick));
    logo?.addEventListener("load", kick);
    kick();
    return () => {
      cancelAnimationFrame(raf);
      events.forEach((e) => v.removeEventListener(e, kick));
      logo?.removeEventListener("load", kick);
    };
  }, [video, clip, range?.start, range?.end, options, facecam, groups, lang, hookText, tiny, fx, brand, logo, text, banner, question?.text, question?.from, bleeps]); // eslint-disable-line react-hooks/exhaustive-deps

  return <canvas ref={canvas} width={W} height={H} aria-hidden="true" />;
}
