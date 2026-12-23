// The questions of a video from photos (1.2.118): the phone (a big QR code), "take out the double and blurred photos?",
// "all of them or the best 20?", and the business (name, logo, phone), filled in once.
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api";
import { useI18n } from "../i18n";
import { slideshowApi, slideUrls, uploadLogo, type SlideBusiness, type SlidePhone, type SlideshowView } from "../slideshow";
import { Icon } from "./Icons";
import { SaveText, Switch } from "./SlideParts";
import { Modal } from "./ui";

// ------------------------------------------------------------------ the phone

export interface PhoneLink {
  what: "photos" | "video" | null;
  /** the window is open (the link itself goes on when somebody closes it too early) */
  shown: boolean;
  state: SlidePhone | null;
  error: "no_network" | "other" | null;
  /** seconds since the code is on the screen */
  since: number;
  start: (what: "photos" | "video") => void;
  close: () => void;
}

/** The link to the phone and how far it is. `onPhotos`: new ones are here; `onEnd`: the phone says it was the last one. */
export function usePhone(pid: string, onPhotos: () => void, onEnd: (s: SlidePhone) => void): PhoneLink {
  const [what, setWhat] = useState<"photos" | "video" | null>(null);
  const [shown, setShown] = useState(false);
  const [state, setState] = useState<SlidePhone | null>(null);
  const [error, setError] = useState<PhoneLink["error"]>(null);
  const [since, setSince] = useState(0);
  const cb = useRef({ onPhotos, onEnd });
  cb.current = { onPhotos, onEnd };
  const start = useCallback(
    (w: "photos" | "video") => {
      setWhat(w);
      setShown(true);
      setState(null);
      setError(null);
      setSince(0);
      slideshowApi
        .phone(pid, w)
        .then(setState)
        .catch((e) => setError(e instanceof ApiError && e.code === "no_network" ? "no_network" : "other"));
    },
    [pid],
  );
  const url = state?.url;
  const live = !!state?.open;
  useEffect(() => {
    if (!live || !what) return;
    let on = true;
    let got = 0;
    let over = false; // the phone may send more later: the same link goes on for that phone
    const from = Date.now();
    const tm = window.setInterval(() => {
      slideshowApi
        .phoneState(pid)
        .then((s) => {
          if (!on) return;
          if (s.url && s.url !== url) return; // another window asked for a new one
          setState(s);
          setSince((Date.now() - from) / 1000);
          if ((s.received ?? 0) !== got) {
            got = s.received ?? 0;
            cb.current.onPhotos();
          }
          if (what === "photos" && !!s.finished !== over) {
            over = !!s.finished;
            if (over) {
              setShown(false);
              cb.current.onEnd(s);
            }
          }
        })
        .catch(() => {});
    }, 1000);
    return () => {
      on = false;
      window.clearInterval(tm);
    };
  }, [pid, what, live, url]);
  const seen = !!state?.seen;
  const close = useCallback(() => {
    setShown(false);
    if (!seen) {
      setWhat(null);
      slideshowApi.phoneStop(pid).catch(() => {}); // nobody scanned it: the code is worth nothing any more
    }
  }, [pid, seen]);
  return { what, shown, state, error, since, start, close };
}

export function PhoneDialog({ link }: { link: PhoneLink }) {
  const { t, num } = useI18n();
  if (!link.shown || !link.what) return null;
  const { state: s, what } = link;
  const photos = what === "photos";
  const again = () => link.start(what);
  const step = !s ? null : s.saved ? "saved" : (s.received ?? 0) > 0 ? "coming" : s.seen ? "seen" : null;
  return (
    <Modal title={t(photos ? "slideshow.ph_title" : "slideshow.ph_title_video")} onClose={link.close}>
      <div className="sl-ask sl-phone-ask" data-testid="sl-phone">
        {link.error ? (
          <div data-testid={`sl-phone-${link.error}`} className="sl-ask">
            <p>
              <b>{t(link.error === "no_network" ? "slideshow.ph_no_net" : "slideshow.try_again_text")}</b>
            </p>
            {link.error === "no_network" && <p>{t(photos ? "slideshow.ph_no_net_photos" : "slideshow.ph_no_net_video")}</p>}
            <button type="button" className="btn btn-primary sl-btn" onClick={again}>
              {t("slideshow.try_again")}
            </button>
          </div>
        ) : !s ? (
          <p className="sl-wait">
            <span className="spinner" /> {t("common.loading")}
          </p>
        ) : !s.open ? (
          <>
            <p>{t("slideshow.ph_over")}</p>
            <button type="button" className="btn btn-primary sl-btn" onClick={again} data-testid="sl-phone-new">
              {t("slideshow.ph_new")}
            </button>
          </>
        ) : step ? (
          <div className="sl-phone-state" role="status" data-testid={`sl-phone-${step}`}>
            <span className="sl-phone-ok" aria-hidden="true">
              {step === "coming" ? <span className="spinner" /> : <Icon name={step === "saved" ? "check" : "phone"} size={44} />}
            </span>
            <p>
              <b>
                {step === "saved"
                  ? t("slideshow.ph_saved")
                  : step === "coming"
                    ? t("slideshow.ph_coming", { i: num(s.received ?? 0), total: num(Math.max(s.expected ?? 0, s.received ?? 0)) })
                    : t("slideshow.ph_seen")}
              </b>
            </p>
            <p>{t(step === "saved" ? "slideshow.ph_saved_text" : photos ? "slideshow.ph_seen_photos" : "slideshow.ph_seen_video")}</p>
            {step === "saved" && (
              <button type="button" className="btn btn-primary sl-btn" onClick={link.close} data-testid="sl-phone-ok">
                {t("slideshow.ok")}
              </button>
            )}
          </div>
        ) : (
          <>
            <ol className="sl-phone-how">
              <li>{t("slideshow.ph_1")}</li>
              <li>{t("slideshow.ph_2")}</li>
              <li>{t(photos ? "slideshow.ph_3_photos" : "slideshow.ph_3_video")}</li>
            </ol>
            <svg className="sl-qr" viewBox={`0 0 ${s.qr!.size} ${s.qr!.size}`} role="img" aria-label={t("slideshow.ph_code")} data-url={s.url} data-testid="sl-qr" shapeRendering="crispEdges">
              <rect width="100%" height="100%" fill="var(--phone-white)" />
              <path d={s.qr!.path} fill="var(--phone-black)" />
            </svg>
            <p>{t("slideshow.ph_private")}</p>
            {link.since > 40 && (
              <div className="sl-phone-help" role="status" data-testid="sl-phone-help">
                <b>{t("slideshow.ph_help")}</b>
                <ul>
                  <li>{t("slideshow.ph_help_wifi")}</li>
                  <li>{t("slideshow.ph_help_allow")}</li>
                  <li>{t("slideshow.ph_help_cable")}</li>
                </ul>
              </div>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ one question about the photos

export function TidyDialog({ v, answer, busy }: { v: SlideshowView; answer: (yes: boolean) => void; busy: boolean }) {
  const { t } = useI18n();
  const { similar, blurry, dark } = v.tidy;
  const bad = [...similar, ...blurry, ...dark];
  const why = (id: string) => t(similar.includes(id) ? "slideshow.tidy_similar" : blurry.includes(id) ? "slideshow.tidy_blurry" : "slideshow.tidy_dark");
  const what = similar.length && blurry.length + dark.length ? "both" : similar.length ? "similar" : "blurry";
  return (
    <Modal title={t("slideshow.tidy_title")} onClose={() => answer(false)}>
      <div className="sl-ask" data-testid="sl-tidy">
        <p>{t(`slideshow.tidy_${what}_q`, { n: bad.length })}</p>
        <ul className="sl-bad">
          {v.photos
            .filter((p) => bad.includes(p.id))
            .map((p) => (
              <li key={p.id}>
                <img src={slideUrls.thumb(v.id, p.id)} alt="" />
                <span>{why(p.id)}</span>
              </li>
            ))}
        </ul>
        <p>{t("slideshow.tidy_back")}</p>
        <div className="sl-ask-btns">
          <button type="button" className="btn sl-btn" disabled={busy} onClick={() => answer(false)} data-testid="sl-tidy-no">
            {t("slideshow.tidy_no")}
          </button>
          <button type="button" className="btn btn-primary sl-btn sl-main-btn" disabled={busy} onClick={() => answer(true)} data-testid="sl-tidy-yes">
            {t("slideshow.tidy_yes")}
          </button>
        </div>
      </div>
    </Modal>
  );
}

/** Not a window: it comes when we know what the photos show, and nobody has to answer it (all of them are in). */
export function ManyQuestion({ v, answer, busy }: { v: SlideshowView; answer: (how: "all" | "best") => void; busy: boolean }) {
  const { t, num } = useI18n();
  return (
    <section className="sl-question" aria-labelledby="sl-many-h" data-testid="sl-many">
      <h2 id="sl-many-h">{t("slideshow.many_title", { n: num(v.photos.length) })}</h2>
      <div className="sl-cards">
        {(["all", "best"] as const).map((how) => (
          <button key={how} type="button" className="sl-card" disabled={busy} onClick={() => answer(how)} data-testid={`sl-many-${how}`} data-tip={v.many.advice === how ? "1" : "0"}>
            <span>
              <b>{t(`slideshow.many_${how}`, { n: num(v.many.best) })}</b>
              <span>{t(`slideshow.many_${how}_hint`)}</span>
              {v.many.advice === how && <span className="sl-tip">{t("slideshow.tip")}</span>}
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ the business

export function BusinessDialog({ biz, onClose, onSaved }: { biz: SlideBusiness; onClose: () => void; onSaved: () => void }) {
  const { t } = useI18n();
  const [b, setB] = useState(biz);
  const [bad, setBad] = useState(false);
  const [busy, setBusy] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  // what is being typed counts too when the window is closed: the last field saves itself when it loses the focus
  const last = useRef<Promise<unknown>>(Promise.resolve());
  const save = (body: Partial<SlideBusiness>) => {
    setB((x) => ({ ...x, ...body }));
    last.current = last.current.then(() => slideshowApi.business(body)).then(setB, () => {});
    return last.current;
  };
  const done = () => void last.current.then(onSaved).then(onClose);
  const pick = async (f?: File) => {
    if (!f) return;
    setBusy(true);
    setBad(false);
    try {
      const sent = last.current.then(() => uploadLogo(f)).then(setB); // after the fields: an older answer never hides the logo
      last.current = sent.catch(() => {});
      await sent;
    } catch {
      setBad(true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={t("slideshow.biz_title")} onClose={done}>
      <div className="sl-ask sl-biz" data-testid="sl-biz">
        <p>{t("slideshow.biz_text")}</p>
        <SaveText label={t("slideshow.biz_name")} value={b.name} max={40} onSave={(name) => save({ name })} />
        <div className="sl-biz-logo">
          {b.logo ? <img src={slideUrls.logo(b.logo)} alt={t("slideshow.biz_logo")} /> : <Icon name="image" size={40} />}
          <button type="button" className="btn sl-btn" disabled={busy} onClick={() => file.current?.click()}>
            {busy && <span className="spinner" />} {t(b.logo ? "slideshow.biz_logo_other" : "slideshow.biz_logo_pick")}
          </button>
          {b.logo && (
            <button type="button" className="btn sl-btn" onClick={() => save({ logo: null })}>
              {t("slideshow.delete")}
            </button>
          )}
          <input
            ref={file}
            type="file"
            accept="image/*,.heic"
            hidden
            data-testid="sl-logo-file"
            onChange={(e) => {
              void pick(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </div>
        {bad && (
          <p className="sl-limit" role="status">
            {t("slideshow.biz_logo_bad")}
          </p>
        )}
        <SaveText label={t("slideshow.biz_phone")} value={b.phone} max={24} onSave={(phone) => save({ phone })} />
        <SaveText label={t("slideshow.biz_instagram")} value={b.instagram ? `@${b.instagram}` : ""} max={60} onSave={(instagram) => save({ instagram })} />
        <SaveText label={t("slideshow.biz_city")} value={b.city} max={30} onSave={(city) => save({ city })} />
        <Switch on={b.mark} set={(mark) => save({ mark })} name={t("slideshow.biz_mark")} hint={t("slideshow.biz_mark_hint")} />
        <Switch on={b.card} set={(card) => save({ card })} name={t("slideshow.biz_card")} hint={t("slideshow.biz_card_hint")} />
        <div className="sl-ask-btns">
          <button type="button" className="btn btn-primary sl-btn sl-main-btn" onClick={done} data-testid="sl-biz-done">
            {t("slideshow.biz_done")}
          </button>
        </div>
      </div>
    </Modal>
  );
}
