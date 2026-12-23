// Step 2 of a video from photos (1.2.117, 1.2.118): watch it in a phone, say what kind of video it is, put the photos in
// order, make it shorter or longer. Nothing has to be set: what is here when the page opens can be shared as it is.
import { useEffect, useRef, useState } from "react";
import type { Job } from "../api";
import { useI18n } from "../i18n";
import { slideUrls, type SlideshowView } from "../slideshow";
import { Icon } from "./Icons";
import { BusinessDialog } from "./SlideDialogs";
import { Captions, Kinds, More, Picked, type Change } from "./SlideKinds";
import { ChoosePhotos, FromPhone, SaveText, type Note } from "./SlideParts";
import { SlidePlayer } from "./SlidePlayer";

export function SlideEdit({
  v,
  setV,
  drag,
  busy,
  captions,
  add,
  fromPhone,
  change,
  writeCaptions,
  remove,
  reload,
  note,
  undo,
  onNext,
}: {
  v: SlideshowView;
  setV: (v: SlideshowView) => void;
  drag: boolean;
  busy: boolean;
  captions?: Job;
  add: (f: File[]) => void;
  fromPhone: () => void;
  change: Change;
  writeCaptions: () => void;
  remove: (photo: string) => Promise<unknown>;
  reload: () => void;
  note: (n: Note) => void;
  undo: () => void;
  onNext: () => void;
}) {
  const { t, num } = useI18n();
  const [length, setLength] = useState<number | null>(null);
  const [held, setHeld] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [biz, setBiz] = useState(false);
  const total = length ?? v.length.total;
  const n = v.photos.length;
  const sent = useRef(v.length.total); // what the server was told last: two quick clicks count twice
  useEffect(() => {
    sent.current = v.length.total;
    setLength(null);
  }, [v]);

  const move = (pid: string, to: number) => {
    const ids = v.photos.map((p) => p.id).filter((x) => x !== pid);
    ids.splice(Math.max(0, Math.min(ids.length, to)), 0, pid);
    // at once; the server follows
    const at = new Map(v.photos.map((p, i) => [p.id, i]));
    const frames = Object.fromEntries(Object.entries(v.frames).map(([s, f]) => [s, { ...f, photos: ids.map((x) => f.photos[at.get(x)!]) }]));
    setV({ ...v, photos: ids.map((x) => v.photos[at.get(x)!]), frames });
    void change({ order: ids });
  };
  const setTo = (s: number) => {
    const x = Math.max(v.length.min, Math.min(v.length.max, Math.round(s * 2) / 2));
    setLength(x);
    if (x === sent.current) return;
    sent.current = x;
    void change({ length: x });
  };
  const limit = total >= v.length.max ? "slideshow.limit_max" : total <= v.length.min ? "slideshow.limit_min" : null;
  const sec = (x: number) => num(x, Number.isInteger(x) ? 0 : 1);
  const chosen = v.photos.findIndex((p) => p.id === picked);
  const known = !!(v.business.name || v.business.logo || v.business.phone);

  if (!n)
    return (
      <section className={`sl-choose${drag ? " drag" : ""}`}>
        {!busy && (
          <div className="sl-ways">
            <ChoosePhotos onFiles={add} label={t("slideshow.choose")} primary />
            <FromPhone onClick={fromPhone} big />
          </div>
        )}
        <p>{busy ? t("slideshow.soon") : t("slideshow.choose_hint", { max: num(v.limits.max_photos) })}</p>
      </section>
    );
  return (
    <>
      <div className="sl-cols">
        <div className="sl-left">
          <SlidePlayer v={v} length={total} auto />
        </div>

        <div className="sl-right">
          <Kinds v={v} change={change} />
          <section className="sl-length" aria-labelledby="sl-length-h">
            <h2 id="sl-length-h">{t("slideshow.length")}</h2>
            <p className="sl-seconds" data-testid="sl-length">{t("slideshow.seconds", { s: sec(total) })}</p>
            <input
              type="range"
              className="sl-range"
              min={v.length.min}
              max={v.length.max}
              step={0.5}
              value={total}
              aria-labelledby="sl-length-h"
              aria-valuetext={t("slideshow.seconds", { s: sec(total) })}
              data-testid="sl-length-range"
              onChange={(e) => setLength(Number(e.target.value))}
              onPointerUp={(e) => setTo(Number((e.target as HTMLInputElement).value))}
              onKeyUp={(e) => setTo(Number((e.target as HTMLInputElement).value))}
              onBlur={(e) => length != null && setTo(Number(e.target.value))}
            />
            <div className="sl-two">
              <button type="button" className="btn sl-btn" onClick={() => setTo(total - 2)} data-testid="sl-shorter">
                <Icon name="minus" size={22} /> {t("slideshow.shorter")}
              </button>
              <button type="button" className="btn sl-btn" onClick={() => setTo(total + 2)} data-testid="sl-longer">
                <Icon name="plus" size={22} /> {t("slideshow.longer")}
              </button>
            </div>
            {limit && <p className="sl-limit" role="status" data-testid="sl-limit">{t(limit)}</p>}
            {v.length.own && (
              <button type="button" className="btn sl-btn sl-auto" onClick={() => change({ length: null })} data-testid="sl-length-auto">
                {t("slideshow.length_auto", { s: num(v.length.auto) })}
              </button>
            )}
          </section>
          <section className="sl-about">
            <SaveText label={t("slideshow.subject")} hint={t("slideshow.subject_hint")} value={v.settings.subject} max={60} onSave={(x) => change({ subject: x })} testId="sl-subject" />
            <div className="sl-biz-row">
              {v.business.logo ? <img src={slideUrls.logo(v.business.logo)} alt="" /> : <Icon name="image" size={34} />}
              <div>
                <b dir="auto">{v.business.name || t("slideshow.biz_title")}</b>
                <p>{t(known ? "slideshow.biz_have" : "slideshow.biz_why")}</p>
              </div>
              <button type="button" className="btn sl-btn" onClick={() => setBiz(true)} data-testid="sl-biz-open">
                {t(known ? "slideshow.change" : "slideshow.biz_add")}
              </button>
            </div>
          </section>

          <section className={`sl-photos${drag ? " drag" : ""}`} aria-labelledby="sl-photos-h">
            <div className="sl-photos-head">
              <h2 id="sl-photos-h">{t("slideshow.photos", { n })}</h2>
              {n < v.limits.max_photos && (
                <div className="sl-ways">
                  <ChoosePhotos onFiles={add} label={t("slideshow.add_more")} busy={busy} />
                  <FromPhone onClick={fromPhone} />
                </div>
              )}
            </div>
            <p>{t("slideshow.order_hint")}</p>
            {v.kind.value === "steps" && v.photos.length <= v.many.best && <Captions job={captions} write={writeCaptions} />}
            {chosen >= 0 && <Picked key={picked} v={v} p={v.photos[chosen]} i={chosen} move={move} change={change} close={() => setPicked(null)} />}
            <ol className="ss-grid sl-grid">
              {v.photos.map((p, i) => (
                <li
                  key={p.id}
                  className={`${held === p.id ? "is-held" : ""}${picked === p.id ? " is-picked" : ""}`}
                  draggable
                  data-photo={p.id}
                  onDragStart={(e) => {
                    setHeld(p.id);
                    e.dataTransfer.effectAllowed = "move";
                    e.dataTransfer.setData("text/plain", p.id);
                  }}
                  onDragEnd={() => setHeld(null)}
                  onDragOver={(e) => held && e.preventDefault()}
                  onDrop={(e) => {
                    if (!held) return;
                    e.preventDefault();
                    e.stopPropagation();
                    move(held, i);
                    setHeld(null);
                  }}
                >
                  <button
                    type="button"
                    className="sl-thumb"
                    aria-pressed={picked === p.id}
                    onClick={() => setPicked(picked === p.id ? null : p.id)}
                    data-testid="sl-pick"
                  >
                    <img src={slideUrls.thumb(v.id, p.id)} alt="" draggable={false} loading={i > 12 ? "lazy" : undefined} />
                    <span className="sl-no" aria-hidden="true">{num(i + 1)}</span>
                    <span className="sr-only">{t("slideshow.pick_photo", { i: i + 1 })}</span>
                    {v.kind.value === "beforeafter" && (p.id === v.before || p.id === v.after) && (
                      <span className="sl-side">{t(p.id === v.before ? "slideshow.before" : "slideshow.after")}</span>
                    )}
                  </button>
                  {p.text && <p className="sl-own" dir="auto">{p.text}</p>}
                  {p.low && <p className="sl-low">{t("slideshow.low")}</p>}
                  {picked && picked !== p.id ? (
                    <div className="sl-card-btns">
                      <button type="button" className="btn sl-btn sl-del" onClick={() => move(picked, i)} data-testid="sl-here">
                        {t("slideshow.move_here")} <span className="sr-only">{t("slideshow.photo_n", { i: i + 1 })}</span>
                      </button>
                    </div>
                  ) : (
                    <div className="sl-card-btns">
                      <button type="button" className="btn sl-btn" disabled={i === 0} data-testid="sl-earlier" onClick={() => move(p.id, i - 1)}
                        aria-label={t("slideshow.earlier", { i: i + 1 })} title={t("slideshow.earlier", { i: i + 1 })}>
                        <Icon name="chevron-left" size={26} className="flip-rtl" />
                      </button>
                      <button type="button" className="btn sl-btn" disabled={i === n - 1} data-testid="sl-later" onClick={() => move(p.id, i + 1)}
                        aria-label={t("slideshow.later", { i: i + 1 })} title={t("slideshow.later", { i: i + 1 })}>
                        <Icon name="chevron-right" size={26} className="flip-rtl" />
                      </button>
                      <button
                        type="button"
                        className="btn sl-btn sl-del"
                        data-testid="sl-delete"
                        onClick={() =>
                          remove(p.id).then(
                            () => {
                              setPicked((x) => (x === p.id ? null : x));
                              note({ id: "removed", kind: "info", text: t("slideshow.removed"), action: { label: t("slideshow.bring_back"), run: undo } });
                            },
                            () => {},
                          )
                        }
                      >
                        {t("slideshow.delete")} <span className="sr-only">{t("slideshow.photo_n", { i: i + 1 })}</span>
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ol>
            {v.settings.order_mode !== "date" && (
              <button type="button" className="btn sl-btn sl-sort" onClick={() => change({ sort: "date" })} data-testid="sl-sort">
                <Icon name="calendar" size={20} /> {t("slideshow.sort_date")}
              </button>
            )}
          </section>
          <More v={v} change={change} />
        </div>
      </div>
      <div className="sl-foot">
        <button type="button" className="btn btn-primary sl-btn sl-main-btn" disabled={busy} onClick={onNext} data-testid="sl-next">
          {t("slideshow.next")} <Icon name="chevron-right" size={28} className="flip-rtl" />
        </button>
      </div>
      {biz && <BusinessDialog biz={v.business} onClose={() => setBiz(false)} onSaved={reload} />}
    </>
  );
}
