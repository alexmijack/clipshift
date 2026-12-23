// 1.2.82 (phase 11): clip boundaries, by hand.
//   edit  ("Lengthen / shorten"): a simple timeline with a start and an end handle; the clip may grow
//         past its found cut, anywhere in the full video. The 9:16 preview shows the new range at once
//         (the same drawing as Pro's live preview: layout, facecam, captions, bleeps); the clip is
//         made again only when you save.
//   new   ("Manual clip"): pick any part of the full video; the clip then goes through the same
//         steps as the found ones (titles, captions, bleeps, layout, render, share).
// Both stop at the platforms' length limits (one place on the server: shortsfmt.clip_limits, sent in
// /api/meta) with a short note; the server checks them again (shortsfmt.check_range).
//
// 1.2.85 (manual clip flow): the full video plays in the editor (Space, I / O, arrows, Shift+arrows =
// one frame), "Start here / End here", typed times, the other clips drawn faintly on the timeline,
// a warning before an unsaved range is lost, and after saving a second step for the texts: the AI
// writes them (the 1.2.84 title system) or you do; every field stays editable, "Write again" asks
// the AI once more, and Share opens the one share sheet.
import { plainError } from "../plainerror";
import "../clipedit.css";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import { ApiError, api, easyApi, urls, type Candidate, type ClipAiState, type ClipEdit, type ClipOptions, type HypeCurve, type ProjectDetail } from "../api";
import { clock, moveRange, newRange, parseClock, viewAround, type Handle } from "../clipRange";
import { useLiveBleeps, usePlan } from "../editing";
import { useI18n } from "../i18n";
import { useMeta } from "../meta";
import { TARGET_NAME, publishApi, type PublishView, type Target } from "../multipost";
import type { PreviewFx } from "../previewMath";
import { shareChanged } from "../share";
import { useToast } from "../toast";
import { useUiMode } from "../uimode";
import { Icon } from "./Icons";
import { Modal } from "./ui";
import { TitleOptions } from "./TitleOptions";
import VerticalPreview from "./VerticalPreview";
import MatchTimeline from "./MatchTimeline";

const FALLBACK = { max_s: 180, min_s: 5, by: { youtube: 180, tiktok: 600, reels: 900 }, limited_by: "youtube" };
const NEW_LEN = 30; // a clip made by hand starts this long
const EPS = 0.005; // the same tolerance as the server (5.0 s and 180.0 s pass, 4.9 s / 180.1 s don't)

const DEFAULT_OPTIONS = {
  layout: "auto", subtitles: "bold", hook: true, hook_flash: false, subtitle_lang: "", profanity: "auto",
  profanity_captions: true, bleep_sound: "classic", swear_strict: "auto", bleep_visual: true, bleep_icon: true,
  speaker_colors: true, speaker_names: false, cuts: "off", zoom: "off", music: false, brand: false, loop: false,
  replay: "off", chat_bubbles: false, memes: "off",
} as unknown as ClipOptions;

/** "#a, b c" -> ["a", "b c"] for YouTube tags (comma separated: a tag may have spaces). */
export function splitTags(text: string): string[] {
  return text
    .split(/[,\n]+/)
    .map((x) => x.replace(/^#+/, "").trim())
    .filter(Boolean);
}

/** How YouTube counts its 500-character tag limit (multipost.tags_length on the server). */
export function tagsLength(tags: string[]): number {
  return tags.reduce((n, x) => n + x.length + (x.includes(" ") ? 2 : 0), 0) + Math.max(0, tags.length - 1);
}

const isTyping = (el: EventTarget | null) => {
  const e = el as HTMLElement | null;
  if (!e) return false;
  return e.tagName === "INPUT" || e.tagName === "TEXTAREA" || e.tagName === "SELECT" || e.isContentEditable;
};

type Props = {
  pid: string;
  /** the clip to change; null = make a new clip from the full video */
  cid: string | null;
  onClose: () => void;
  onDone?: (cid: string) => void;
  /** 1.2.85: Share from the texts step (opens the share sheet for the new clip) */
  onShare?: (cid: string) => void;
  /** above another open dialog (the share sheet) */
  top?: boolean;
  /** 1.2.93: a new clip starts with this range (the match timeline's "Clip from here") */
  initial?: { start: number; end: number } | null;
};

export function ClipEditor({ pid, cid, onClose, onDone, onShare, top, initial }: Props) {
  const { t, num } = useI18n();
  const toast = useToast();
  const meta = useMeta();
  const { mode } = useUiMode();
  const lim = meta?.clip_limits ?? FALLBACK;
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [range, setRange] = useState<{ start: number; end: number } | null>(null);
  const [opened, setOpened] = useState<{ start: number; end: number } | null>(null);
  const [view, setView] = useState<[number, number] | null>(null);
  const [srcErr, setSrcErr] = useState(false);
  const [hype, setHype] = useState<HypeCurve | null>(null);
  const [note, setNote] = useState<{ kind: "max" | "min" | "typed"; at: number } | null>(null);
  const [playing, setPlaying] = useState(false);
  const [now, setNow] = useState(0);
  const [busy, setBusy] = useState(false);
  const [texts, setTexts] = useState<"ai" | "own">("ai");
  const [asking, setAsking] = useState(false); // "leave without saving?"
  const [made, setMade] = useState<{ cid: string; ai: ClipAiState | null; found: boolean } | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const saving = useRef(false); // a double click never saves twice (the server also knows the nonce)
  const nonce = useRef(`${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`);
  const loop = useRef(false); // playing the picked range again and again (Preview), else the whole video

  useEffect(() => {
    api
      .project(pid)
      .then(setProject)
      .catch((e) => setFailed(e instanceof ApiError ? e.message : String(e)));
    api
      .hype(pid)
      .then(setHype)
      .catch(() => setHype(null));
  }, [pid]);

  const duration = project?.duration ?? 0;
  const fps = project?.meta?.fps && project.meta.fps > 1 ? project.meta.fps : 30;
  const cands = useMemo(() => project?.highlights?.candidates ?? [], [project]);
  const cand = cid ? cands.find((c) => c.id === cid) ?? null : null;
  const rendered = cid ? project?.clips?.[cid] : undefined;
  const edit: ClipEdit | undefined = cid ? project?.review.edits?.[cid] : undefined;
  const limits = useMemo(() => ({ max: lim.max_s, min: lim.min_s, duration }), [lim.max_s, lim.min_s, duration]);
  const sourceGone = !!project && (project.has_source === false || (!cid && !project.duration));
  const tooShortVideo = !!project && duration > 0 && duration + EPS < lim.min_s;

  // the first range: the clip as it is now (edit), or a short piece of the video (new)
  useEffect(() => {
    if (!project || range) return;
    if (cid) {
      if (!cand) return;
      const s = edit?.start ?? cand.start;
      const e = edit?.end ?? cand.end;
      const r = e - s >= 1 ? { start: s, end: e } : { start: cand.start, end: cand.end };
      setRange(r);
      setOpened(r);
      setView(viewAround(Math.min(r.start, cand.start), Math.max(r.end, cand.end), duration));
    } else if (initial && initial.end > initial.start) {
      // 1.2.93: from the match timeline: the range around the moment, inside the limits
      const r = moveRange("end", initial.start, initial.end, initial.end, limits);
      setRange({ start: r.start, end: r.end });
      setOpened({ start: r.start, end: r.end });
      setView(viewAround(r.start, r.end, duration));
    } else {
      const r = newRange(0, NEW_LEN, limits);
      setRange(r);
      setOpened(r);
      setView([0, Math.min(duration, 600)]);
    }
  }, [project, cand, cid]); // eslint-disable-line react-hooks/exhaustive-deps

  // the other clips of the video, drawn faintly: what was found (and what you made) vs. what was missed
  const others = useMemo(
    () =>
      cands
        .filter((c) => c.id !== cid)
        .map((c) => {
          const ed = project?.review.edits?.[c.id];
          return { id: c.id, rank: c.rank, manual: !!c.manual, start: ed?.start ?? c.start, end: ed?.end ?? c.end };
        }),
    [cands, cid, project],
  );
  const overlaps = range ? others.filter((o) => o.start < range.end - 0.05 && o.end > range.start + 0.05) : [];

  // the preview draws what the render makes: the rendered clip's own look (else the project's)
  const anyRendered = project ? Object.values(project.clips ?? {})[0] : undefined;
  const options: ClipOptions = (rendered?.options as ClipOptions | undefined) ?? (anyRendered?.options as ClipOptions | undefined) ?? project?.review.options ?? DEFAULT_OPTIONS;
  const facecam = project?.review.facecam ?? null;
  const carrier = cand ?? cands[0] ?? null; // a new clip borrows any clip's plan (only the range differs)
  const planEdit = useMemo<ClipEdit | undefined>(
    () => (range ? { ...(cid ? edit : {}), start: range.start, end: range.end } : undefined),
    [range?.start, range?.end, cid, edit], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const plan = usePlan(pid, carrier?.id ?? null, { options, edit: planEdit, rev: 0 });
  useLiveBleeps(video, plan);
  const fx = useMemo<PreviewFx | null>(
    () =>
      plan
        ? { level: plan.zoom_level, pulses: plan.pulses, keep: plan.keep, loop: false, shakes: plan.fx?.shakes ?? [], punches: plan.fx?.punches ?? [], fps: plan.fps || 30, gfx: plan.graphics ?? null }
        : null,
    [plan],
  );
  // the caption text the render burns in (swears masked by the server's own function); none until it is there
  const previewWords = useMemo(
    () => (plan ? plan.words.filter((w) => !w.removed).map((w) => (w.shown != null ? { ...w, word: w.shown } : w)) : []),
    [plan],
  );
  const hookText = cid ? (rendered?.options?.hook_text ?? project?.review.hooks?.[cid] ?? cand?.default_hook ?? "") : "";
  // before any clip was found there is no plan to borrow: the picture alone (no captions yet)
  const clip = useMemo<Candidate | null>(
    () => (range ? ({ ...(carrier ?? { id: "new", rank: 0, reasons: [], text: "" }), start: range.start, end: range.end } as Candidate) : null),
    [carrier, range],
  );

  // playback: Preview loops the picked range; otherwise the full video plays on (to find the moment)
  useEffect(() => {
    const v = video.current;
    if (!v || !range) return;
    let raf = 0;
    const tick = () => {
      if (!v.paused && loop.current && v.currentTime >= range.end - 0.02) v.currentTime = range.start;
      setNow(v.currentTime);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [range, made]);
  const seek = useCallback(
    (tt: number) => {
      const v = video.current;
      if (!v || !Number.isFinite(tt)) return;
      const to = Math.max(0, duration ? Math.min(duration, tt) : tt);
      if (range && (to < range.start - 0.05 || to > range.end + 0.05)) loop.current = false; // looking around
      v.currentTime = to;
      setNow(to);
    },
    [duration, range],
  );
  const play = (inRange: boolean) => {
    const v = video.current;
    if (!v || !range) return;
    if (inRange) {
      loop.current = true;
      if (v.currentTime < range.start - 0.05 || v.currentTime >= range.end - 0.1) v.currentTime = range.start;
    }
    v.play().then(() => setPlaying(true)).catch(() => {});
  };
  const pause = () => {
    video.current?.pause();
    setPlaying(false);
  };
  const toggle = () => {
    const v = video.current;
    if (!v || !range) return;
    if (!v.paused) return pause();
    play(v.currentTime >= range.start - 0.05 && v.currentTime < range.end - 0.1);
  };
  const preview = () => {
    if (!range) return;
    seek(range.start);
    play(true);
  };
  useEffect(() => {
    if (range && video.current && video.current.readyState < 1) seek(range.start);
  }, [range?.start]); // eslint-disable-line react-hooks/exhaustive-deps

  const move = (h: Handle, tt: number, from: "drag" | "here" | "typed" = "drag") => {
    if (!range) return;
    let r;
    // "Start here" past the end (or "End here" before the start): the range moves there whole;
    // a typed time stops at the limits like the handles do
    if (from === "here" && h === "start" && tt > range.end - lim.min_s) r = moveRange("move", range.start, range.end, tt, limits);
    else if (from === "here" && h === "end" && tt < range.start + lim.min_s) r = moveRange("move", range.start, range.end, tt - (range.end - range.start), limits);
    else r = moveRange(h, range.start, range.end, tt, limits);
    setRange({ start: r.start, end: r.end });
    if (r.hit) setNote({ kind: r.hit, at: Date.now() });
    if (from === "here") return; // the playhead stays where you are
    if (h === "start" || h === "move") seek(r.start);
    else if (video.current?.paused) seek(Math.max(r.start, r.end - 0.15));
  };
  useEffect(() => {
    if (!note) return;
    const id = window.setTimeout(() => setNote(null), 3500);
    return () => window.clearTimeout(id);
  }, [note]);

  const len = range ? range.end - range.start : 0;
  const changed = !!range && !!opened && (Math.abs(range.start - opened.start) > 0.04 || Math.abs(range.end - opened.end) > 0.04);
  const inLimits = !!range && len >= lim.min_s - EPS && len <= lim.max_s + EPS && !tooShortVideo;
  const hasSource = !!project && !!project.duration && !srcErr && !sourceGone;
  const dirty = !made && changed;

  // closing with a range that isn't saved asks first (also the browser's own close / reload)
  useEffect(() => {
    if (!dirty) return;
    const on = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", on);
    return () => window.removeEventListener("beforeunload", on);
  }, [dirty]);
  const tryClose = () => {
    if (dirty && !busy) setAsking(true);
    else onClose();
  };

  // keyboard: Space play / pause, I start, O end, arrows 1 s, Shift+arrows one frame
  const keys = useRef<(e: KeyboardEvent) => void>(() => {});
  keys.current = (e: KeyboardEvent) => {
    if (made || asking || !range || !hasSource || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    if (isTyping(e.target)) return;
    const dialogs = document.querySelectorAll('[aria-modal="true"]');
    if (dialogs.length > 1) return; // another dialog on top of this one
    const v = video.current;
    const at = v?.currentTime ?? now;
    if (e.key === " " || e.code === "Space") {
      e.preventDefault();
      toggle();
    } else if (e.key === "i" || e.key === "I" || e.code === "KeyI") { // "ı" on Turkish keyboards
      e.preventDefault();
      move("start", at, "here");
    } else if (e.key === "o" || e.key === "O") {
      e.preventDefault();
      move("end", at, "here");
    } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const dir = e.key === "ArrowRight" ? 1 : -1;
      if (e.shiftKey) pause(); // a frame step: stand still on that frame
      seek(at + dir * (e.shiftKey ? 1 / fps : 1));
    }
  };
  useEffect(() => {
    const on = (e: KeyboardEvent) => keys.current(e);
    // Space on a focused button would also "click" it: stop that when Space was ours
    const up = (e: KeyboardEvent) => {
      if ((e.key === " " || e.code === "Space") && !isTyping(e.target) && (e.target as HTMLElement | null)?.closest?.(".ce-wrap")) e.preventDefault();
    };
    window.addEventListener("keydown", on);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", on);
      window.removeEventListener("keyup", up);
    };
  }, []);

  const save = async () => {
    if (!range || saving.current || !inLimits) return;
    saving.current = true;
    setBusy(true);
    pause();
    try {
      if (cid) {
        if (mode === "easy") await easyApi.edit(pid, cid, { start: range.start, end: range.end });
        else {
          const rv = project!.review;
          await api.saveReview(pid, { edits: { ...rv.edits, [cid]: { ...(rv.edits[cid] ?? {}), start: range.start, end: range.end } } });
          await api.render(pid, [cid], rv.options, rv.hooks);
        }
        toast({ kind: "ok", text: t("ce.saved") });
        onDone?.(cid);
        shareChanged();
        onClose();
      } else {
        // 1.2.85: one path in Easy and Pro (the same render, captions, bleeps, layout and sharing)
        const r = await easyApi.newClip(pid, range.start, range.end, texts, nonce.current);
        toast({ kind: "ok", text: t("ce.created") });
        onDone?.(r.clip_id);
        shareChanged();
        setMade({ cid: r.clip_id, ai: r.ai, found: !!r.view });
      }
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
      saving.current = false;
    } finally {
      setBusy(false);
      if (cid) saving.current = false;
    }
  };

  const names = (Object.keys(lim.by) as Target[]).map((p) => TARGET_NAME[p] ?? p);
  const limitName = TARGET_NAME[lim.limited_by as Target] ?? lim.limited_by;
  const maxText = lim.max_s >= 120 && lim.max_s % 60 === 0 ? t("ce.minutes", { n: num(lim.max_s / 60) }) : t("ce.seconds", { n: num(lim.max_s) });

  if (made) {
    return (
      <ClipTexts
        pid={pid}
        cid={made.cid}
        first={made.ai}
        found={made.found}
        top={top}
        onClose={onClose}
        onShare={onShare ? () => {
          onClose();
          onShare(made.cid);
        } : undefined}
      />
    );
  }

  return (
    <>
      <Modal
        title={cid ? t("ce.title_edit") : t("ce.title_new")}
        onClose={tryClose}
        wide
        top={top}
        footer={
          <>
            {!cid && hasSource && !tooShortVideo && (
              <fieldset className="ce-texts" aria-label={t("mc.texts_q")}>
                <label>
                  <input type="radio" name="ce-texts" checked={texts === "ai"} onChange={() => setTexts("ai")} data-testid="ce-texts-ai" /> {t("mc.ai")}
                </label>
                <label>
                  <input type="radio" name="ce-texts" checked={texts === "own"} onChange={() => setTexts("own")} data-testid="ce-texts-own" /> {t("mc.own")}
                </label>
              </fieldset>
            )}
            <button type="button" className="btn btn-ghost" onClick={tryClose}>
              {t("common.cancel")}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              data-testid="ce-save"
              onClick={save}
              disabled={busy || !range || (cid ? !changed : false) || !hasSource || !inLimits}
            >
              {busy ? <span className="spinner" /> : <Icon name={cid ? "check" : "plus"} />} {cid ? t("ce.save") : t("mc.save")}
            </button>
          </>
        }
      >
        {failed ? (
          <p className="danger">{failed}</p>
        ) : !project ? (
          <div className="empty" style={{ padding: 32 }}>
            <span className="spinner" />
          </div>
        ) : sourceGone && !cid ? (
          // 1.2.85: never a broken editor: the full video was deleted (Free up space) or isn't here yet
          <div className="notice notice-warn ce-gone" role="alert" data-testid="ce-no-source">
            <Icon name="alert" />
            <div>
              <div className="notice-title">{project.source_freed ? t("mc.source_deleted") : t("mc.source_missing")}</div>
              <div className="muted">{project.source_freed ? t("mc.source_deleted_hint") : t("mc.source_missing_hint")}</div>
            </div>
          </div>
        ) : !range || !view ? (
          <div className="empty" style={{ padding: 32 }}>
            <span className="spinner" />
          </div>
        ) : (
          <div className="ce-wrap">
            <p className="muted ce-lede">{cid ? t("ce.lede_edit") : t("mc.lede")}</p>
            {tooShortVideo && (
              <p className="notice notice-warn" role="alert" data-testid="ce-too-short">
                <Icon name="alert" /> {t("mc.video_too_short", { n: num(Math.round(duration * 10) / 10), min: num(lim.min_s) })}
              </p>
            )}
            <div className="ce-top">
              <div className="ce-phone">
                <video
                  ref={video}
                  className="ce-src"
                  src={urls.source(pid)}
                  preload="auto"
                  playsInline
                  muted={false}
                  onLoadedMetadata={() => seek(range.start)}
                  onPause={() => setPlaying(false)}
                  onError={() => setSrcErr(true)}
                  aria-hidden="true"
                  tabIndex={-1}
                />
                {clip && (
                  <VerticalPreview video={video} clip={clip} range={range} options={options} facecam={facecam} words={previewWords} lang={project.language} hookText={hookText} fx={fx} brand={null} text={plan?.text ?? null} banner={options.banner ?? ""} bleeps={plan && plan.bleep_mode !== "off" ? plan.bleep_src : null} />
                )}
                <button type="button" className="ce-play" onClick={toggle} aria-pressed={playing} aria-label={playing ? t("ce.pause") : t("ce.play")} data-testid="ce-play">
                  <Icon name={playing ? "pause" : "play"} size={22} />
                </button>
              </div>
              <div className="ce-side">
                <dl className="ce-nums">
                  <div>
                    <dt>
                      <label htmlFor="ce-start-in">{t("ce.start")}</label>
                    </dt>
                    <dd>
                      <TimeInput id="ce-start-in" value={range.start} onCommit={(x) => move("start", x, "typed")} onBad={() => setNote({ kind: "typed", at: Date.now() })} testid="ce-start" />
                    </dd>
                  </div>
                  <div>
                    <dt>
                      <label htmlFor="ce-end-in">{t("ce.end")}</label>
                    </dt>
                    <dd>
                      <TimeInput id="ce-end-in" value={range.end} onCommit={(x) => move("end", x, "typed")} onBad={() => setNote({ kind: "typed", at: Date.now() })} testid="ce-end" />
                    </dd>
                  </div>
                  <div className={inLimits ? "" : "is-bad"}>
                    <dt>{t("ce.length")}</dt>
                    <dd className="mono ce-len" data-testid="ce-length" aria-live="polite">
                      {clock(len).replace(/\.\d$/, "")}
                    </dd>
                  </div>
                </dl>
                <div className="ce-here">
                  <span className="mono ce-now-at" title={t("mc.playhead")}>
                    <Icon name="clock" size={14} /> {clock(now)}
                  </span>
                  <button type="button" className="btn btn-sm" onClick={() => move("start", video.current?.currentTime ?? now, "here")} data-testid="ce-here-start" disabled={!hasSource}>
                    <Icon name="chevron-right" size={14} className="flip-rtl" /> {t("mc.start_here")} <kbd>I</kbd>
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => move("end", video.current?.currentTime ?? now, "here")} data-testid="ce-here-end" disabled={!hasSource}>
                    {t("mc.end_here")} <kbd>O</kbd>
                  </button>
                  <button type="button" className="btn btn-sm btn-primary" onClick={preview} data-testid="ce-preview" disabled={!hasSource}>
                    <Icon name="play" size={14} /> {t("mc.preview")}
                  </button>
                </div>
                <p className="ce-limit muted">
                  <Icon name="clock" size={14} /> {t("mc.limit_note", { min: num(lim.min_s), max: maxText, names: names.join(", ") })}
                </p>
                <div className="ce-note" role="status" aria-live="polite">
                  {note && (
                    <span className={`ce-note-in ${note.kind === "max" ? "is-max" : ""}`} data-testid="ce-note" data-kind={note.kind}>
                      <Icon name="alert" size={14} />{" "}
                      {note.kind === "max"
                        ? t("mc.limit_hit", { max: clock(lim.max_s).replace(/\.\d$/, ""), name: limitName })
                        : note.kind === "min"
                          ? t("ce.min_hit", { min: num(lim.min_s) })
                          : t("mc.bad_time")}
                    </span>
                  )}
                </div>
                {overlaps.length > 0 && (
                  <p className="ce-overlap muted" data-testid="ce-overlap">
                    <Icon name="layers" size={14} /> {t("mc.overlap", {
                      list:
                        overlaps.slice(0, 4).map((o) => (o.manual ? t("mc.badge") : `#${o.rank}`)).join(", ") +
                        (overlaps.length > 4 ? ` ${t("mc.and_more", { n: num(overlaps.length - 4) })}` : ""),
                    })}
                  </p>
                )}
                {!hasSource && <p className="danger">{cid ? t("ce.no_source") : t("mc.source_missing")}</p>}
                {cid && changed && (
                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => opened && (setRange(opened), seek(opened.start))}>
                    <Icon name="refresh" /> {t("ce.undo")}
                  </button>
                )}
                <p className="ce-keys muted">{t("mc.keys")}</p>
              </div>
            </div>
            <Timeline
              duration={duration}
              range={range}
              found={cand ? { start: cand.start, end: cand.end } : null}
              others={others}
              view={view}
              setView={setView}
              now={now}
              hype={hype}
              onMove={move}
              onSeek={seek}
              limitMax={lim.max_s}
            />
            {hasSource && (
              // 1.2.93: the whole match on one strip: jump to a moment, "Use this moment" fills the range
              <MatchTimeline
                embedded
                pid={pid}
                video={video}
                onSeek={(tt) => {
                  seek(tt);
                  if (range && (tt < view[0] || tt > view[1])) setView(viewAround(Math.min(range.start, tt), Math.max(range.end, tt), duration));
                }}
                onClip={(r) => {
                  const m = moveRange("end", r.start, r.end, r.end, limits);
                  setRange({ start: m.start, end: m.end });
                  setView(viewAround(m.start, m.end, duration));
                  seek(m.start);
                }}
                clipLabel={t("tl.use_range")}
                hideClips
              />
            )}
          </div>
        )}
      </Modal>
      {asking && (
        <Modal
          title={t("mc.leave_title")}
          onClose={() => setAsking(false)}
          top
          footer={
            <>
              <button type="button" className="btn" onClick={() => setAsking(false)} data-autofocus data-testid="ce-stay">
                {t("mc.stay")}
              </button>
              <button type="button" className="btn btn-danger" onClick={onClose} data-testid="ce-leave">
                {t("mc.leave")}
              </button>
            </>
          }
        >
          <p style={{ margin: 0 }}>{t("mc.leave_body")}</p>
        </Modal>
      )}
    </>
  );
}

// ---------------------------------------------------------------- a typed time (start / end)

function TimeInput({ id, value, onCommit, onBad, testid }: { id: string; value: number; onCommit: (t: number) => void; onBad: () => void; testid: string }) {
  const [text, setText] = useState(clock(value));
  const [editing, setEditing] = useState(false);
  const commit = () => {
    setEditing(false);
    const x = parseClock(text);
    if (x == null) {
      onBad();
      setText(clock(value));
      return;
    }
    if (Math.abs(x - value) > 0.004) onCommit(x);
    else setText(clock(value));
  };
  return (
    <input
      id={id}
      className="input mono ce-time"
      inputMode="decimal"
      value={editing ? text : clock(value)}
      data-testid={testid}
      onFocus={() => {
        setText(clock(value));
        setEditing(true);
      }}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          (e.target as HTMLInputElement).blur();
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          setText(clock(value));
          setEditing(false);
          (e.target as HTMLInputElement).blur();
        }
      }}
      spellCheck={false}
      autoComplete="off"
    />
  );
}

// ---------------------------------------------------------------- step 2: the texts (1.2.85)

function ClipTexts({
  pid,
  cid,
  first,
  found,
  top,
  onClose,
  onShare,
}: {
  pid: string;
  cid: string;
  first: ClipAiState | null;
  found: boolean;
  top?: boolean;
  onClose: () => void;
  onShare?: () => void;
}) {
  const { t, num } = useI18n();
  const toast = useToast();
  const [ai, setAi] = useState<ClipAiState | null>(first);
  const [aiErr, setAiErr] = useState<string | null>(null);
  const [pv, setPv] = useState<PublishView | null>(null);
  const [f, setF] = useState<{ title: string; description: string; hashtags: string; tags: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const typed = useRef(false);
  const edits = useRef(0); // every key you type: a slow save's answer never overwrites newer typing
  const writing = ai?.state === "writing";

  const fill = useCallback((v: PublishView, force = false) => {
    setPv(v);
    if (typed.current && !force) return;
    const y = v.drafts.youtube;
    setF({ title: y.title, description: y.description, hashtags: y.hashtags.map((h) => `#${h}`).join(" "), tags: y.tags.join(", ") });
  }, []);
  const load = useCallback(
    (force = false) =>
      publishApi
        .view(pid, cid)
        .then((v) => fill(v, force))
        .catch(() => {}),
    [pid, cid, fill],
  );
  useEffect(() => {
    if (found) load(true);
  }, [found, load]);

  // the AI is writing: follow its job; when it ends the fields fill in (unless you typed meanwhile)
  useEffect(() => {
    if (!writing || !ai?.job) return;
    let stop = false;
    const iv = window.setInterval(() => {
      api
        .job(ai.job!)
        .then((j) => {
          if (stop) return;
          if (j.status === "done") {
            setAi(null);
            load(!typed.current);
            shareChanged();
          } else if (j.status === "error" || j.status === "cancelled") {
            setAi(null);
            setAiErr(plainError(j?.error?.message, j?.error?.hint).message || t("mc.ai_failed"));
          }
        })
        .catch(() => {});
    }, 1500);
    return () => {
      stop = true;
      window.clearInterval(iv);
    };
  }, [writing, ai?.job, load, t]);

  const lims = pv?.limits.youtube;
  const max = { title: lims?.title ?? 100, description: lims?.description ?? 5000, tags: lims?.tags ?? 500 };
  const tagsN = f ? tagsLength(splitTags(f.tags)) : 0;
  const over = !!f && (f.title.length > max.title || f.description.length > max.description || tagsN > max.tags);

  const body = (x: NonNullable<typeof f>) => ({
    youtube: {
      title: x.title,
      description: x.description,
      hashtags: x.hashtags.split(/[\s,]+/).map((h) => h.replace(/^#+/, "")).filter(Boolean),
      // tags only when you changed them: the written ones stay "written" (fitted to YouTube's limit at upload)
      ...(splitTags(x.tags).join(",") !== (pv?.drafts.youtube.tags ?? []).join(",") ? { tags: splitTags(x.tags) } : {}),
    },
  });
  const persist = async () => {
    if (!f || !typed.current) return true;
    const at = edits.current;
    try {
      const v = await publishApi.save(pid, cid, { drafts: body(f) });
      if (edits.current === at) fill(v, true);
      else setPv(v);
      shareChanged();
      return true;
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
      return false;
    }
  };
  const set = (k: keyof NonNullable<typeof f>, v: string) => {
    typed.current = true;
    edits.current += 1;
    setF((x) => (x ? { ...x, [k]: v } : x));
  };
  const rewrite = async () => {
    setBusy(true);
    setAiErr(null);
    try {
      const r = await easyApi.writeTexts(pid, cid);
      typed.current = false;
      setAi(r.ai);
      if (r.ai.state === "writing") setF((x) => (x ? { title: "", description: "", hashtags: "", tags: "" } : x));
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };
  const finish = async (share: boolean) => {
    setBusy(true);
    const ok = await persist();
    setBusy(false);
    if (!ok) return;
    if (share && onShare) onShare();
    else onClose();
  };

  return (
    <Modal
      title={t("mc.texts_title")}
      onClose={() => finish(false)}
      wide
      top={top}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={() => finish(false)} disabled={busy} data-testid="mc-done">
            {t("mc.done")}
          </button>
          {found && onShare && (
            <button type="button" className="btn btn-primary" onClick={() => finish(true)} disabled={busy || writing} data-testid="mc-share">
              <Icon name="upload" /> {t("mc.share")}
            </button>
          )}
        </>
      }
    >
      <div className="mc-texts">
        <p className="notice ce-made" role="status">
          <Icon name="check" /> {found ? t("mc.made") : t("mc.made_later")}
        </p>
        {!found ? (
          <p className="muted">{t("mc.texts_later")}</p>
        ) : (
          <>
            <div className="mc-ai" role="status" aria-live="polite" data-testid="mc-ai" data-state={writing ? "writing" : aiErr ? "failed" : ai?.state ?? "idle"}>
              {writing ? (
                <span>
                  <span className="spinner" /> {t("mc.ai_writing")}
                </span>
              ) : aiErr || ai?.state === "unavailable" ? (
                <span className="notice notice-warn">
                  <Icon name="alert" /> {aiErr ? t("mc.ai_failed_with", { why: aiErr }) : ai?.message || t("mc.ai_unavailable")} {t("mc.type_yourself")}
                </span>
              ) : null}
              <button type="button" className="btn btn-sm" onClick={rewrite} disabled={busy || writing} data-testid="mc-rewrite">
                <Icon name="sparkles" size={14} /> {ai?.state === "off" || (!pv?.drafts.youtube.title && !writing) ? t("mc.ai_write") : t("mc.rewrite")}
              </button>
            </div>
            {!f ? (
              <div className="empty" style={{ padding: 24 }}>
                <span className="spinner" />
              </div>
            ) : (
              <div className="mc-fields">
                {!writing && (
                  <TitleOptions
                    pid={pid}
                    cid={cid}
                    choice={pv?.title_choice}
                    onChanged={() =>
                      publishApi
                        .view(pid, cid)
                        .then((v) => {
                          setPv(v); // the tapped option is the title now; your other typed fields stay
                          setF((x) => (x ? { ...x, title: v.drafts.youtube.title } : x));
                        })
                        .catch(() => {})
                    }
                  />
                )}
                <label className="field">
                  <span className="field-label">{t("mc.f_title")}</span>
                  <input className="input" dir="auto" value={f.title} onChange={(e) => set("title", e.target.value)} onBlur={persist} aria-invalid={f.title.length > max.title} data-testid="mc-title" placeholder={writing ? t("mc.ai_writing") : t("mc.f_title_ph")} />
                  <Count n={f.title.length} max={max.title} />
                </label>
                <label className="field">
                  <span className="field-label">{t("mc.f_desc")}</span>
                  <textarea className="input" dir="auto" rows={3} value={f.description} onChange={(e) => set("description", e.target.value)} onBlur={persist} aria-invalid={f.description.length > max.description} data-testid="mc-desc" />
                  <Count n={f.description.length} max={max.description} />
                </label>
                <label className="field">
                  <span className="field-label">{t("mc.f_hashtags")}</span>
                  <input className="input" dir="auto" value={f.hashtags} onChange={(e) => set("hashtags", e.target.value)} onBlur={persist} data-testid="mc-hashtags" placeholder="#..." />
                </label>
                <label className="field">
                  <span className="field-label">{t("mc.yt_tags")}</span>
                  <input className="input" dir="auto" value={f.tags} onChange={(e) => set("tags", e.target.value)} onBlur={persist} aria-invalid={tagsN > max.tags} data-testid="mc-tags" />
                  <Count n={tagsN} max={max.tags} hint={t("mc.tags_hint")} />
                </label>
                {over && (
                  <p className="field-hint warn-text" role="alert" data-testid="mc-over">
                    <Icon name="alert" size={14} /> {t("mc.over")}
                  </p>
                )}
                <p className="field-hint">{t("mc.own_kept", { n: num(max.title) })}</p>
              </div>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}

function Count({ n, max, hint }: { n: number; max: number; hint?: string }) {
  const { t, num } = useI18n();
  return (
    <span className={`field-hint mc-count${n > max ? " warn-text" : ""}`}>
      {n > max ? t("mc.too_long", { n: num(n), max: num(max) }) : `${hint ? `${hint} · ` : ""}${num(n)} / ${num(max)}`}
    </span>
  );
}

// ---------------------------------------------------------------- the timeline

function Timeline({
  duration,
  range,
  found,
  others,
  view,
  setView,
  now,
  hype,
  onMove,
  onSeek,
  limitMax,
}: {
  duration: number;
  range: { start: number; end: number };
  found: { start: number; end: number } | null;
  others: { id: string; rank: number; manual: boolean; start: number; end: number }[];
  view: [number, number];
  setView: (v: [number, number]) => void;
  now: number;
  hype: HypeCurve | null;
  onMove: (h: Handle, t: number) => void;
  onSeek: (t: number) => void;
  limitMax: number;
}) {
  const { t } = useI18n();
  const track = useRef<HTMLDivElement>(null);
  const drag = useRef<{ h: Handle | "seek"; grab: number } | null>(null);
  const [v0, v1] = view;
  const span = Math.max(1, v1 - v0);
  const pct = (x: number) => `${((x - v0) / span) * 100}%`;
  const at = (clientX: number) => {
    const r = track.current!.getBoundingClientRect();
    return v0 + ((clientX - r.left) / Math.max(1, r.width)) * span;
  };
  // a handle near the edge of the view: the view moves on (the clip may grow anywhere in the video)
  const follow = (tt: number) => {
    const edge = span * 0.04;
    if (tt < v0 + edge && v0 > 0) {
      const d = Math.min(v0, span * 0.15);
      setView([v0 - d, v1 - d]);
    } else if (tt > v1 - edge && v1 < duration) {
      const d = Math.min(duration - v1, span * 0.15);
      setView([v0 + d, v1 + d]);
    }
  };
  // the playhead walked out of the view (arrows, playing on): the view follows it
  useEffect(() => {
    if (drag.current || now < 0 || duration <= 0) return;
    if (now < v0 || now > v1) {
      const a = Math.max(0, Math.min(now - span * 0.2, duration - span));
      setView([a, Math.min(duration, a + span)]);
    }
  }, [now]); // eslint-disable-line react-hooks/exhaustive-deps
  const down = (h: Handle | "seek") => (e: ReactPointerEvent) => {
    e.preventDefault();
    e.stopPropagation();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    const tt = at(e.clientX);
    drag.current = { h, grab: h === "move" ? tt - range.start : 0 };
    if (h === "seek") onSeek(tt);
  };
  const moveP = (e: ReactPointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const tt = Math.max(0, Math.min(duration, at(e.clientX)));
    if (d.h === "seek") onSeek(tt);
    else {
      onMove(d.h, d.h === "move" ? tt - d.grab : tt);
      follow(tt);
    }
  };
  const up = () => {
    drag.current = null;
  };
  const key = (h: Handle) => (e: ReactKeyboardEvent) => {
    const step = e.shiftKey ? 5 : 0.5;
    const cur = h === "start" ? range.start : range.end;
    if (e.key === "ArrowLeft" || e.key === "ArrowDown") onMove(h, cur - step);
    else if (e.key === "ArrowRight" || e.key === "ArrowUp") onMove(h, cur + step);
    else return;
    e.preventDefault();
    follow(cur + (e.key === "ArrowLeft" || e.key === "ArrowDown" ? -step : step));
  };
  const zoom = (k: number) => {
    const mid = (range.start + range.end) / 2;
    const w = Math.max(Math.min(duration, (range.end - range.start) * 1.3, 20), Math.min(duration, span * k));
    const a = Math.max(0, Math.min(mid - w / 2, duration - w));
    setView([a, Math.min(duration, a + w)]);
  };
  // the hype curve in view (where the action is), drawn as a soft area
  const area = useMemo(() => {
    if (!hype?.combined?.length) return null;
    const res = hype.resolution_s || 1;
    const i0 = Math.max(0, Math.floor(v0 / res));
    const i1 = Math.min(hype.combined.length - 1, Math.ceil(v1 / res));
    const peak = Math.max(1, ...hype.combined.slice(i0, i1 + 1));
    const pts = [];
    for (let i = i0; i <= i1; i++) pts.push(`${(((i * res - v0) / span) * 1000).toFixed(1)},${(40 - (hype.combined[i] / peak) * 36).toFixed(1)}`);
    return `0,40 ${pts.join(" ")} 1000,40`;
  }, [hype, v0, v1, span]);
  const ticks = useMemo(() => {
    const steps = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800];
    const st = steps.find((s) => span / s <= 8) ?? 3600;
    const out = [];
    for (let x = Math.ceil(v0 / st) * st; x <= v1; x += st) out.push(x);
    return out;
  }, [v0, v1, span]);
  const shown = others.filter((o) => o.end > v0 && o.start < v1);

  return (
    <div className="ce-tl">
      <div className="ce-tl-head">
        <span className="ce-h">{t("ce.track")}</span>
        {others.length > 0 && (
          <span className="ce-legend muted">
            <span className="ce-legend-sw" aria-hidden="true" /> {t("mc.others")}
          </span>
        )}
        <span className="ce-tl-zoom">
          <button type="button" className="btn btn-sm btn-ghost icon-btn" onClick={() => zoom(0.5)} aria-label={t("ce.zoom_in")} title={t("ce.zoom_in")}>
            <Icon name="plus" />
          </button>
          <button type="button" className="btn btn-sm btn-ghost icon-btn" onClick={() => zoom(2)} aria-label={t("ce.zoom_out")} title={t("ce.zoom_out")}>
            <Icon name="minus" />
          </button>
        </span>
      </div>
      {/* the whole video: where the view and the clip are; a click moves the view there */}
      <div
        className="ce-over"
        role="presentation"
        onPointerDown={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const c = ((e.clientX - r.left) / Math.max(1, r.width)) * duration;
          const a = Math.max(0, Math.min(c - span / 2, duration - span));
          setView([a, a + span]);
        }}
        title={t("ce.overview")}
      >
        {others.map((o) => (
          <span key={o.id} className="ce-over-other" style={{ left: `${(o.start / Math.max(1, duration)) * 100}%`, width: `${Math.max(0.3, ((o.end - o.start) / Math.max(1, duration)) * 100)}%` }} />
        ))}
        <span className="ce-over-view" style={{ left: `${(v0 / Math.max(1, duration)) * 100}%`, width: `${(span / Math.max(1, duration)) * 100}%` }} />
        <span className="ce-over-sel" style={{ left: `${(range.start / Math.max(1, duration)) * 100}%`, width: `${Math.max(0.4, ((range.end - range.start) / Math.max(1, duration)) * 100)}%` }} />
      </div>
      <div className="ce-track" ref={track} onPointerDown={down("seek")} onPointerMove={moveP} onPointerUp={up} onPointerCancel={up} data-testid="ce-track">
        {area && (
          <svg className="ce-hype" viewBox="0 0 1000 40" preserveAspectRatio="none" aria-hidden="true">
            <polygon points={area} />
          </svg>
        )}
        {ticks.map((x) => (
          <span key={x} className="ce-tick" style={{ left: pct(x) }}>
            <span className="mono">{clock(x).replace(/\.\d$/, "")}</span>
          </span>
        ))}
        {shown.map((o) => (
          <span
            key={o.id}
            className={`ce-other${o.manual ? " is-manual" : ""}`}
            style={{ left: pct(Math.max(v0, o.start)), width: `${((Math.min(v1, o.end) - Math.max(v0, o.start)) / span) * 100}%` }}
            title={o.manual ? t("mc.badge") : `#${o.rank}`}
            data-testid="ce-other"
          />
        ))}
        {found && (
          <span className="ce-found" style={{ left: pct(found.start), width: `${((found.end - found.start) / span) * 100}%` }} title={t("ce.found_cut")} />
        )}
        <span
          className={`ce-sel${range.end - range.start >= limitMax - 0.05 ? " at-limit" : ""}`}
          style={{ left: pct(range.start), width: `${((range.end - range.start) / span) * 100}%` }}
          onPointerDown={down("move")}
          onPointerMove={moveP}
          onPointerUp={up}
          onPointerCancel={up}
          data-testid="ce-sel"
        />
        {(["start", "end"] as const).map((h) => (
          <span
            key={h}
            className={`ce-handle ce-handle-${h}`}
            style={{ left: pct(h === "start" ? range.start : range.end) }}
            role="slider"
            tabIndex={0}
            aria-label={t(h === "start" ? "ce.handle_start" : "ce.handle_end")}
            aria-valuemin={0}
            aria-valuemax={Math.round(duration)}
            aria-valuenow={Math.round(h === "start" ? range.start : range.end)}
            aria-valuetext={clock(h === "start" ? range.start : range.end)}
            data-testid={`ce-handle-${h}`}
            onPointerDown={down(h)}
            onPointerMove={moveP}
            onPointerUp={up}
            onPointerCancel={up}
            onKeyDown={key(h)}
          />
        ))}
        {now >= v0 && now <= v1 && <span className="ce-now" style={{ left: pct(now) }} aria-hidden="true" />}
      </div>
    </div>
  );
}
