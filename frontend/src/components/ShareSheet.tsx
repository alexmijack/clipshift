// 1.2.79 (phase D10) one calm share screen, the same in Easy and Pro, for one clip or many:
// big preview on the left; on the right the title (in your style, editable), platform tiles you tap
// on / off, what will be posted on each platform, and ONE Share button that says what happens.
// Everything else (texts, when, the rest over YouTube's daily uploads, TikTok's own questions,
// caption words, title language) lives behind "More options". Share waits 10 seconds on the server
// (Undo stops it before anything is sent), then the sheet shows a simple result per platform.
// docs/phase-d10.md has the decisions.
import { plainError } from "../plainerror";
import "../sharesheet.css";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, urls } from "../api";
import { fmtTime } from "../format";
import { UI_LANGUAGES, useI18n } from "../i18n";
import { publishApi, TARGET_NAME, type HandoffPlatform, type PublishView, type Social, type Target, type TikTokSettings } from "../multipost";
import { assistApi } from "../assist";
import { longApi, type LongView } from "../long";
import { useSpell } from "./LongVideo";
import { shareApi, shareChanged, whenText, type LeftOut, type Overflow, type ShareBoard, type ShareBody, type ShareCard, type SharePlan, type SharePlatform } from "../share";
import { whyText } from "../services";
import { useToast } from "../toast";
import { AccountPicture, ConnectDialog, accountsChanged } from "./Accounts";
import { CaptionFixer } from "./EasyCut";
import { HelpSteps } from "./Handoff";
import { ClipEditor, splitTags, tagsLength } from "./ClipEditor";
import { Icon } from "./Icons";
import { TitleOptions } from "./TitleOptions";
import LiveClip from "./LiveClip";
import { ScoreBadge } from "./ScoreWhy";
import { TikTokLine } from "./OwnKeys";
import { PlatformIcon } from "./PlatformIcons";
import { problemText, TikTokDeclaration, TikTokPanel } from "./PublishAll";

const ORDER: Target[] = ["youtube", "tiktok", "reels", "facebook"];
// the result of "Share everywhere": what goes by itself first, the by-hand steps under it
const EVERY: Target[] = ["youtube", "reels", "facebook", "tiktok"];
const UNDO_S = 10;
const AUTO_FIX = ["shorten_title", "shorten_description", "shorten_caption", "trim_hashtags", "vary_caption"];

const TT_QUESTIONS = ["privacy_missing", "disclosure_incomplete", "branded_private"];

type Phase = "compose" | "countdown" | "progress";
type T = ReturnType<typeof useI18n>["t"];

function localInput(d: Date) {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 16);
}

/** 1.2.116: the nearest of the settings' publishing times ("Publishing > times"), for the "Later" field. */
function nextSlot(times: string[] | undefined): Date | null {
  const now = Date.now();
  const out: Date[] = [];
  for (const hm of times ?? []) {
    const m = /^(\d{1,2}):(\d{2})$/.exec(String(hm).trim());
    if (!m) continue;
    const d = new Date();
    d.setHours(Number(m[1]), Number(m[2]), 0, 0);
    if (d.getTime() <= now + 10 * 60 * 1000) d.setDate(d.getDate() + 1); // too soon -> tomorrow
    out.push(d);
  }
  return out.length ? new Date(Math.min(...out.map((x) => x.getTime()))) : null;
}

/** The connected account a platform posts to by itself ("" = by hand, or not connected). */
function whoOf(p: SharePlatform): string {
  if ((!p.connected && !p.service) || p.by_hand || p.assist || !p.handle) return "";
  return p.platform === "youtube" || (p.service && p.platform === "facebook") ? p.handle : `@${p.handle.replace(/^@/, "")}`;
}

/** "YouTube and TikTok" in the reader's language. */
export function listNames(names: string[], lang: string): string {
  try {
    return new Intl.ListFormat(lang, { style: "long", type: "conjunction" }).format(names);
  } catch {
    return names.join(", ");
  }
}

/** "on YouTube and Instagram" for a sentence: Turkish puts the ending on the last name (YouTube'da, TikTok'ta). */
export function whereText(names: string[], lang: string): string {
  const text = listNames(names, lang);
  return lang === "tr" && names.length ? `${text}'${/[kpçtfhsş]$/i.test(text) ? "ta" : "da"}` : text;
}

export function ShareSheet({
  pid,
  clipIds,
  long = null,
  everywhere = false,
  calm = false,
  byHand,
  only,
  onClose,
  onChanged,
}: {
  pid: string;
  clipIds: string[];
  /** 1.2.109: the ticked long video goes to YouTube with this Share */
  long?: LongView | null;
  /** 1.2.116 "Share everywhere": no questions, straight to the 10 seconds and the one result screen */
  everywhere?: boolean;
  /** 1.2.117 the photo slideshow: the user said yes already (no seconds running), big letters, nothing opens by itself */
  calm?: boolean;
  /** these platforms are finished by the user this time */
  byHand?: Target[];
  /** 1.2.118: these platforms and no other */
  only?: Target[];
  onClose: () => void;
  onChanged?: () => void;
}) {
  const { t, num, lang } = useI18n();
  const toast = useToast();
  const [board, setBoard] = useState<ShareBoard | null>(null);
  const [clips, setClips] = useState<string[]>(clipIds);
  const [focus, setFocus] = useState(0);
  const [targets, setTargets] = useState<Target[] | null>(null);
  const [view, setView] = useState<PublishView | null>(null);
  const [plan, setPlan] = useState<SharePlan | null>(null);
  const [planErr, setPlanErr] = useState<string | null>(null);
  const [more, setMore] = useState(false);
  const [later, setLater] = useState(false);
  const [at, setAt] = useState(() => localInput(new Date(Date.now() + 3 * 3600 * 1000)));
  // 1.2.116: "Later" sits in plain sight now and the time comes from the settings (publishing times)
  // until the user picks their own.
  const atTouched = useRef(false);
  const setAtUser = useCallback((v: string) => {
    atTouched.current = true;
    setAt(v);
  }, []);
  useEffect(() => {
    let gone = false;
    api
      .publishSettings()
      .then((s) => {
        if (gone || atTouched.current) return;
        const d = nextSlot(s.times?.length ? s.times : s.best_times?.configured);
        if (d) setAt(localInput(d));
      })
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, []);
  const [overflow, setOverflow] = useState<Overflow>("tomorrow");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState<Phase>("compose");
  const [every, setEvery] = useState(everywhere);
  const [left, setLeft] = useState<Record<string, Partial<Record<Target, LeftOut>>>>({});
  const everyBusy = useRef(false);
  const [batch, setBatch] = useState<{ id: string; goAt: number; ids: string[]; plats: Target[] } | null>(null);
  const [nowMs, setNowMs] = useState(Date.now());
  const [connect, setConnect] = useState<Target | null>(null);
  const [tab, setTab] = useState<Target | null>(null);
  const [trim, setTrim] = useState(false); // 1.2.82: the trim timeline for this clip
  const sentLong = useRef(false); // 1.2.109: the long video went along (Undo takes it back too)
  const spell = useSpell();
  const moreRef = useRef<HTMLDivElement>(null);
  const ttRef = useRef<HTMLFieldSetElement>(null);
  const ref = useRef<HTMLDivElement>(null);

  const loadBoard = useCallback(
    () =>
      shareApi
        .board(pid)
        .then((b) => {
          setBoard(b);
          setTargets((cur) => {
            if (cur) return cur.filter((p) => b.platforms[p].usable);
            const remembered = b.targets.filter((p) => b.platforms[p].usable);
            return remembered.length ? remembered : ORDER.filter((p) => b.platforms[p].usable);
          });
          return b;
        })
        .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint })),
    [pid, toast],
  );
  useEffect(() => {
    loadBoard();
  }, [loadBoard]);

  const cards = useMemo(() => {
    const by = new Map((board?.clips ?? []).map((c) => [c.id, c]));
    return clips.map((c) => by.get(c)).filter((c): c is ShareCard => !!c);
  }, [board, clips]);
  const card = cards[Math.min(focus, cards.length - 1)] ?? null;
  const tg = targets ?? [];
  const many = cards.length > 1;

  // the focused clip's texts (title, captions), TikTok's questions and the platform modes
  const tgKey = tg.join(",");
  const loadView = useCallback(() => {
    if (!card) return;
    publishApi
      .view(pid, card.id, ORDER)
      .then(setView)
      .catch(() => setView(null));
  }, [pid, card?.id, tgKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(loadView, [loadView]);

  // the plan (what goes where) follows every change, a moment later
  const when = later && at ? new Date(at).toISOString() : "now";
  const body = (extra?: Partial<ShareBody>): ShareBody => ({
    clips: cards.map((c) => c.id),
    platforms: tg,
    consent: consent || !!plan?.tiktok_line,
    when,
    ...(plan && plan.over > 0 && !later ? { overflow } : {}),
    ...extra,
  });
  const planKey = `${cards.map((c) => c.id).join(",")}|${tgKey}|${when}|${overflow}`;
  const planNo = useRef(0);
  const replan = useCallback(() => {
    if (!cards.length || !tg.length) {
      setPlan(null);
      setPlanErr(null);
      return;
    }
    const mine = ++planNo.current; // a slower answer to an older question never replaces a newer one
    shareApi
      .plan(pid, { clips: cards.map((c) => c.id), platforms: tg, when, overflow })
      .then((p) => {
        if (mine !== planNo.current) return;
        setPlan(p);
        setPlanErr(null);
      })
      .catch((e) => mine === planNo.current && setPlanErr(e instanceof ApiError ? e.message : String(e)));
  }, [planKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (phase !== "compose") return;
    const tm = window.setTimeout(replan, 200);
    return () => window.clearTimeout(tm);
  }, [replan, phase]);

  // countdown, then the result (the board says how each platform is doing)
  useEffect(() => {
    if (phase === "compose") return;
    const iv = window.setInterval(() => setNowMs(Date.now()), phase === "countdown" ? 100 : 1000);
    return () => window.clearInterval(iv);
  }, [phase]);
  useEffect(() => {
    if (phase === "countdown" && batch && nowMs >= batch.goAt) setPhase("progress");
  }, [phase, batch, nowMs]);
  useEffect(() => {
    if (phase !== "progress") return;
    loadBoard();
    const iv = window.setInterval(() => document.visibilityState === "visible" && loadBoard(), 1500);
    return () => window.clearInterval(iv);
  }, [phase, loadBoard]);

  const undo = useCallback(() => {
    if (!batch) return;
    shareApi
      .undo(pid, batch.id)
      .then(() => {
        if (sentLong.current) longApi.unshare(pid).catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
        sentLong.current = false;
        if (every) onClose();
        else setPhase("compose");
        setBatch(null);
        toast({ kind: "info", text: t("ss.undone") });
        shareChanged();
      })
      .catch((e) => {
        toast({ kind: "err", text: e.message, hint: e.hint });
        setPhase("progress");
      });
  }, [batch, pid, t, toast, every]); // eslint-disable-line react-hooks/exhaustive-deps

  // keyboard: Ctrl+Enter shares; Esc while counting down = Undo (nothing goes out by surprise)
  const close = () => (phase === "countdown" ? undo() : onClose());
  const closeRef = useRef(close);
  closeRef.current = close;
  const goRef = useRef<() => void>(() => {});
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const dialogs = document.querySelectorAll('[aria-modal="true"]');
      if (dialogs.length && dialogs[dialogs.length - 1] !== ref.current) return;
      if (e.key === "Escape" && !e.defaultPrevented) {
        e.preventDefault();
        closeRef.current();
      } else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        goRef.current();
      }
    };
    window.addEventListener("keydown", on);
    const prev = document.activeElement as HTMLElement | null;
    return () => {
      window.removeEventListener("keydown", on);
      if (prev && document.contains(prev)) prev.focus?.({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>(phase === "countdown" ? ".shs-undo-btn" : phase === "progress" ? ".shs-done-btn" : ".shs-go")?.focus({ preventScroll: true });
  }, [phase, board === null]); // eslint-disable-line react-hooks/exhaustive-deps

  const flip = (p: Target) => setTargets((ts) => ((ts ?? []).includes(p) ? (ts ?? []).filter((x) => x !== p) : ORDER.filter((x) => x === p || (ts ?? []).includes(x))));

  // ---------------------------------------------------------------- what the button says / blocks it
  const going = plan?.rows.filter((r) => r.platforms.length) ?? [];
  const goingPlats = ORDER.filter((p) => going.some((r) => r.platforms.some((x) => x.platform === p)));
  const blocking = going.filter((r) => r.problems.length);
  const where = listNames((goingPlats.length ? goingPlats : tg).map((p) => TARGET_NAME[p]), lang);
  const ttApi = view?.modes?.tiktok === "api" && tg.includes("tiktok");
  let label: string;
  if (!tg.length) label = t("ss.pick_where");
  // "Nothing new to share" only when everything really is out there already; clips that can't go
  // (too short ...) keep the normal label and the warning below says why
  else if (plan && plan.count === 0 && !plan.rows.some((r) => r.skipped === "cant")) label = t("ss.nothing_left");
  else if (later) label = t("ss.schedule_to", { where, when: whenText(when, lang) });
  else if (many) label = t("ss.share_n_to", { n: num(plan?.count ?? cards.length), where });
  else label = t("ss.share_to", { where });
  const disabled =
    busy || !tg.length || !plan || plan.count === 0 || !!planErr || blocking.length > 0 || (plan.needs_consent && !consent) || (later && !at);

  // one short warning at most, with one clear action
  let warn: { text: string; action?: { label: string; run: () => void } } | null = null;
  if (planErr) warn = { text: planErr, action: later ? { label: t("ss.when_now"), run: () => setLater(false) } : undefined };
  else if (blocking.length)
    warn = {
      text: `${t("ss.w_fix", { n: blocking.length })} ${problemText(blocking[0].problems[0], t)}`,
      action: {
        label: t("ss.show_me"),
        run: () => {
          const i = cards.findIndex((c) => c.id === blocking[0].clip_id);
          if (i >= 0) setFocus(i);
          // TikTok's own questions are in plain sight (1.2.105); everything else is under More options
          if (blocking[0].problems[0].platform === "tiktok" && TT_QUESTIONS.includes(blocking[0].problems[0].code) && ttRef.current) {
            ttRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
            return;
          }
          setMore(true);
          window.setTimeout(() => moreRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
        },
      },
    };
  else if (plan && tg.length && plan.count === 0)
    warn = {
      text: plan.rows.some((r) => r.skipped === "cant")
        ? plan.rows.flatMap((r) => r.dropped ?? []).slice(0, 1).map((x) => problemText(x, t))[0] ?? t("ss.w_none")
        : t("ss.w_already"),
    };

  // ---------------------------------------------------------------- Share
  const go = async () => {
    if (disabled || !plan) return;
    setBusy(true);
    try {
      let p = plan;
      const fixable = p.rows.flatMap((r) => r.problems.filter((x) => x.fix && AUTO_FIX.includes(x.fix)).map((x) => ({ cid: r.clip_id, x })));
      if (fixable.length) {
        for (const f of fixable) await publishApi.fix(pid, f.cid, f.x.platform, f.x.fix!).catch(() => {});
        p = await shareApi.plan(pid, body());
        setPlan(p);
        if (p.problems > 0) return;
      }
      const r = await shareApi.publish(pid, body({ undo_s: UNDO_S }));
      if (long) {
        sentLong.current = true;
        longApi.share(pid, UNDO_S).catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
      }
      const ids = r.plan.rows.filter((x) => x.platforms.length).map((x) => x.clip_id);
      const plats = ORDER.filter((x) => r.plan.rows.some((row) => row.platforms.some((y) => y.platform === x)));
      setBatch({ id: r.batch.id, goAt: (r.batch.go_at ?? Date.now() / 1000) * 1000, ids, plats });
      setNowMs(Date.now());
      setPhase(r.batch.state === "waiting" ? "countdown" : "progress");
      shareChanged();
      onChanged?.();
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };
  goRef.current = () => {
    if (phase === "compose" && !every) go();
  };

  // 1.2.116: one press. The server fixes what it can and leaves out what can't go, with the reason
  const goEverywhere = async (to: Target[] = ORDER) => {
    if (everyBusy.current) return;
    everyBusy.current = true;
    // a second go to one platform (just connected) keeps what is known of the others
    const noteLeft = (rows: SharePlan["rows"]) =>
      setLeft((was) =>
        Object.fromEntries(rows.map((r) => [r.clip_id, { ...Object.fromEntries(Object.entries(was[r.clip_id] ?? {}).filter(([p]) => !to.includes(p as Target))), ...(r.left ?? {}) }])),
      );
    const ask: ShareBody = { clips: cards.map((c) => c.id), platforms: to, everywhere: true, overflow: "tomorrow", ...(byHand?.length ? { by_hand: byHand } : {}), ...(only ? { per_clip: Object.fromEntries(cards.map((c) => [c.id, { platforms: only }])) } : {}) };
    try {
      const p = await shareApi.plan(pid, ask);
      noteLeft(p.rows);
      if (p.count === 0) {
        setPhase("progress");
        return;
      }
      // TikTok's one line stands next to the button that started this, and in the countdown
      const r = await shareApi.publish(pid, { ...ask, consent: !!p.tiktok_line, undo_s: calm ? 0 : UNDO_S });
      if (long && to.length === ORDER.length) {
        sentLong.current = true;
        longApi.share(pid, UNDO_S).catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
      }
      noteLeft(r.plan.rows);
      const plats = ORDER.filter((x) => r.plan.rows.some((row) => row.platforms.some((y) => y.platform === x)));
      setBatch({ id: r.batch.id, goAt: (r.batch.go_at ?? Date.now() / 1000) * 1000, ids: cards.map((c) => c.id), plats });
      setNowMs(Date.now());
      setPhase(r.batch.state === "waiting" ? "countdown" : "progress");
      shareChanged();
      onChanged?.();
    } catch (e) {
      toast({ kind: "err", text: e instanceof ApiError ? e.message : String(e), hint: e instanceof ApiError ? e.hint : null });
      onClose();
    } finally {
      everyBusy.current = false;
    }
  };
  const everyAsked = useRef(false);
  useEffect(() => {
    if (!every || everyAsked.current || !cards.length) return;
    everyAsked.current = true;
    goEverywhere();
  }, [every, cards.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const saveTexts = async (drafts: Record<string, unknown>) => {
    if (!card) return;
    try {
      setView(await publishApi.save(pid, card.id, { drafts }, ORDER));
      replan();
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    }
  };
  const saveTikTok = async (s: Partial<TikTokSettings>) => {
    if (!card) return;
    try {
      setView(await publishApi.save(pid, card.id, { tiktok: s }, ORDER));
      replan();
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    }
  };

  const titleText = phase === "progress" ? t("ss.result_title") : many ? t("ss.title_n", { n: num(cards.length) }) : t("ss.title_single");
  const shown: Target = tab && tg.includes(tab) ? tab : tg[0] ?? "youtube";

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && phase !== "countdown" && onClose()}>
      <div className={`modal modal-share${calm ? " is-calm" : ""}`} role="dialog" aria-modal="true" aria-labelledby="shs-title" ref={ref}>
        <div className="modal-head">
          <h2 id="shs-title">{titleText}</h2>
          {phase !== "countdown" && (
            <button type="button" className="btn btn-ghost icon-btn modal-x" onClick={onClose} aria-label={t("common.close")}>
              <Icon name="x" />
            </button>
          )}
        </div>
        <div className="modal-body shs-body">
          {!board || !card || !targets || (every && phase === "compose") ? (
            <div className="empty" style={{ padding: 32 }}>
              <span className="spinner" />
            </div>
          ) : phase === "compose" ? (
            <div className="shs-grid">
              <div className="shs-left">
                <Preview pid={pid} card={card} view={view} platform={shown} handle={view?.accounts?.[shown]?.handle ?? null} />
                {!many && (board.has_source && board.kind !== "slideshow" || card.viral_score != null || card.manual) && (
                  <div className="shs-tools">
                    {board.has_source && board.kind !== "slideshow" && (
                      <button type="button" className="btn btn-sm" data-testid="shs-trim" onClick={() => setTrim(true)}>
                        <Icon name="scissors" /> {t("ce.edit_btn")}
                      </button>
                    )}
                    {/* 1.2.94: the clip's score, with "Why this score?" */}
                    <ScoreBadge
                      pid={pid}
                      cid={card.id}
                      score={card.viral_score}
                      manual={card.manual}
                      scored={card.scored}
                      className="scw-inline mono"
                      testid="shs-score"
                      onChanged={() => {
                        loadBoard();
                        onChanged?.();
                      }}
                    />
                  </div>
                )}
                {tg.length > 1 && (
                  <div className="shs-preview-tabs" role="group" aria-label={t("ss.preview")}>
                    {tg.map((p) => (
                      <button key={p} type="button" className="shs-preview-tab" aria-pressed={shown === p} onClick={() => setTab(p)}>
                        <PlatformIcon p={p} size={15} /> {TARGET_NAME[p]}
                      </button>
                    ))}
                  </div>
                )}
                {many && (
                  <ul className="shs-strip" aria-label={t("ss.clips")}>
                    {cards.map((c, i) => (
                      <li key={c.id} className={i === focus ? "is-on" : ""}>
                        <button type="button" className="shs-strip-pick" aria-pressed={i === focus} onClick={() => setFocus(i)} aria-label={t("ss.pick_clip", { title: c.title })} title={c.title}>
                          {c.video.kind !== "none" ? <img src={urls.clipPoster(pid, c.id, c.video.kind === "clip" ? c.video.stamp : `${c.start}-${c.end}`, 320)} alt="" loading="lazy" /> : <Icon name="film" />}
                        </button>
                        <button
                          type="button"
                          className="shs-strip-x"
                          aria-label={t("ss.leave_out", { title: c.title })}
                          title={t("ss.leave_out", { title: c.title })}
                          onClick={() => {
                            setClips((cs) => cs.filter((x) => x !== c.id));
                            setFocus((f) => Math.max(0, Math.min(f, cards.length - 2)));
                          }}
                        >
                          <Icon name="x" size={12} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="shs-right">
                <TitleField key={`${card.id}-${view?.drafts.youtube.title ?? ""}`} view={view} max={view?.limits.youtube.title ?? 100} onSave={(title) => saveTexts({ youtube: { title } })} />
                {!many && <TitleOptions pid={pid} cid={card.id} choice={view?.title_choice} onChanged={() => { loadView(); loadBoard(); }} />}

                <div className="shs-tiles" role="group" aria-label={t("ss.where")}>
                  {ORDER.map((p) => {
                    const pl = board.platforms[p];
                    if (!pl.usable)
                      return (
                        <button key={p} type="button" className="shs-tile is-off" onClick={() => setConnect(p)}>
                          <PlatformIcon p={p} size={30} />
                          <span className="shs-tile-name">{TARGET_NAME[p]}</span>
                          <span className="shs-tile-sub shs-connect">
                            <Icon name="plus" size={13} /> {t("ss.connect")}
                          </span>
                        </button>
                      );
                    const on = tg.includes(p);
                    const doneAll = cards.every((c) => c.status.shared.some((x) => x.platform === p));
                    const dropped = (plan?.rows ?? []).filter((r) => (r.dropped ?? []).some((x) => x.platform === p));
                    const sub = doneAll
                      ? t("ss.already")
                      : pl.waits_reconnect
                        ? t("ss.yt_waits")
                      : on && dropped.length === cards.length
                        ? t("ss.cant_here")
                        : pl.assist
                          ? t("ss.mode_assist")
                          : pl.by_hand
                            ? t("ss.mode_hand")
                            : t("ss.mode_auto");
                    return (
                      <button
                        key={p}
                        type="button"
                        className={`shs-tile${on ? " is-on" : ""}${doneAll ? " is-done" : ""}`}
                        aria-pressed={on}
                        onClick={() => flip(p)}
                        title={on && dropped.length ? dropped.flatMap((r) => r.dropped ?? []).filter((x) => x.platform === p).slice(0, 1).map((x) => problemText(x, t))[0] : undefined}
                      >
                        <span className="shs-tile-check" aria-hidden="true">{on && <Icon name="check" size={14} />}</span>
                        <PlatformIcon p={p} size={30} />
                        <span className="shs-tile-name">{TARGET_NAME[p]}</span>
                        <span className="shs-tile-sub">{sub}</span>
                      </button>
                    );
                  })}
                </div>

                {/* 1.2.105: which account a clip goes to (TikTok has its own line in its panel) */}
                {tg.some((p) => (p !== "tiktok" || board.platforms[p].service) && whoOf(board.platforms[p])) && (
                  <ul className="shs-who" aria-label={t("mp.tt_posting_as")}>
                    {tg
                      .filter((p) => (p !== "tiktok" || board.platforms[p].service) && whoOf(board.platforms[p]))
                      .map((p) => (
                        <li key={p} data-testid={`shs-who-${p}`}>
                          <AccountPicture platform={p} name={board.platforms[p].handle} has={board.platforms[p].avatar} stamp={board.platforms[p].connected_at} small />
                          <span>
                            {t("mp.tt_posting_as")} <b>{whoOf(board.platforms[p])}</b>
                          </span>
                          <PlatformIcon p={p} size={14} />
                        </li>
                      ))}
                  </ul>
                )}

                {tg.filter((p) => board.platforms[p].assist || board.platforms[p].by_hand).map((p) => (
                  <p key={p} className="shs-line">
                    <PlatformIcon p={p} size={14} /> {t(board.platforms[p].assist ? "ss.line_assist" : "ss.line_hand", { p: TARGET_NAME[p] })}
                  </p>
                ))}

                {/* 1.2.116: publish now or later — right here, not behind "More options"; the time is the settings' publishing time */}
                <fieldset className="shs-field shs-when" data-testid="shs-when">
                  <legend>{t("ss.when")}</legend>
                  <div className="shs-seg" role="radiogroup" aria-label={t("ss.when")}>
                    <button type="button" role="radio" aria-checked={!later} onClick={() => setLater(false)}>
                      {t("ss.when_now")}
                    </button>
                    <button type="button" role="radio" aria-checked={later} onClick={() => setLater(true)}>
                      {t("ss.when_later")}
                    </button>
                  </div>
                  {later && (
                    <input
                      className="input"
                      type="datetime-local"
                      value={at}
                      min={localInput(new Date(Date.now() + 5 * 60 * 1000))}
                      aria-label={t("ss.when_pick")}
                      onChange={(e) => setAtUser(e.target.value)}
                    />
                  )}
                  {later && tg.some((p) => p !== "youtube") && <p className="field-hint">{t("mp.pc_on")}</p>}
                </fieldset>

                {tg.length > 0 && view && (
                  <section className="shs-out" aria-label={t("ss.goes_out")}>
                    <h3 className="shs-h">{t("ss.goes_out")}</h3>
                    <ul>
                      {tg.map((p) => (
                        <li key={p}>
                          <PlatformIcon p={p} size={16} />
                          <span className="shs-out-col">
                            <span className="shs-out-text" dir="auto">
                              {p === "youtube" ? view.drafts.youtube.title : view.drafts[p].caption}
                            </span>
                            {/* 1.2.104: every platform's own text: YouTube's description shows too */}
                            {p === "youtube" && view.drafts.youtube.full_description && (
                              <span className="shs-out-desc" dir="auto" data-testid="share-yt-desc">
                                <span className="sr-only">{t("ss.yt_desc_short")}: </span>
                                {view.drafts.youtube.full_description.split("\n\n").slice(0, 2).join(" · ")}
                              </span>
                            )}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                {plan && plan.over > 0 && !later && (
                  <p className="shs-line shs-over">
                    <Icon name="calendar" size={14} />{" "}
                    {overflow === "manual"
                      ? t("ss.over_manual_line", { fit: num(plan.uses_today), over: num(plan.over) })
                      : t("ss.over_line", { fit: num(plan.uses_today), over: num(plan.over) })}{" "}
                    <button type="button" className="link-btn" onClick={() => setOverflow(overflow === "manual" ? "tomorrow" : "manual")}>
                      {t("ss.change")}
                    </button>
                  </p>
                )}

                {warn && (
                  <div className="shs-warn" role="alert">
                    <Icon name="alert" size={16} />
                    <span>{warn.text}</span>
                    {warn.action && (
                      <button type="button" className="btn btn-sm" onClick={warn.action.run}>
                        {warn.action.label}
                      </button>
                    )}
                  </div>
                )}

                {/* 1.2.105: TikTok's rules want its questions and the account on the share screen itself */}
                {ttApi && view?.tiktok && <TikTokPanel view={view} onSet={saveTikTok} innerRef={ttRef} />}

                {plan?.needs_consent && (
                  <label className="shs-consent">
                    <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                    <TikTokDeclaration view={view} branded={!!view?.tiktok?.settings?.disclose && !!view?.tiktok?.settings?.brand_content} />
                  </label>
                )}

                {plan?.tiktok_line && <TikTokLine />}

                {/* 1.2.102: one line says what happens before you confirm: how many clips, which platforms */}
                {plan && plan.count > 0 && goingPlats.length > 0 && (
                  <p className="shs-confirm" data-testid="shs-confirm" role="status">
                    <Icon name="check" size={14} />{" "}
                    {t(later ? "ss.confirm_line_later" : "ss.confirm_line", { n: num(plan.count), where, when: later ? whenText(when, lang) : "" })}
                  </p>
                )}
                {long && (
                  <p className="shs-confirm" data-testid="shs-long">
                    <Icon name="check" size={14} />{" "}
                    {long.upload.publish_at && !long.job
                      ? t("long.with_share", { length: spell(long.mode === "edited" && long.plan ? long.plan.duration : long.source_duration), when: whenText(long.upload.publish_at, lang) })
                      : t("long.with_share_wait")}
                  </p>
                )}
                <button type="button" className="btn btn-primary btn-lg shs-go" data-testid="shs-go" onClick={go} disabled={disabled}>
                  {busy ? <span className="spinner" /> : <Icon name={later ? "calendar" : "upload"} />} <span>{label}</span>
                </button>
                {!disabled && (
                  <p className="shs-reassure muted">
                    <Icon name="refresh" size={13} /> {t("ss.undo_note", { s: num(UNDO_S) })}
                  </p>
                )}

                <button type="button" className="shs-more-btn" aria-expanded={more} aria-controls="shs-more" onClick={() => setMore((m) => !m)}>
                  <Icon name={more ? "chevron-up" : "chevron-down"} size={15} /> {t("ss.more")}
                </button>
                {more && (
                  <div className="shs-more" id="shs-more" ref={moreRef}>
                    {plan && plan.over > 0 && !later && (
                      <fieldset className="shs-field">
                        <legend>{t("ss.over_title", { over: num(plan.over) })}</legend>
                        <label className="shs-radio">
                          <input type="radio" name="shs-over" checked={overflow === "tomorrow"} onChange={() => setOverflow("tomorrow")} /> {t("ss.over_tomorrow")}
                        </label>
                        <label className="shs-radio">
                          <input type="radio" name="shs-over" checked={overflow === "manual"} onChange={() => setOverflow("manual")} /> {t("ss.over_manual")}
                        </label>
                      </fieldset>
                    )}

                    {view && (
                      <Texts key={`${card.id}-${view.drafts.youtube.description.length}-${view.drafts.tiktok.caption.length}-${view.drafts.reels.caption.length}-${view.drafts.facebook.caption.length}`} view={view} targets={tg} title={many ? card.title : null} onSave={saveTexts} />
                    )}

                    <fieldset className="shs-field">
                      <legend>{t("easy2.cap_title")}</legend>
                      <p className="field-hint" style={{ marginTop: 0 }}>
                        {t("easy2.cap_hint")}
                      </p>
                      <CaptionFixer key={card.id} pid={pid} cid={card.id} onChanged={() => loadView()} />
                    </fieldset>

                    <LanguagePick pid={pid} value={board.language} onChanged={() => (loadBoard(), loadView())} />
                  </div>
                )}
              </div>
            </div>
          ) : phase === "countdown" && batch ? (
            <Countdown tiktok={!!board.platforms.tiktok.service && batch.plats.includes("tiktok")} left={Math.max(0, batch.goAt - nowMs) / 1000} where={listNames(batch.plats.map((p) => TARGET_NAME[p]), lang)} n={batch.ids.length} onUndo={undo} onNow={() => shareApi.go(pid, batch.id).then(() => setPhase("progress")).catch(() => setPhase("progress"))} />
          ) : (
            <Result
              pid={pid}
              board={board}
              ids={batch?.ids ?? cards.map((c) => c.id)}
              plats={only ?? (every ? EVERY : batch?.plats ?? tg)}
              left={every ? left : {}}
              auto={every && !calm}
              calm={calm}
              onChanged={loadBoard}
              onConnect={setConnect}
              onAgain={() => {
                setPhase("compose");
                goEverywhere();
              }}
              onChoose={(p) => {
                setTargets([p]);
                setBatch(null);
                setEvery(false);
                setPhase("compose");
              }}
            />
          )}
        </div>
        {phase === "progress" && (
          <div className="modal-foot">
            <span className="muted shs-bg-note">{t("ss.bg_note")}</span>
            <span style={{ flex: 1 }} />
            <button type="button" className={`btn shs-done-btn${calm ? "" : " btn-primary"}`} onClick={onClose}>
              {t("ss.done")}
            </button>
          </div>
        )}
      </div>
      {connect && (
        <ConnectDialog
          p={connect}
          onClose={() => {
            setConnect(null);
            accountsChanged();
            // 1.2.119: connected from the result screen: the video goes there by itself, nothing to press again
            loadBoard().then((b) => {
              const now = b?.platforms[connect];
              if (every && phase === "progress" && now && (now.connected || now.service) && !now.by_hand && !now.assist) goEverywhere([connect]);
            });
          }}
        />
      )}
      {trim && card && (
        <ClipEditor
          pid={pid}
          cid={card.id}
          top
          onClose={() => setTrim(false)}
          onDone={() => {
            loadBoard();
            onChanged?.();
          }}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------- the preview (how it looks)

function Preview({ pid, card, view, platform, handle }: { pid: string; card: ShareCard; view: PublishView | null; platform: Target; handle: string | null }) {
  const { t } = useI18n();
  const vid = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  const hasVideo = card.video.kind !== "none";
  // 1.2.93: a clip without a video: the live preview (LiveClip), never the raw wide video
  const live = card.video.kind === "source";
  const src = card.video.kind === "clip" ? urls.clip(pid, card.id, card.video.stamp) : "";
  const text = view ? (platform === "youtube" ? view.drafts.youtube.title : view.drafts[platform].caption) : card.title;
  useEffect(() => setPlaying(false), [card.id]);
  const toggle = () => {
    if (live) {
      setPlaying((p) => !p);
      return;
    }
    const v = vid.current;
    if (!v) return;
    if (v.paused) {
      v.play().then(() => setPlaying(true)).catch(() => {});
    } else {
      v.pause();
      setPlaying(false);
    }
  };
  return (
    <div className={`shs-phone pf-accent-${platform}`}>
      {live ? (
        <LiveClip key={card.id} pid={pid} cid={card.id} start={card.start} end={card.end} playing={playing} muted={false} title={card.title} preload="metadata" testid="shs-live" />
      ) : hasVideo ? (
        <video
          key={card.id}
          ref={vid}
          className="shs-video"
          src={src}
          poster={urls.clipPoster(pid, card.id, card.video.kind === "clip" ? card.video.stamp : `${card.start}-${card.end}`)}
          playsInline
          loop
          preload="none"
          onPause={() => setPlaying(false)}
          aria-label={card.title}
        />
      ) : (
        <div className="shs-video shs-novideo">
          <Icon name="film" size={30} />
        </div>
      )}
      <div className={`shs-ui shs-ui-${platform}`} aria-hidden="true">
        <span className="shs-ui-top">{platform === "youtube" ? "Shorts" : platform === "reels" ? "Reels" : t("mp.tt_for_you")}</span>
        <div className="shs-ui-bottom">
          <b>@{(handle || "you").replace(/^@/, "")}</b>
          <span className="shs-ui-cap" dir="auto">
            {text}
          </span>
        </div>
      </div>
      {hasVideo && (
        <button type="button" className="shs-play" onClick={toggle} aria-label={playing ? t("share.pause") : t("share.play", { title: card.title })} aria-pressed={playing}>
          <Icon name={playing ? "pause" : "play"} size={24} />
        </button>
      )}
      <span className="shs-dur mono">{fmtTime(card.duration)}</span>
    </div>
  );
}

// ---------------------------------------------------------------- the title (inline)

function TitleField({ view, max, onSave }: { view: PublishView | null; max: number; onSave: (v: string) => void }) {
  const { t } = useI18n();
  const first = view?.drafts.youtube.title ?? "";
  const [v, setV] = useState(first);
  const save = () => {
    const x = v.trim();
    if (x && x !== first) onSave(x);
    else setV(first);
  };
  return (
    <label className="shs-title">
      <span className="shs-h">{t("ss.clip_title")}</span>
      <input
        className="input shs-title-input"
        dir="auto"
        data-testid="share-title-input"
        value={v}
        maxLength={max}
        disabled={!view}
        onChange={(e) => setV(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.ctrlKey && !e.metaKey) {
            e.preventDefault();
            (e.target as HTMLInputElement).blur();
          }
        }}
      />
      <span className="field-hint">{t("ss.title_hint")}</span>
    </label>
  );
}

// ---------------------------------------------------------------- per-platform texts (More options)

function Texts({ view, targets, title, onSave }: { view: PublishView; targets: Target[]; title: string | null; onSave: (d: Record<string, unknown>) => void }) {
  const { t } = useI18n();
  const d = view.drafts;
  const [desc, setDesc] = useState(d.youtube.description);
  const [tags, setTags] = useState(d.youtube.hashtags.map((h) => `#${h}`).join(" "));
  const [ytTags, setYtTags] = useState(d.youtube.tags.join(", ")); // 1.2.85: YouTube tags, editable too
  const ytTagsMax = view.limits.youtube.tags ?? 500;
  const ytTagsLen = tagsLength(splitTags(ytTags));
  const [cap, setCap] = useState({ tiktok: d.tiktok.caption, reels: d.reels.caption, facebook: d.facebook.caption });
  return (
    <fieldset className="shs-field">
      <legend>
        {t("ss.texts")}
        {title && (
          <span className="muted shs-texts-for" dir="auto">
            {" "}
            · {title}
          </span>
        )}
      </legend>
      {targets.includes("youtube") && (
        <>
          <label className="field">
            <span className="field-label">
              <PlatformIcon p="youtube" size={13} /> {t("ss.yt_desc")}
            </span>
            <textarea className="input" dir="auto" rows={2} value={desc} onChange={(e) => setDesc(e.target.value)} onBlur={() => desc !== d.youtube.description && onSave({ youtube: { description: desc } })} />
          </label>
          <label className="field">
            <span className="field-label">
              <PlatformIcon p="youtube" size={13} /> {t("ss.hashtags")}
            </span>
            <input
              className="input"
              dir="auto"
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              onBlur={() =>
                onSave({ youtube: { hashtags: tags.split(/[\s,]+/).map((h) => h.replace(/^#+/, "")).filter(Boolean) } })
              }
            />
          </label>
          <label className="field">
            <span className="field-label">
              <PlatformIcon p="youtube" size={13} /> {t("mc.yt_tags")}
            </span>
            <input
              className="input"
              dir="auto"
              value={ytTags}
              aria-invalid={ytTagsLen > ytTagsMax}
              onChange={(e) => setYtTags(e.target.value)}
              onBlur={() => {
                if (splitTags(ytTags).join(",") !== d.youtube.tags.join(",")) onSave({ youtube: { tags: splitTags(ytTags) } });
              }}
            />
            <span className={`field-hint${ytTagsLen > ytTagsMax ? " warn-text" : ""}`}>
              {ytTagsLen > ytTagsMax ? t("mc.too_long", { n: ytTagsLen, max: ytTagsMax }) : t("mc.tags_hint")}
            </span>
          </label>
        </>
      )}
      {(["tiktok", "reels", "facebook"] as const)
        .filter((p) => targets.includes(p))
        .map((p) => (
          <label key={p} className="field">
            <span className="field-label">
              <PlatformIcon p={p} size={13} /> {t("ss.caption", { p: TARGET_NAME[p] })}
            </span>
            <textarea
              className="input"
              dir="auto"
              rows={3}
              data-testid="share-text-input"
              value={cap[p]}
              maxLength={view.limits[p].caption}
              onChange={(e) => setCap({ ...cap, [p]: e.target.value })}
              onBlur={() => cap[p] !== d[p].caption && onSave({ [p]: { caption: cap[p] } })}
            />
          </label>
        ))}
      <span className="field-hint">{t("share.template_hint")}</span>
    </fieldset>
  );
}

function LanguagePick({ pid, value, onChanged }: { pid: string; value: string; onChanged: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  return (
    <label className="shs-field shs-lang">
      <span className="field-label">{t("share.video_language")}</span>
      <select
        className="select"
        value={value}
        disabled={busy}
        onChange={(e) => {
          setBusy(true);
          shareApi
            .setLanguage(pid, e.target.value)
            .then(onChanged)
            .catch((er) => toast({ kind: "err", text: er.message, hint: er.hint }))
            .finally(() => setBusy(false));
        }}
      >
        {UI_LANGUAGES.map((l) => (
          <option key={l.code} value={l.code}>
            {l.name}
          </option>
        ))}
      </select>
    </label>
  );
}

// ---------------------------------------------------------------- the 10 seconds

function Countdown({ left, where, n, tiktok, onUndo, onNow }: { tiktok: boolean; left: number; where: string; n: number; onUndo: () => void; onNow: () => void }) {
  const { t, num } = useI18n();
  const s = Math.ceil(left);
  const frac = Math.max(0, Math.min(1, left / UNDO_S));
  return (
    <div className="shs-count" aria-live="polite">
      <svg className="shs-ring" viewBox="0 0 100 100" aria-hidden="true">
        <circle cx="50" cy="50" r="44" className="shs-ring-bg" />
        <circle cx="50" cy="50" r="44" className="shs-ring-fg" style={{ strokeDashoffset: `${(1 - frac) * 276.5}` }} />
        <text x="50" y="58" textAnchor="middle" className="shs-ring-n">
          {num(s)}
        </text>
      </svg>
      <p className="shs-count-title">{n > 1 ? t("ss.counting_n", { n: num(n), where }) : t("ss.counting", { where })}</p>
      <p className="muted" style={{ margin: 0 }}>
        {t("ss.undo_note", { s: num(UNDO_S) })}
      </p>
      {tiktok && <TikTokLine />}
      <div className="shs-count-btns">
        <button type="button" className="btn btn-lg shs-undo-btn" onClick={onUndo}>
          <Icon name="refresh" /> {t("ss.undo")}
        </button>
        <button type="button" className="btn btn-ghost" onClick={onNow}>
          {t("ss.now")}
        </button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- after Share: one line per platform

type Row = { kind: "out" | "busy" | "wait" | "held" | "left" | "planned" | "hand" | "assist" | "confirm" | "failed"; url?: string | null; when?: string | null; msg?: string | null; hint?: string | null; code?: string; pct?: number | null; assistId?: string };

function rowOf(c: ShareCard, p: Target, left: LeftOut | undefined, t: T): Row {
  const s = c.posts?.[p];
  const a = (c.status.assist ?? []).find((x) => x.platform === p);
  if (s?.status === "published") return { kind: "out", url: s.url };
  if (s?.status === "failed") return { kind: "failed", msg: plainError(s?.error?.message, s?.error?.hint).message || null, hint: plainError(s?.error?.message, s?.error?.hint).hint ?? null };
  if (a && (a.state === "confirm" || a.state === "tab_closed")) return { kind: "confirm", assistId: a.id };
  if (a && a.state !== "fallback") return { kind: "assist", code: a.state }; // given up on the page: the two steps by hand
  const held = c.status.waits.find((x) => x.platform === p && (x.code === "reconnect" || x.code === "bleep_check"));
  if (held) return { kind: "held", code: held.code, msg: held.code === "reconnect" ? t("ss.yt_waits") : held.message, hint: held.code === "reconnect" ? null : held.hint ?? null };
  if (s && ["preparing", "uploading", "processing"].includes(s.status)) return { kind: "busy", pct: s.progress };
  if (s?.status === "ready") return { kind: "hand" };
  if (s?.status === "scheduled") return { kind: "planned", when: s.publish_at ?? s.remind_at ?? null };
  if (left) {
    const code = left.code === "consent" ? "privacy_missing" : left.code;
    const msg = code === "failed" ? left.message ?? null : problemText({ platform: p, code, fix: null, params: left.params ?? {} }, t);
    return { kind: "left", code, msg, hint: code === "failed" ? left.hint ?? null : null };
  }
  return { kind: "wait" };
}

function rowText(r: Row, p: Target, t: T, lang: string, num: (n: number) => string): string {
  switch (r.kind) {
    case "out":
      return t("ss.st_out");
    case "busy":
      return r.pct != null ? t("ss.st_busy_pct", { pct: num(Math.round(r.pct * 100)) }) : t("ss.st_busy");
    case "planned":
      return t("ss.st_planned", { when: whenText(r.when, lang) });
    case "hand":
      return t("ss.st_hand");
    case "assist":
      if (r.code === "login" || r.code === "captcha") return t(`assist.st_${r.code}`, { p: TARGET_NAME[p] });
      return t("ss.st_assist", { p: TARGET_NAME[p] });
    case "confirm":
      return t("ss.st_confirm");
    case "failed":
      return [r.msg ? `${t("ss.st_failed")}: ${r.msg}` : t("ss.st_failed"), r.hint].filter(Boolean).join(" ");
    case "held":
    case "left":
      return [r.msg, r.hint].filter(Boolean).join(" ");
    default:
      return t("ss.st_wait");
  }
}

function Result({
  pid,
  board,
  ids,
  plats,
  left,
  auto,
  calm,
  onChanged,
  onConnect,
  onAgain,
  onChoose,
}: {
  pid: string;
  board: ShareBoard;
  ids: string[];
  plats: Target[];
  /** "Share everywhere": what stayed back, per clip and platform */
  left: Record<string, Partial<Record<Target, LeftOut>>>;
  /** the by-hand platforms open by themselves, one after the other */
  auto: boolean;
  calm: boolean;
  onChanged: () => void;
  onConnect: (p: Target) => void;
  onAgain: () => void;
  onChoose: (p: Target) => void;
}) {
  const { t, lang, num } = useI18n();
  const toast = useToast();
  const [later, setLater] = useState<string[]>([]);
  const [opened, setOpened] = useState<string | null>(null);
  const by = new Map(board.clips.map((c) => [c.id, c]));
  const cs = ids.map((id) => by.get(id)).filter((c): c is ShareCard => !!c);
  // what the batch met on its way counts too (a platform that said no at the start)
  const reason = (cid: string, p: Target) => board.batch?.rows.find((r) => r.clip_id === cid)?.left?.[p] ?? left[cid]?.[p];
  const all = cs.flatMap((c) => plats.map((p) => ({ key: `${c.id}/${p}`, c, p, r: rowOf(c, p, reason(c.id, p), t) })))
    .filter((x) => !calm || x.r.code !== "not_connected"); // it was never offered there: nothing to worry about
  const rows = all.map((x) => x.r);
  const settled = rows.every((r) => ["out", "planned", "hand", "failed", "left", "held"].includes(r.kind));
  const allOut = rows.length > 0 && rows.every((r) => r.kind === "out" || r.kind === "planned");
  const yours = rows.some((r) => r.kind === "hand");
  const act = (fn: Promise<unknown>) => fn.then(onChanged).catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
  // one clipboard: the by-hand platforms go one after the other, in this order
  const hands = all.filter((x) => x.r.kind === "hand");
  const now = opened ? hands.find((x) => x.key === opened) : auto ? hands.find((x) => !later.includes(x.key)) : undefined;
  // TikTok's rule: say that its processing takes a moment (posted by the app, not by hand)
  const ttApi = plats.includes("tiktok") && board.platforms.tiktok.connected && !board.platforms.tiktok.by_hand && !board.platforms.tiktok.assist && !board.platforms.tiktok.service;
  return (
    <div className="shs-result" data-testid="shs-result" data-share-result="">
      <div className={`shs-result-head${allOut ? " is-happy" : ""}`}>
        <span className="shs-result-icon" aria-hidden="true">
          {settled ? <Icon name={allOut || yours ? "check" : "alert"} size={26} /> : <span className="spinner" />}
        </span>
        <div>
          <p className="shs-result-title" aria-live="polite">
            {allOut ? t("ss.all_set") : settled ? t(yours ? "ss.almost" : "ev.partly") : t("ss.sharing")}
          </p>
          {cs.length > 1 && <p className="muted" style={{ margin: 0 }}>{t("ss.result_count", { n: num(cs.length) })}</p>}
        </div>
      </div>
      <ul className="shs-result-list">
        {cs.map((c) => (
          <li key={c.id} className="shs-result-clip">
            {cs.length > 1 && (
              <span className="shs-result-name" dir="auto">
                {c.title}
              </span>
            )}
            <ul>
              {all
                .filter((x) => x.c.id === c.id)
                .map(({ key, p, r }) => {
                  const bad = r.kind === "failed" || r.kind === "left" || r.kind === "held";
                  const again = r.kind === "failed" || (r.kind === "left" && r.code === "failed");
                  return (
                    <li key={p} className={`shs-st shs-st-${r.kind}`} data-testid={`shs-st-${p}`} data-kind={r.kind}>
                      <PlatformIcon p={p} size={calm ? 28 : 20} />
                      {!(calm && (r.kind === "out" || r.kind === "hand")) && <b className="shs-st-name">{TARGET_NAME[p]}</b>}
                      <span className="shs-st-mark" aria-hidden="true">
                        {r.kind === "out" ? <Icon name="check" size={16} /> : bad || (calm && r.kind === "hand") ? <Icon name="alert" size={16} /> : r.kind === "busy" || r.kind === "wait" ? <span className="spinner spinner-xs" /> : null}
                      </span>
                      <span className="shs-st-text" dir="auto">
                        {calm && r.kind === "out" ? t("slideshow.res_out", { where: whereText([TARGET_NAME[p]], lang) }) : calm && r.kind === "hand" ? t("slideshow.res_hand", { name: TARGET_NAME[p] }) : rowText(r, p, t, lang, num)}
                        {p === "facebook" && r.kind === "hand" && board.platforms.facebook.no_page && <span className="muted"> {t("ev.fb_no_page")}</span>}
                      </span>
                      {c.posts?.[p]?.service_note && ["hand", "assist", "confirm", "failed", "busy"].includes(r.kind) && (
                        <span className="shs-st-why" data-testid={`shs-why-${p}`}>
                          {whyText(t, c.posts[p].service_note!.code, c.posts[p].service_note!.service, p as Social)}
                        </span>
                      )}
                      {r.kind === "out" && r.url && (
                        <a className="btn btn-sm" href={r.url} target="_blank" rel="noreferrer">
                          <Icon name="link" size={13} /> {calm ? t("slideshow.see") : t("ss.open_post")}
                        </a>
                      )}
                      {r.kind === "hand" && now?.key !== key && (
                        <button type="button" className={`btn btn-sm${calm && (now || hands[0]?.key !== key) ? "" : " btn-primary"}`} onClick={() => setOpened(key)}>
                          {calm ? t("slideshow.show") : t("ss.post_it")}
                        </button>
                      )}
                      {r.kind === "confirm" && r.assistId && (
                        <span className="shs-st-btns">
                          <button type="button" className="btn btn-sm btn-primary" onClick={() => act(assistApi.act(r.assistId!, "posted"))}>
                            {t("assist.yes")}
                          </button>
                          <button type="button" className="btn btn-sm" onClick={() => act(assistApi.act(r.assistId!, "not_posted"))}>
                            {t("assist.no")}
                          </button>
                        </span>
                      )}
                      {again && (
                        <button type="button" className="btn btn-sm" onClick={() => (r.kind === "left" ? onAgain() : act(shareApi.retry(pid, [c.id])))}>
                          <Icon name="refresh" size={13} /> {t("ss.retry")}
                        </button>
                      )}
                      {(r.code === "not_connected" || r.code === "reconnect") && (
                        <button type="button" className="btn btn-sm btn-primary" onClick={() => onConnect(p)}>
                          {t(r.code === "reconnect" ? "acc.simple_reconnect" : "ss.connect")}
                        </button>
                      )}
                      {r.kind === "left" && r.code && [...TT_QUESTIONS].includes(r.code) && (
                        <button type="button" className="btn btn-sm btn-primary" onClick={() => onChoose(p)}>
                          {t("ev.choose")}
                        </button>
                      )}
                      {now?.key === key && (
                        <HandStep
                          pid={pid}
                          cid={c.id}
                          p={p as Social}
                          auto={auto || opened === key}
                          calm={calm}
                          next={hands.find((x) => x.key !== key && !later.includes(x.key))?.p ?? null}
                          onShared={() => {
                            setOpened(null);
                            onChanged();
                          }}
                          onLater={() => {
                            setOpened(null);
                            setLater((l) => [...l, key]);
                          }}
                        />
                      )}
                    </li>
                  );
                })}
            </ul>
          </li>
        ))}
      </ul>
      {ttApi && (
        <p className="muted shs-tt-after" data-testid="shs-tt-after">
          {t("mp.tt_after")}
        </p>
      )}
    </div>
  );
}

/** 1.2.116: the two steps of a platform ClipShift can't post to by itself, right in the result list. */
function HandStep({ pid, cid, p, auto, calm, next, onShared, onLater }: { pid: string; cid: string; p: Social; auto: boolean; calm: boolean; next: Target | null; onShared: () => void; onLater: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const [s, setS] = useState<HandoffPlatform | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    publishApi
      .handoff(pid, cid, [p])
      .then((h) => setS(h.platforms[p] ?? null))
      .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
  }, [pid, cid, p]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!s) return <span className="spinner" />;
  return (
    <div className="ho-ready shs-hand">
      <HelpSteps
        pid={pid}
        cid={cid}
        p={p}
        s={s}
        auto={auto}
        clicks={calm}
        busy={busy}
        doneLabel={next ? t("mp.ho_next", { name: TARGET_NAME[next] }) : t("mp.ho_done_btn")}
        onShared={() => {
          setBusy(true);
          publishApi
            .shared(pid, cid, p)
            .then(() => window.dispatchEvent(new CustomEvent("sc-posts-changed")))
            .then(onShared)
            .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }))
            .finally(() => setBusy(false));
        }}
      />
      <button type="button" className="link-btn" onClick={onLater}>
        {t("mp.ho_skip")}
      </button>
    </div>
  );
}
