// Parts of step 2 of a video from photos (1.2.118): the kind of video, the words for the steps, the photo that was
// tapped, and "Other settings".
import { useEffect, useRef } from "react";
import type { Job } from "../api";
import { useI18n } from "../i18n";
import type { SlideTransition } from "../slideplay";
import { KINDS, slideUrls, type SlideChange, type SlideFormat, type SlideKind, type SlidePhoto, type SlideshowView } from "../slideshow";
import { Icon } from "./Icons";
import { SaveText, Switch } from "./SlideParts";
import { ProgressBar } from "./ui";

export type Change = (b: SlideChange) => Promise<unknown>;

/** What kind of video: five pictures made of the user's own photos. The one that fits is on already. */
export function Kinds({ v, change }: { v: SlideshowView; change: Change }) {
  const { t } = useI18n();
  const url = (p?: SlidePhoto) => (p ? slideUrls.thumb(v.id, p.id) : "");
  const first = v.photos[0];
  const before = v.photos.find((p) => p.id === v.before) ?? first;
  const after = v.photos.find((p) => p.id === v.after) ?? v.photos[v.photos.length - 1];
  const mid = v.photos[Math.floor(v.photos.length / 2)];
  const face: Record<SlideKind, SlidePhoto | undefined> = { steps: first, beforeafter: before, progress: mid, product: after, memory: v.photos[1] ?? first };
  return (
    <section aria-labelledby="sl-kinds-h">
      <h2 id="sl-kinds-h">{t("slideshow.kind")}</h2>
      <div className="sl-kinds" role="radiogroup" aria-labelledby="sl-kinds-h">
        {KINDS.map((k) => (
          <button
            key={k}
            type="button"
            role="radio"
            aria-checked={v.kind.value === k}
            className="sl-kind"
            onClick={() => v.kind.value !== k && change({ kind: k })}
            data-testid={`sl-kind-${k}`}
          >
            <span className={`sl-kind-pic sl-kind-${k}`} aria-hidden="true">
              <img src={url(face[k])} alt="" />
              {k === "beforeafter" && <img src={url(after)} alt="" className="sl-kind-after" />}
              {(k === "steps" || k === "progress") && <span className="sl-kind-tag">{t(`slideshow.kind_${k}_tag`)}</span>}
            </span>
            <span className="sl-kind-name">
              <b>{t(`slideshow.kind_${k}`)}</b>
              <span>{t(`slideshow.kind_${k}_hint`)}</span>
              {v.kind.suggested === k && <span className="sl-tip">{t("slideshow.tip")}</span>}
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}

/** "Write the words for me": a few words on every step, by looking at the photos. */
export function Captions({ job, write }: { job?: Job; write: () => void }) {
  const { t, num } = useI18n();
  const live = job?.status === "queued" || job?.status === "running";
  return (
    <div className="sl-captions">
      <p>{t("slideshow.cap_hint")}</p>
      {live ? (
        <div role="status" data-testid="sl-cap-busy">
          <p>{t("slideshow.cap_busy", { p: num(Math.round((job?.progress ?? 0) * 100)) })}</p>
          <ProgressBar value={job?.progress ?? null} label={t("slideshow.cap_write")} />
        </div>
      ) : (
        <button type="button" className="btn sl-btn" onClick={write} data-testid="sl-cap-write">
          <Icon name="sparkles" size={22} /> {t("slideshow.cap_write")}
        </button>
      )}
    </div>
  );
}

/** A photo was tapped: move it far, put words on it, show all of it. */
export function Picked({ v, p, i, move, change, close }: { v: SlideshowView; p: SlidePhoto; i: number; move: (id: string, to: number) => void; change: Change; close: () => void }) {
  const { t } = useI18n();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.scrollIntoView({ block: "nearest" });
  }, []);
  const last = v.photos.length - 1;
  return (
    <div className="sl-picked" ref={box} data-testid="sl-picked">
      <div className="sl-picked-head">
        <img src={slideUrls.thumb(v.id, p.id)} alt="" />
        <p>
          <b>{t("slideshow.photo_n", { i: i + 1 })}</b>
          <span>{t("slideshow.picked_hint")}</span>
        </p>
        <button type="button" className="btn sl-btn" onClick={close} data-testid="sl-picked-done">
          {t("slideshow.ok")}
        </button>
      </div>
      <div className="sl-two">
        <button type="button" className="btn sl-btn" disabled={i === 0} onClick={() => move(p.id, 0)} data-testid="sl-first">
          {t("slideshow.to_start")}
        </button>
        <button type="button" className="btn sl-btn" disabled={i === last} onClick={() => move(p.id, last)} data-testid="sl-last">
          {t("slideshow.to_end")}
        </button>
        {v.kind.value === "beforeafter" && (
          <>
            <button type="button" className="btn sl-btn" aria-pressed={v.before === p.id} onClick={() => change({ before: p.id })} data-testid="sl-before">
              {t("slideshow.is_before")}
            </button>
            <button type="button" className="btn sl-btn" aria-pressed={v.after === p.id} onClick={() => change({ after: p.id })} data-testid="sl-after">
              {t("slideshow.is_after")}
            </button>
          </>
        )}
      </div>
      <SaveText value={p.text} max={v.limits.text_max} label={t("slideshow.text_label")} onSave={(x) => change({ texts: { [p.id]: x } })} testId="sl-text" />
      <Switch on={p.whole} set={(x) => change({ whole: { [p.id]: x } })} name={t("slideshow.whole")} hint={t("slideshow.whole_hint")} testId="sl-whole" />
    </div>
  );
}

/** "Other settings": nobody needs them, so they are folded away. */
export function More({ v, change }: { v: SlideshowView; change: Change }) {
  const { t } = useI18n();
  const looks: (SlideTransition | null)[] = [null, ...v.transitions];
  return (
    <details className="sl-more" data-testid="sl-more">
      <summary>{t("slideshow.more")}</summary>
      <fieldset className="sl-field">
        <legend>{t("slideshow.format")}</legend>
        <div className="sl-cards">
          {(["tall", "wide", "both"] as SlideFormat[]).map((f) => (
            <button key={f} type="button" className="sl-card" aria-pressed={v.settings.format === f} onClick={() => change({ format: f })} data-testid={`sl-format-${f}`}>
              <span className="sl-format-pic" aria-hidden="true">
                {f !== "wide" && <i className="is-tall" />}
                {f !== "tall" && <i className="is-wide" />}
              </span>
              <span>
                <b>{t(`slideshow.format_${f}`)}</b>
                <span>{t(`slideshow.format_${f}_hint`)}</span>
              </span>
            </button>
          ))}
        </div>
      </fieldset>
      <fieldset className="sl-field">
        <legend>{t("slideshow.transition")}</legend>
        <div className="sl-looks">
          {looks.map((x) => (
            <button key={x ?? "auto"} type="button" className="sl-look" aria-pressed={v.settings.transition === x} onClick={() => change({ transition: x })} data-testid={`sl-look-${x ?? "auto"}`}>
              <LookDemo kind={x ?? v.settings.style} v={v} />
              <b>{t(`slideshow.tr_${x ?? "auto"}`)}</b>
            </button>
          ))}
        </div>
      </fieldset>
      <Switch on={v.settings.hook} set={(x) => change({ hook: x })} name={t("slideshow.hook")} hint={t("slideshow.hook_hint")} testId="sl-hook">
        {v.settings.hook && <SaveText value={v.hook_text} max={v.limits.hook_max} label={t("slideshow.hook_label")} onSave={(x) => change({ hook_text: x })} testId="sl-hook-text" />}
      </Switch>
      {v.timeline.end === "card" ? (
        <p data-testid="sl-outro-card">{t("slideshow.outro_card")}</p>
      ) : (
        <Switch on={v.settings.outro} set={(x) => change({ outro: x })} name={t("slideshow.outro")} hint={t("slideshow.outro_hint")} testId="sl-outro" />
      )}
    </details>
  );
}

/** How a change between two photos looks: two of the user's own photos, again and again. */
function LookDemo({ kind, v }: { kind: SlideTransition; v: SlideshowView }) {
  const a = v.photos[0];
  const b = v.photos[1] ?? a;
  return (
    <span className={`sl-demo sl-demo-${kind}`} aria-hidden="true">
      <img src={slideUrls.thumb(v.id, b.id)} alt="" className="sl-demo-b" />
      <img src={slideUrls.thumb(v.id, a.id)} alt="" className="sl-demo-a" />
    </span>
  );
}
