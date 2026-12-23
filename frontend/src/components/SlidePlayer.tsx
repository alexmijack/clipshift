// The live preview of a video from photos (1.2.117): a canvas, one big play button with a word on it, and a line to jump.
// 1.2.118: in the frame of a real phone, also with what Instagram, TikTok or YouTube put over it; the wide video on a screen.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fmtTime } from "../format";
import { useI18n } from "../i18n";
import { useMotion } from "../motion";
import { bring, drawFrame, FPS, lookAhead, moment, picture, timeline, type SlideScene, type SlideShape } from "../slideplay";
import { slideUrls, type SlideshowView } from "../slideshow";
import { Icon } from "./Icons";
import { PlatformIcon } from "./PlatformIcons";

type Skin = "plain" | "instagram" | "tiktok" | "shorts";
const SKINS: Skin[] = ["plain", "instagram", "tiktok", "shorts"];
const SKIN_NAME: Record<Exclude<Skin, "plain">, string> = { instagram: "Instagram", tiktok: "TikTok", shorts: "Shorts" };
const SIZE = { tall: [720, 1280], wide: [1280, 720] } as const;
const WAIT_MS = 2500; // a picture that is still on its way holds the video up this long at most

export function SlidePlayer({ v, length, auto = false }: { v: SlideshowView; length: number; auto?: boolean }) {
  const { t } = useI18n();
  const calm = useMotion() !== "full";
  const canvas = useRef<HTMLCanvasElement>(null);
  const frame = useRef(0);
  const [shown, setShown] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [skin, setSkin] = useState<Skin>("plain");
  const [wanted, setWanted] = useState<SlideShape>("tall");
  const [, redraw] = useState(0);
  const shape: SlideShape = v.shapes.includes(wanted) ? wanted : v.shapes[0];
  const fr = v.frames[shape]!;
  const n = v.photos.length;
  const { xfade } = v.settings;
  const end = v.timeline.end;
  const a = v.photos.findIndex((p) => p.id === v.before);
  const b = v.photos.findIndex((p) => p.id === v.after);
  const pair = v.kind.value === "beforeafter" && n > 1 && a >= 0 && b >= 0 && a !== b;
  const same = length === v.length.total && n === fr.photos.length;
  const tl = useMemo(
    () => (same ? v.timeline : timeline(n, length, end, xfade, pair ? [a, b] : null)),
    [same, v.timeline, n, length, end, xfade, pair, a, b],
  );
  const again = useCallback(() => redraw((x) => x + 1), []);

  // texts follow a length that is still being dragged, roughly; the exact places come with the answer
  const k = tl.frames / Math.max(1, v.timeline.frames);
  const moved = (f: number, o: { kind: string }) => (same || o.kind === "hook" ? f : Math.round(f * k));
  const photoUrl = (i: number) => slideUrls.view(v.id, v.photos[i].id, shape, fr.photos[i]?.sig ?? "");
  const scene: SlideScene = {
    timeline: tl,
    transition: v.settings.style,
    zooms: fr.photos.map((p) => p.zoom),
    photo: (i) => (v.photos[i] ? picture(photoUrl(i), again) : null),
    overlays: fr.overlays.map((o) => ({ ...o, start: moved(o.start, o), end: moved(o.end, o), image: () => picture(slideUrls.text(v.id, o.key), again) })),
    card: end === "card" && fr.card ? () => picture(slideUrls.card(v.id, shape, fr.card!), again) : null,
    sprite: { image: () => picture(slideUrls.outro(v.id, shape), again), ...fr.sprite },
  };
  const now = useRef(scene);
  now.current = scene;
  const draw = useCallback(() => {
    const c = canvas.current;
    const ctx = c?.getContext("2d", { alpha: false });
    if (!c || !ctx) return true;
    const full = drawFrame(ctx, now.current, Math.floor(frame.current));
    c.dataset.full = full ? "1" : "0"; // everything of this moment is there (the checks wait for it)
    c.dataset.at = String(Math.floor(frame.current));
    if (full) c.dataset.ready = "1";
    return full;
  }, []);

  useEffect(() => {
    frame.current = Math.min(frame.current, tl.frames - 1);
    draw();
    lookAhead(now.current, Math.floor(frame.current));
  }); // every change of the slideshow shows at once

  // all pictures come to this computer in the order they are shown, before they are needed
  const urls = [
    ...tl.segments.flatMap((s) => [photoUrl(s.photo), ...(s.from != null ? [photoUrl(s.from)] : [])]),
    ...fr.overlays.map((o) => slideUrls.text(v.id, o.key)),
  ].join("\n");
  useEffect(() => {
    const stop = { run: () => {} };
    const tm = window.setTimeout(() => (stop.run = bring(urls.split("\n"))), 400);
    return () => {
      window.clearTimeout(tm);
      stop.run();
    };
  }, [urls]);

  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    let tick = 0;
    let raf = 0;
    let held = 0;
    const step = (at: number) => {
      const dt = Math.min(250, at - last);
      last = at;
      const before = frame.current;
      frame.current += (dt / 1000) * FPS;
      if (frame.current >= now.current.timeline.frames) {
        frame.current = 0;
        setPlaying(false);
        setShown(0);
        draw();
        return;
      }
      if (draw()) held = 0;
      else if ((held += dt) < WAIT_MS) frame.current = before; // wait for the picture instead of showing an empty one
      if (++tick % 6 === 0) {
        setShown(Math.floor(frame.current));
        lookAhead(now.current, Math.floor(frame.current));
      }
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [playing, draw]);

  // the first photos are there: it plays by itself once (not for somebody who asked for less motion)
  const first = n > 0 && picture(photoUrl(tl.segments[0]?.photo ?? 0), again) != null;
  const began = useRef(false);
  useEffect(() => {
    if (began.current || !auto || !first || calm) return;
    began.current = true;
    setPlaying(true);
  }, [auto, first, calm]);

  const seek = (f: number) => {
    frame.current = f;
    setShown(f);
    draw();
  };
  const which = n ? (tl.segments[moment(tl, shown).a]?.photo ?? 0) + 1 : 0;
  const tall = shape === "tall";
  const who = v.business.instagram ? `@${v.business.instagram}` : v.business.name || t("slideshow.skin_you");
  return (
    <div className="sl-player">
      {v.shapes.length > 1 && (
        <div className="sl-seg" role="group" aria-label={t("slideshow.format")}>
          {v.shapes.map((x) => (
            <button key={x} type="button" aria-pressed={shape === x} onClick={() => setWanted(x)} data-testid={`sl-shape-${x}`}>
              {t(`slideshow.shape_${x}`)}
            </button>
          ))}
        </div>
      )}
      <div className={tall ? "sl-phone" : "sl-tv"}>
        <button type="button" className="sl-screen" onClick={() => setPlaying((p) => !p)} aria-label={playing ? t("slideshow.stop") : t("slideshow.watch")}>
          <canvas key={shape} ref={canvas} width={SIZE[shape][0]} height={SIZE[shape][1]} data-testid="sl-canvas" data-ready="0" data-frames={tl.frames} />
          {tall && skin !== "plain" && <SkinLayer skin={skin} who={who} text={v.words.title} />}
          {!playing && (
            <span className="sl-bigplay" aria-hidden="true">
              <Icon name="play" size={44} />
            </span>
          )}
        </button>
        {!tall && (
          <p className="sl-tv-title" dir="auto">
            <PlatformIcon p="youtube" size={26} /> {v.words.title}
          </p>
        )}
      </div>
      <input
        type="range"
        className="sl-range sl-seek"
        min={0}
        max={Math.max(0, tl.frames - 1)}
        step={1}
        value={Math.min(shown, tl.frames - 1)}
        aria-label={t("slideshow.seek")}
        aria-valuetext={t("slideshow.photo_of", { i: which, total: n })}
        data-testid="sl-seek"
        onChange={(e) => {
          setPlaying(false);
          seek(Number(e.target.value));
        }}
      />
      <div className="sl-controls">
        <button type="button" className="btn sl-btn" onClick={() => setPlaying((p) => !p)} data-testid="sl-play">
          <Icon name={playing ? "pause" : "play"} size={22} /> {playing ? t("slideshow.stop") : t("slideshow.watch")}
        </button>
        <span className="sl-time">
          {fmtTime(Math.floor(shown / FPS))} / {fmtTime(Math.round(tl.total))}
        </span>
      </div>
      {tall && (
        <div className="sl-skins">
          <p id="sl-skins-h">{t("slideshow.skin")}</p>
          <div className="sl-seg" role="group" aria-labelledby="sl-skins-h">
            {SKINS.map((x) => (
              <button key={x} type="button" aria-pressed={skin === x} onClick={() => setSkin(x)} data-testid={`sl-skin-${x}`}>
                {x === "plain" ? t("slideshow.skin_plain") : SKIN_NAME[x]}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

const S = (d: string, fill = false) => (
  <svg viewBox="0 0 24 24" fill={fill ? "currentColor" : "none"} stroke="currentColor" strokeWidth={fill ? 0 : 2} strokeLinecap="round" strokeLinejoin="round">
    <path d={d} />
  </svg>
);
const HEART = "M12 20.5S3 15 3 8.8A4.8 4.8 0 0 1 12 6.4a4.8 4.8 0 0 1 9 2.4C21 15 12 20.5 12 20.5z";
const TALK = "M21 11.5a8.4 8.4 0 0 1-12.4 7.4L3 20.5l1.6-5.2A8.4 8.4 0 1 1 21 11.5z";
const SEND = "M21.5 3 10.5 14M21.5 3l-7 18.5-4-7.5-7.5-4z";
const UP = "M7 11v9H3.5v-9zm0 0 4.5-8c1.7 0 2.6 1.2 2.2 2.8L13 9h6a2 2 0 0 1 2 2.4l-1.4 7A2 2 0 0 1 17.6 20H7";
const DOWN = "M17 13V4h3.5v9zm0 0-4.5 8c-1.7 0-2.6-1.2-2.2-2.8L11 15H5a2 2 0 0 1-2-2.4l1.4-7A2 2 0 0 1 6.4 4H17";
const SHARE = "M14 4.5 21.5 11 14 17.5v-4c-5 0-8.5 1.5-11 5.5.6-6 4.5-10 11-10.5z";
const SAVE = "M6 3h12v18l-6-4.5L6 21z";

/** What the app shows over the video: its buttons at the right, the name and the text at the bottom (only to see that nothing is hidden). */
function SkinLayer({ skin, who, text }: { skin: Exclude<Skin, "plain">; who: string; text: string }) {
  const icons = { instagram: [S(HEART), S(TALK), S(SEND)], tiktok: [S(HEART, true), S(TALK, true), S(SAVE, true), S(SHARE, true)], shorts: [S(UP), S(DOWN), S(TALK), S(SHARE)] }[skin];
  return (
    <span className={`sl-skin sl-skin-${skin}`} aria-hidden="true" data-testid="sl-skin-layer">
      <span className="sl-skin-side">
        {skin === "tiktok" && <span className="sl-skin-face">{who.replace(/^@/, "").slice(0, 1).toUpperCase()}</span>}
        {icons.map((x, i) => (
          <span key={i}>{x}</span>
        ))}
        <span className="sl-skin-disc">
          <Icon name="music" size={16} />
        </span>
      </span>
      <span className="sl-skin-text">
        <span className="sl-skin-who">
          {skin !== "tiktok" && <span className="sl-skin-face">{who.replace(/^@/, "").slice(0, 1).toUpperCase()}</span>}
          <b dir="auto">{who}</b>
        </span>
        <span className="sl-skin-cap" dir="auto">{text}</span>
      </span>
    </span>
  );
}
