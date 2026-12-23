// Step 3 of a video from photos (1.2.117, 1.2.118): the title and one button. YouTube and Facebook go by themselves;
// Instagram and TikTok are shared from the phone (there the user picks the music), or from this computer.
import { useCallback, useEffect, useState } from "react";
import { api, type Job } from "../api";
import { useI18n } from "../i18n";
import { useMeta } from "../meta";
import { TARGET_NAME, type Social, type Target } from "../multipost";
import { shareApi, type Batch, type LeftOut, type ShareBody, type SharePlan } from "../share";
import { whyText } from "../services";
import { SLIDE_CID, slideshowApi, slideUrls, type SlideChange, type SlideshowView } from "../slideshow";
import { useToast } from "../toast";
import { ConnectDialog } from "./Accounts";
import { Icon } from "./Icons";
import { PlatformIcon } from "./PlatformIcons";
import { problemText } from "./PublishAll";
import { TikTokLine } from "./OwnKeys";
import { ShareSheet, whereText } from "./ShareSheet";
import type { PhoneLink } from "./SlideDialogs";
import { SaveText, type Note } from "./SlideParts";
import { SlidePlayer } from "./SlidePlayer";
import { Modal, ProgressBar } from "./ui";

const live = (j?: { status: string } | null) => j?.status === "queued" || j?.status === "running";

/** Where each video goes by itself: the upright one to YouTube and Facebook, a wide one next to it only to YouTube. */
function shareBody(v: SlideshowView, where: Target[] = ["youtube", "facebook"]): ShareBody {
  const both = v.shapes.length > 1;
  return {
    clips: v.shapes.map((s) => SLIDE_CID[s]),
    platforms: [],
    per_clip: Object.fromEntries(v.shapes.map((s) => [SLIDE_CID[s], { platforms: where.filter((p) => p === "youtube" || !both || s === "tall") }])),
    everywhere: true,
    overflow: "tomorrow",
    undo_s: 0,
  };
}

export function SlideShare({
  v,
  show,
  change,
  oops,
  phone,
  words,
  video,
}: {
  v: SlideshowView;
  show: (ask: () => Promise<SlideshowView>) => Promise<SlideshowView>;
  change: (b: SlideChange) => Promise<unknown>;
  note: (n: Note) => void;
  oops: (again?: () => void) => void;
  phone: PhoneLink;
  words?: Job;
  video?: Job;
}) {
  const { t, num, lang } = useI18n();
  const toast = useToast();
  const meta = useMeta();
  const [stopped, setStopped] = useState(false);
  const [asked, setAsked] = useState<number | null>(null); // the export this page started (until the job list knows it)
  const [plan, setPlan] = useState<SharePlan | null>(null);
  const [result, setResult] = useState(false);
  const [sending, setSending] = useState(false);
  const [left, setLeft] = useState<Partial<Record<Target, LeftOut>>>({});
  const [already, setAlready] = useState<SharePlan["rows"][number]["already"]>([]);
  const [where, setWhere] = useState<Target[]>(["youtube", "facebook"]);
  const [byHand, setByHand] = useState(false);
  // 1.2.119: Instagram / TikTok that could go by themselves with the user's own key (without music)
  const [selfToo, setSelfToo] = useState<Target[]>([]);
  const [connect, setConnect] = useState<Target | null>(null);

  const fresh = !!v.export?.fresh;
  const making = live(video) || (asked != null && !fresh && (video?.created ?? 0) < asked && !stopped);
  const looking = live(words);
  const failed = !fresh && !making && video?.status === "error";

  // the video itself starts without being asked (the texts too: pages/Slideshow.tsx)
  const make = useCallback(() => {
    setStopped(false);
    slideshowApi
      .export(v.id)
      .then((j) => setAsked(j.created))
      .catch(() => oops(make));
  }, [v.id, oops]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (fresh || making || stopped || failed) return;
    const tm = window.setTimeout(make, 500);
    return () => window.clearTimeout(tm);
  }, [fresh, making, stopped, failed, make]);

  const pct = video?.status === "running" && video.stage === "slideshow_rendering" && video.progress != null ? Math.round(video.progress * 100) : null;

  const [batch, setBatch] = useState<Batch | null>(null);
  const reload = useCallback(() => void show(() => slideshowApi.get(v.id)).catch(() => {}), [show, v.id]);
  // the result follows the uploads
  useEffect(() => {
    if (!result) return;
    const look = () => {
      reload();
      shareApi.board(v.id).then((b) => setBatch(b.batch ?? null), () => {}); // one that stopped before it began is only known here
    };
    const tm = window.setInterval(look, 2000);
    return () => window.clearInterval(tm);
  }, [result, reload, v.id]);

  const ask = () =>
    shareApi
      .plan(v.id, shareBody(v))
      .then(async (p) => {
        // only what goes by itself: without a connected Facebook Page there is nothing to do by hand here
        const hand = p.rows.some((r) => r.platforms.some((x) => x.platform === "facebook" && x.by_hand));
        const to: Target[] = hand ? ["youtube"] : ["youtube", "facebook"];
        // sent to the phone = Instagram / TikTok are posted from the phone by the person: never also by themselves (double post)
        const self = v.shapes.includes("tall") && !v.phone_sent ? (["reels", "tiktok"] as Target[]).filter((x) => p.platforms[x].service || (p.platforms[x].connected && p.platforms[x].mode === "api" && x === "reels")) : [];
        setWhere(to);
        if (hand || self.length) p = await shareApi.plan(v.id, shareBody(v, [...to, ...self]));
        setSelfToo(self.filter((x) => p.rows.some((r) => r.platforms.some((y) => y.platform === x))));
        setLeft(leftOf(p));
        setAlready(p.rows.flatMap((r) => r.already ?? []));
        if (p.count) setPlan(p);
        else setResult(true);
      })
      .catch(() => oops(ask));
  const publish = (to: Target[] = where) => {
    setPlan(null);
    setWhere(to);
    setResult(true);
    setSending(true);
    shareApi
      .publish(v.id, { ...shareBody(v, to), consent: to.includes("tiktok") })
      .then((r) => setLeft(leftOf(r.plan)))
      .then(reload)
      .catch(() => {
        setResult(false);
        oops(ask);
      })
      .finally(() => setSending(false));
  };
  const withMusic = () => {
    const rest = (plan?.rows ?? []).some((r) => r.platforms.some((x) => where.includes(x.platform)));
    setSelfToo([]);
    if (rest) publish();
    else {
      setPlan(null);
      setResult(true);
    }
    phone.start("video");
  };
  const going = [...new Set((plan?.rows ?? []).flatMap((r) => r.platforms.map((p) => p.platform)))].map((p) => TARGET_NAME[p]);
  const titles = v.words.titles.includes(v.words.title) ? v.words.titles : [v.words.title, ...v.words.titles];
  const shape = v.shapes[0];

  const save = (open: boolean) =>
    (open ? slideshowApi.openFolder(v.id) : slideshowApi.save(v.id))
      .then((r) => toast({ kind: "ok", text: t("slideshow.saved"), hint: r.folder }))
      .catch(() => oops());
  const own = (body: SlideChange["own"]) => change({ own: body });

  return (
    <>
      <div className="sl-cols">
        <div className="sl-left">
          <SlidePlayer v={v} length={v.length.total} />
        </div>
        <div className="sl-right">
          <section aria-labelledby="sl-titles-h">
            <h2 id="sl-titles-h">{t("slideshow.titles")}</h2>
            {looking && (
              <p className="sl-wait" role="status" data-testid="sl-looking">
                <span className="spinner" />{" "}
                {words?.stage === "slideshow_model"
                  ? t("slideshow.looking_model", { p: num(Math.round((words.progress ?? 0) * 100)) })
                  : t("slideshow.looking")}
              </p>
            )}
            <div className="sl-cards" role="radiogroup" aria-labelledby="sl-titles-h">
              {titles.map((x) => (
                <button key={x} type="button" role="radio" aria-checked={x === v.words.title} className="sl-card" dir="auto" data-testid="sl-title" onClick={() => change({ pick: x })}>
                  <span className="sl-dot" aria-hidden="true" /> <span>{x}</span>
                </button>
              ))}
            </div>
            <button
              type="button"
              className="btn sl-btn"
              disabled={looking}
              data-testid="sl-other"
              onClick={() => show(() => slideshowApi.words(v.id, true).then((r) => r.view)).catch(() => oops())}
            >
              <Icon name="refresh" size={20} /> {t("slideshow.other_titles")}
            </button>
          </section>

          <p className="sl-music-line" data-testid="sl-music-line">
            <Icon name="music" size={24} /> {t("slideshow.music_line")}
          </p>

          <details className="sl-more" data-testid="sl-share-more">
            <summary>{t("slideshow.more")}</summary>
            <SaveText label={t("slideshow.own_title")} value={v.words.title} max={100} onSave={(x) => own({ title: x })} />
            <SaveText label={t("slideshow.description")} value={v.words.description} max={2000} rows={4} onSave={(x) => own({ description: x })} testId="sl-description" />
            <SaveText label={t("slideshow.hashtags")} value={v.words.hashtags.join(" ")} max={300} onSave={(x) => own({ hashtags: x.split(/[\s,]+/).filter(Boolean) })} />
            <SaveText label={t("slideshow.tags")} value={v.words.tags.join(", ")} max={480} onSave={(x) => own({ tags: x.split(",").map((y) => y.trim()).filter(Boolean) })} />
            <fieldset className="sl-field">
              <legend>{t("slideshow.cover")}</legend>
              <div className={`sl-covers is-${shape}`}>
                {v.photos.map((p, i) => (
                  <button key={p.id} type="button" aria-pressed={i === v.words.cover} aria-label={t("slideshow.photo_n", { i: i + 1 })} onClick={() => change({ cover: p.id })}>
                    <img src={slideUrls.view(v.id, p.id, shape, v.frames[shape]?.photos[i]?.sig ?? "")} alt="" loading="lazy" />
                  </button>
                ))}
              </div>
            </fieldset>
            <div className="sl-two">
              <button type="button" className="btn sl-btn" disabled={!fresh} onClick={() => save(false)} data-testid="sl-save">
                <Icon name="download" size={20} /> {t("slideshow.save")}
              </button>
              {meta?.is_local !== false && (
                <button type="button" className="btn sl-btn" disabled={!fresh} onClick={() => save(true)}>
                  <Icon name="file" size={20} /> {t("slideshow.open_folder")}
                </button>
              )}
            </div>
          </details>
        </div>
      </div>

      <div className="sl-foot">
        {making ? (
          <div className="sl-making" role="status">
            <p data-testid="sl-making">
              {video?.stage === "slideshow_looking" ? t("slideshow.looking") : pct != null ? t("slideshow.making_pct", { p: num(pct) }) : t("slideshow.making")}
            </p>
            <ProgressBar value={pct != null ? pct / 100 : null} label={t("slideshow.making")} />
            <button
              type="button"
              className="btn sl-btn"
              data-testid="sl-cancel"
              onClick={() => {
                setStopped(true);
                if (video && live(video)) api.cancelJob(video.id).catch(() => {});
              }}
            >
              {t("slideshow.cancel")}
            </button>
          </div>
        ) : !fresh && (stopped || failed) ? (
          <>
            {failed && <p className="sl-limit" role="status">{t("slideshow.make_failed")}</p>}
            <button type="button" className="btn btn-primary sl-btn sl-main-btn" onClick={make} data-testid="sl-make">
              <Icon name="film" size={26} /> {t("slideshow.make")}
            </button>
          </>
        ) : (
          <button type="button" className="btn btn-primary sl-btn sl-main-btn" disabled={!fresh} onClick={ask} data-testid="sl-share">
            <Icon name="upload" size={28} /> {t("slideshow.share")}
          </button>
        )}
      </div>

      {plan && selfToo.length > 0 && (
        <Modal title={t("slideshow.music_ask")} onClose={() => setPlan(null)}>
          <div className="sl-ask sl-choice" data-testid="sl-ask">
            <button type="button" className="sl-card" onClick={withMusic} data-testid="sl-music-own">
              <Icon name="music" size={34} />
              <span>
                <b>{t("slideshow.music_own")}</b>
                <span>{t("slideshow.music_own_d")}</span>
              </span>
            </button>
            <button type="button" className="sl-card" onClick={() => publish([...where, ...selfToo])} data-testid="sl-music-none">
              <Icon name="upload" size={34} />
              <span>
                <b>{t("slideshow.music_none")}</b>
                <span>{t("slideshow.music_none_d", { where: whereText(going, lang) })}</span>
              </span>
            </button>
            {selfToo.includes("tiktok") && <TikTokLine />}
            <button type="button" className="btn sl-btn" onClick={() => setPlan(null)} data-testid="sl-no">
              {t("slideshow.ask_no")}
            </button>
          </div>
        </Modal>
      )}
      {plan && !selfToo.length && (
        <Modal title={t("slideshow.ask_title")} onClose={() => setPlan(null)}>
          <div className="sl-ask" data-testid="sl-ask">
            <p>{t("slideshow.ask", { where: whereText(going, lang) })}</p>
            {v.shapes.includes("tall") && <p>{t("slideshow.ask_phone")}</p>}
            <div className="sl-ask-btns">
              <button type="button" className="btn sl-btn" onClick={() => setPlan(null)} data-testid="sl-no">
                {t("slideshow.ask_no")}
              </button>
              <button type="button" className="btn btn-primary sl-btn sl-main-btn" data-testid="sl-yes" onClick={() => publish()}>
                {t("slideshow.ask_yes")}
              </button>
            </div>
          </div>
        </Modal>
      )}
      {result && !phone.shown && !byHand && !connect && (
        <Result
          v={v}
          where={where}
          left={left}
          batch={batch}
          already={already}
          sending={sending}
          onClose={() => setResult(false)}
          onConnect={setConnect}
          onAgain={() => publish()}
          onPhone={() => phone.start("video")}
          onHere={() => setByHand(true)}
        />
      )}
      {connect && (
        <ConnectDialog
          p={connect}
          onClose={() => {
            setConnect(null);
            setResult(false);
          }}
        />
      )}
      {byHand && (
        <ShareSheet
          pid={v.id}
          clipIds={[SLIDE_CID.tall]}
          everywhere
          calm
          only={["reels", "tiktok"]}
          byHand={["reels", "tiktok"]}
          onClose={() => {
            setByHand(false);
            reload();
          }}
        />
      )}
    </>
  );
}

function leftOf(p: SharePlan): Partial<Record<Target, LeftOut>> {
  return Object.assign({}, ...p.rows.map((r) => r.left ?? {}));
}

/** One line per place: what is live, what is on its way, and the two that are shared from the phone. */
function Result({
  v,
  where: sentTo,
  left,
  batch,
  already,
  sending,
  onClose,
  onConnect,
  onAgain,
  onPhone,
  onHere,
}: {
  v: SlideshowView;
  /** where this video was sent by itself */
  where: Target[];
  left: Partial<Record<Target, LeftOut>>;
  batch: Batch | null;
  already: SharePlan["rows"][number]["already"];
  sending: boolean;
  onClose: () => void;
  onConnect: (p: Target) => void;
  onAgain: () => void;
  onPhone: () => void;
  onHere: () => void;
}) {
  const { t, lang, num } = useI18n();
  const states = v.shapes.map((s) => v.share?.[s]).filter((x) => !!x);
  const row = (p: Target) => {
    const where = whereText([TARGET_NAME[p]], lang);
    const name = TARGET_NAME[p];
    const mine = states.flatMap((s) => s.shared.filter((x) => x.platform === p));
    const out = mine.length ? mine : already.filter((x) => x.platform === p); // a video of the same photos is out already
    const bad = states.flatMap((s) => s.failed.filter((x) => x.platform === p));
    const busy = states.some((s) => s.busy.includes(p));
    const wait = states.flatMap((s) => s.waits.filter((x) => x.platform === p))[0];
    const later = states.flatMap((s) => s.planned.filter((x) => x.platform === p && !x.by_hand))[0];
    const tried = (batch?.rows ?? []).filter((r) => r.platforms?.includes(p));
    const why = tried.map((r) => r.left?.[p]).find((x) => !!x) ?? left[p]; // also one that stopped before it began
    const note = states.flatMap((s) => (s.notes ?? []).filter((x) => x.platform === p))[0]; // 1.2.119: the user's own key couldn't do it
    if (note && !out.length && !bad.length) return { kind: "hand", text: t("slideshow.res_hand", { name }), more: whyText(t, note.code, note.service, p as Social) };
    if (busy || (sending && !out.length)) {
      const pct = states.find((s) => s.busy.includes(p))?.progress;
      return { kind: "busy", text: pct != null ? t("slideshow.res_busy_pct", { name, p: num(Math.round(pct * 100)) }) : t("slideshow.res_busy", { name }) };
    }
    if (bad.length) return { kind: "failed", text: t("slideshow.res_failed", { name }), more: [bad[0].message, bad[0].hint].filter(Boolean).join(" ") };
    if (out.length) return { kind: "out", text: t("slideshow.res_out", { where }), urls: out.map((x) => x.url).filter((x): x is string => !!x) };
    if (wait) return { kind: "wait", text: t("slideshow.res_busy", { name }), more: wait.message ?? "" };
    if (later) return { kind: "wait", text: t("slideshow.res_later", { name }) };
    if (why?.code === "not_connected") return { kind: "off", text: t("slideshow.res_off", { name }) };
    if (why) return { kind: "failed", text: t("slideshow.res_failed", { name }), more: why.code === "failed" ? [why.message, why.hint].filter(Boolean).join(" ") : problemText({ platform: p, code: why.code, fix: null, params: why.params ?? {} }, t) };
    if (tried.length) return { kind: "wait", text: t("slideshow.res_busy", { name }) };
    return { kind: "off", text: t("slideshow.res_off", { name }) };
  };
  const yt = row("youtube");
  const fb = row("facebook");
  const sent = !!v.phone_sent;
  const shared = (p: Target) => states.some((s) => s.shared.some((x) => x.platform === p));
  const line = (p: Target, r: ReturnType<typeof row>) => (
    <li key={p} data-testid={`sl-res-${p}`} data-kind={r.kind}>
      <PlatformIcon p={p} size={32} />
      <div>
        <p>
          <b>{r.text}</b>
        </p>
        {"more" in r && r.more && <p dir="auto">{r.more}</p>}
      </div>
      {r.kind === "out" ? <Icon name="check" size={28} /> : r.kind === "busy" || r.kind === "wait" ? <span className="spinner" aria-hidden="true" /> : null}
      {"urls" in r &&
        r.urls?.map((u, i) => (
          <a key={u} className="btn sl-btn" href={u} target="_blank" rel="noreferrer">
            {t("slideshow.see")} {r.urls!.length > 1 ? num(i + 1) : ""}
          </a>
        ))}
      {r.kind === "failed" && (
        <button type="button" className="btn sl-btn" onClick={onAgain}>
          {t("slideshow.try_again")}
        </button>
      )}
      {r.kind === "off" && (
        <button type="button" className="btn sl-btn" onClick={() => onConnect(p)}>
          {t("slideshow.connect", { name: TARGET_NAME[p] })}
        </button>
      )}
    </li>
  );
  const tall = v.shapes.includes("tall");
  const self = (["reels", "tiktok"] as Target[]).filter((p) => sentTo.includes(p)).map((p) => [p, row(p)] as const);
  const phoneToo = tall && !(self.length === 2 && self.every(([, r]) => ["out", "busy", "wait"].includes(r.kind)));
  return (
    <Modal title={t("slideshow.res_title")} onClose={onClose}>
      <div className="sl-ask" data-testid="sl-result" data-share-result>
        <ul className="sl-res">
          {line("youtube", yt)}
          {fb.kind !== "off" && line("facebook", fb)}
          {tall &&
            (["reels", "tiktok"] as Target[]).map((p) =>
              self.some(([x, r]) => x === p && r.kind !== "off" && !(sent && r.kind === "hand")) ? (
                line(p, self.find(([x]) => x === p)![1])
              ) : shared(p) || sent ? (
                <li key={p} data-testid={`sl-res-${p}`} data-kind={shared(p) ? "out" : "phone"}>
                  <PlatformIcon p={p} size={32} />
                  <div>
                    <p>
                      <b>{shared(p) ? t("slideshow.res_out", { where: whereText([TARGET_NAME[p]], lang) }) : t("slideshow.res_phone", { name: TARGET_NAME[p] })}</b>
                    </p>
                  </div>
                  <Icon name={shared(p) ? "check" : "phone"} size={28} />
                </li>
              ) : null,
            )}
        </ul>
        {phoneToo && (
          <section className="sl-hand" aria-labelledby="sl-hand-h">
            <h3 id="sl-hand-h">{t(sent ? "slideshow.hand_again" : "slideshow.hand_title")}</h3>
            <p>{t("slideshow.music_line")}</p>
            <div className="sl-ask-btns">
              <button type="button" className="btn sl-btn" onClick={onHere} data-testid="sl-here-share">
                {t("slideshow.from_here")}
              </button>
              <button type="button" className={`btn sl-btn${sent ? "" : " btn-primary sl-main-btn"}`} onClick={onPhone} data-testid="sl-to-phone">
                <Icon name="phone" size={24} /> {t("slideshow.to_phone")}
              </button>
            </div>
          </section>
        )}
        <button type="button" className={`btn sl-btn${phoneToo && !sent ? "" : " btn-primary"}`} onClick={onClose} data-testid="sl-res-done">
          {t("slideshow.res_done")}
        </button>
      </div>
    </Modal>
  );
}
