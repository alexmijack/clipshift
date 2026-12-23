// 1.2.90 Swipe to pick: a match's clips in 30 seconds. One card at a time, full screen, the 9:16 video
// playing with sound as it will be shared (the rendered Short: facecam layout, captions, bleeps).
// 1.2.93: a clip without a video plays as the live preview (LiveClip: the render plan drawn live from the
// source video - same cut, captions, banner, graphics and bleeps), never the raw wide video.
//   right = pick (to share), left = skip (only a mark: nothing is deleted), up = the 3 title options
//   mouse drag, touch, keys (→ ← ↑, Ctrl+Z, Space, M, Esc) and buttons do the same things
// Every decision is saved at once (web/deck.py), so leaving half-way keeps them and the deck opens where
// you stopped. Undo (Ctrl+Z, many steps). The end: "5 picked, 6 skipped" and one Share button that opens
// the normal share sheet. A swipe never starts a render. The next 2 cards are mounted with their videos
// preloading, so the next clip plays at once. Drag moves the card through the DOM (no React render per
// pointer move): transforms only, 60 fps. Reduced / off motion: a short fade, no flight.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ApiError, easyApi, urls } from "../api";
import { useI18n } from "../i18n";
import { useMotion } from "../motion";
import { deckApi, type Deck, type DeckDecision } from "../share";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import { ChangeTitlesButton } from "./TitleOptions";
import LiveClip from "./LiveClip";
import { ScoreBadge } from "./ScoreWhy";
import "../swipe.css";

type Card = Deck["cards"][number];
type Dir = 1 | -1;

const PICK_AT = 0.28; // of the card width: a drag past this decides
const FLICK = 0.55; // px / ms: a fast flick decides from a shorter drag
const UP_AT = 90; // px up: opens the title options
const FLY_MS = 320;
const FADE_MS = 140;
const PRELOAD = 2; // cards after the current one that are mounted and buffering

function clock(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export default function SwipeDeck({
  pid,
  onClose,
  onShare,
}: {
  pid: string;
  onClose: () => void;
  /** the summary's Share: the normal share sheet with the picked clips */
  onShare: (clipIds: string[]) => void;
}) {
  const { t, num } = useI18n();
  const toast = useToast();
  const motion = useMotion();
  const [deck, setDeck] = useState<Deck | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [dec, setDec] = useState<Record<string, DeckDecision | null>>({});
  const [log, setLog] = useState<string[]>([]);
  // cards flying away (several when you swipe fast: a key press during a flight is never lost)
  const [fly, setFly] = useState<{ cid: string; dir: Dir }[]>([]);
  const [back, setBack] = useState<{ cid: string; dir: Dir } | null>(null);
  const [titles, setTitles] = useState(false);
  const [muted, setMuted] = useState(false);
  const [paused, setPaused] = useState(false);
  const [titleOver, setTitleOver] = useState<Record<string, { text: string; pick: number }>>({});
  // 1.2.94: a score changed in the score panel (a tap on its suggestion, "Score it"): this card only, the deck keeps its order
  const [scoreOver, setScoreOver] = useState<Record<string, number | null>>({});
  const box = useRef<HTMLDivElement>(null);
  const els = useRef<Record<string, HTMLDivElement | null>>({});
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const drag = useRef<{ id: number; x: number; y: number; t: number; dx: number; dy: number; raf: number; onBtn?: boolean; captured?: boolean } | null>(null);

  const load = useCallback(() => {
    deckApi
      .get(pid)
      .then((d) => {
        setDeck(d);
        setDec(Object.fromEntries(d.cards.map((c) => [c.id, c.decision])));
        setLog(d.log);
      })
      .catch((e) => setFailed(e instanceof ApiError ? e.message : String(e)));
  }, [pid]);
  useEffect(() => load(), [load]);

  useEffect(() => {
    // keyboard and screen-reader focus go into the deck, and back where they were afterwards
    const prev = document.activeElement as HTMLElement | null;
    box.current?.focus();
    document.documentElement.classList.add("swp-open");
    return () => {
      document.documentElement.classList.remove("swp-open");
      prev?.focus?.();
    };
  }, []);

  const cards = useMemo(() => deck?.cards ?? [], [deck]);
  const idx = cards.findIndex((c) => !dec[c.id]);
  const current = idx >= 0 ? cards[idx] : null;
  const picked = cards.filter((c) => dec[c.id] === "pick");
  const skipped = cards.filter((c) => dec[c.id] === "skip").length;
  const done = !!deck && !current;
  const fast = motion !== "full";

  /** server calls one after the other, in the order of the swipes (the undo log stays right) */
  const send = (fn: () => Promise<unknown>) => {
    queue.current = queue.current.then(fn).catch((e) => {
      toast({ kind: "err", text: e instanceof ApiError ? e.message : t("swipe.save_failed"), hint: e instanceof ApiError ? e.hint : undefined });
      load();
    });
  };

  const decide = (what: DeckDecision) => {
    if (!current) return;
    const cid = current.id;
    const dir: Dir = what === "pick" ? 1 : -1;
    const el = els.current[cid];
    setTitles(false);
    if (el) {
      const d = drag.current;
      const w = window.innerWidth;
      if (motion === "off") el.style.opacity = "0";
      else if (fast) {
        el.style.transition = `opacity ${FADE_MS}ms linear`;
        el.style.opacity = "0";
      } else {
        const fromY = d ? d.dy : 0;
        el.style.transition = `transform ${FLY_MS}ms cubic-bezier(0.3, 0.6, 0.35, 1), opacity ${FLY_MS}ms ease-in`;
        el.style.transform = `translate3d(${dir * (w * 0.75 + 200)}px, ${fromY + 40}px, 0) rotate(${dir * 22}deg)`;
        el.style.opacity = "0.2";
      }
    }
    drag.current = null;
    setFly((f) => [...f.filter((x) => x.cid !== cid), { cid, dir }]);
    setDec((m) => ({ ...m, [cid]: what }));
    setLog((l) => [...l.filter((x) => x !== cid), cid]);
    send(() => deckApi.decide(pid, cid, what));
    window.setTimeout(() => setFly((f) => f.filter((x) => x.cid !== cid)), motion === "off" ? 0 : fast ? FADE_MS + 20 : FLY_MS + 20);
  };

  const undo = () => {
    const cid = log[log.length - 1];
    if (!cid) return;
    const was = dec[cid];
    setFly((f) => f.filter((x) => x.cid !== cid));
    setTitles(false);
    setLog((l) => l.slice(0, -1));
    setDec((m) => ({ ...m, [cid]: null }));
    setBack({ cid, dir: was === "pick" ? 1 : -1 });
    send(() => deckApi.undo(pid));
  };

  // the card that came back with Undo flies in from the side it left to
  useLayoutEffect(() => {
    if (!back) return;
    const el = els.current[back.cid];
    if (!el) return;
    el.style.transition = "none";
    if (fast) el.style.opacity = "0";
    else el.style.transform = `translate3d(${back.dir * (window.innerWidth * 0.75 + 200)}px, 40px, 0) rotate(${back.dir * 22}deg)`;
    void el.offsetWidth; // the start position is laid out before the transition starts
    el.style.transition = fast ? `opacity ${FADE_MS}ms linear` : `transform ${FLY_MS + 60}ms cubic-bezier(0.2, 0.9, 0.3, 1.05)`;
    el.style.transform = "";
    el.style.opacity = "";
    setBack(null);
  }, [back, fast]);

  const pickTitle = async (c: Card, i: number) => {
    const opt = c.title_choice?.options[i];
    if (!opt) return;
    setTitleOver((m) => ({ ...m, [c.id]: { text: opt.text, pick: i } }));
    try {
      const r = await easyApi.pickTitle(pid, c.id, i);
      setTitleOver((m) => ({ ...m, [c.id]: { text: r.title, pick: r.title_choice.pick ?? i } }));
      window.setTimeout(() => setTitles(false), fast ? 0 : 260);
    } catch (e) {
      setTitleOver((m) => {
        const n = { ...m };
        delete n[c.id];
        return n;
      });
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    }
  };

  // ---------------------------------------------------------------- keys
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      // a dialog above the deck, or the score panel (1.2.94: its Esc closes only the panel)
      if (document.querySelector('[aria-modal="true"]:not(.swp), .scw-panel')) return;
      const k = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && k === "z") {
        e.preventDefault();
        undo();
      } else if (e.ctrlKey || e.metaKey || e.altKey) return;
      else if (e.key === "Escape") titles ? setTitles(false) : onClose();
      else if (titles && current && ["1", "2", "3", "4", "5"].includes(e.key) && Number(e.key) <= (current.title_choice?.options?.length ?? 0)) pickTitle(current, Number(e.key) - 1);
      else if (e.key === "ArrowRight") decide("pick");
      else if (e.key === "ArrowLeft") decide("skip");
      else if (e.key === "ArrowUp") current && hasTitles(current) && setTitles((v) => !v);
      else if (e.key === "ArrowDown") setTitles(false);
      else if (e.key === " " && !(e.target instanceof HTMLButtonElement)) setPaused((p) => !p);
      else if (k === "m") setMuted((m) => !m);
      else return;
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener("keydown", on, true);
    return () => window.removeEventListener("keydown", on, true);
  });

  // ---------------------------------------------------------------- drag (mouse + touch + pen)
  const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
    // 1.2.99: "Tap for sound" sits in the middle of the card, where a drag starts: a drag may start on it (a tap
    // still turns the sound on); every other button keeps its own press
    const btn = (e.target as HTMLElement).closest("button");
    if (e.button > 0 || (btn && !btn.classList.contains("swp-unmute"))) return;
    drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, t: performance.now(), dx: 0, dy: 0, raf: 0, onBtn: !!btn };
    if (btn) return; // captured only once it moves: a tap must reach the button's click
    e.currentTarget.setPointerCapture?.(e.pointerId);
    e.currentTarget.style.transition = "none";
  };
  const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    d.dx = e.clientX - d.x;
    d.dy = e.clientY - d.y;
    if (d.onBtn && !d.captured) {
      if (Math.hypot(d.dx, d.dy) < 6) return;
      d.captured = true; // a real drag that began on "Tap for sound": the card takes it over
      e.currentTarget.setPointerCapture?.(e.pointerId);
      e.currentTarget.style.transition = "none";
    }
    if (d.raf) return;
    const el = e.currentTarget;
    d.raf = requestAnimationFrame(() => {
      if (!drag.current) return;
      drag.current.raf = 0;
      const { dx, dy } = drag.current;
      const w = el.offsetWidth || 1;
      el.style.transform = fast ? `translate3d(${dx * 0.35}px, 0, 0)` : `translate3d(${dx}px, ${dy * 0.35}px, 0) rotate(${dx / 18}deg)`;
      el.style.setProperty("--swp-p", String(Math.max(-1, Math.min(1, dx / (w * PICK_AT)))));
      el.style.setProperty("--swp-up", String(Math.max(0, Math.min(1, -dy / UP_AT)) * (Math.abs(dy) > Math.abs(dx) ? 1 : 0)));
    });
  };
  const onUp = (e: React.PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    if (d.raf) cancelAnimationFrame(d.raf);
    const el = e.currentTarget;
    const w = el.offsetWidth || 1;
    const speed = Math.abs(d.dx) / Math.max(1, performance.now() - d.t);
    const moved = Math.hypot(d.dx, d.dy);
    el.style.setProperty("--swp-p", "0");
    el.style.setProperty("--swp-up", "0");
    if (Math.abs(d.dx) > w * PICK_AT || (speed > FLICK && Math.abs(d.dx) > 40)) {
      decide(d.dx > 0 ? "pick" : "skip");
      return;
    }
    drag.current = null;
    el.style.transition = fast ? "transform 120ms ease-out" : "transform 420ms cubic-bezier(0.34, 1.4, 0.64, 1)";
    el.style.transform = "";
    if (-d.dy > UP_AT && Math.abs(d.dy) > Math.abs(d.dx) && current && hasTitles(current)) setTitles(true);
    else if (moved < 6 && !d.onBtn) setPaused((p) => !p); // a tap: pause / play (a tap on "Tap for sound" only unmutes)
  };

  // ---------------------------------------------------------------- render
  const shown: { c: Card; depth: number }[] = [];
  for (const f of fly) {
    const fc = cards.find((c) => c.id === f.cid);
    if (fc && dec[fc.id]) shown.push({ c: fc, depth: -1 });
  }
  // 1.2.99: the card that newly joins the back of the stack mounts once the fly-out is over: its live preview
  // (fetch + loading and seeking the source video) cost 40-60 ms frames in the middle of the fly-out. The next card
  // is already mounted and buffered, so it still plays at once.
  const preload = fly.length && !fast ? PRELOAD - 1 : PRELOAD;
  if (idx >= 0) cards.slice(idx, idx + 1 + preload).forEach((c, i) => shown.push({ c, depth: i }));
  // same DOM order every time (the flying card on top), so a video element is never re-created
  const order = [...shown].sort((a, b) => b.depth - a.depth);
  const pos = Math.min(cards.length, (idx >= 0 ? idx : cards.length) + 1);

  return createPortal(
    <div
      className={`swp${fast ? " swp-calm" : ""}`}
      role="dialog"
      aria-modal="true"
      aria-label={t("swipe.title")}
      tabIndex={-1}
      ref={box}
      data-testid="swipe-deck"
    >
      <div className="swp-top">
        <button className="btn btn-ghost icon-btn swp-close" onClick={onClose} aria-label={t("common.close")} title={`${t("common.close")} (Esc)`}>
          <Icon name="x" size={18} />
        </button>
        <div className="swp-progress" aria-live="polite">
          <span className="swp-count mono" data-testid="swipe-count">
            {done ? t("swipe.all_done") : `${num(pos)} / ${num(cards.length)}`}
          </span>
          <span className="swp-bar" aria-hidden="true">
            <span style={{ transform: `scaleX(${cards.length ? (idx >= 0 ? idx : cards.length) / cards.length : 0})` }} />
          </span>
        </div>
        <button className="btn btn-ghost swp-undo-top" onClick={undo} disabled={!log.length} title={`${t("swipe.undo")} (Ctrl+Z)`} data-testid="swipe-undo">
          <Icon name="refresh" className="icon flip-x" /> <span className="swp-undo-label">{t("swipe.undo")}</span>
        </button>
      </div>

      {failed ? (
        <div className="swp-stage">
          <div className="notice notice-danger" role="alert">
            <Icon name="alert" /> {failed}
          </div>
        </div>
      ) : !deck ? (
        <div className="swp-stage" aria-busy="true">
          <span className="spinner" />
        </div>
      ) : !cards.length ? (
        <div className="swp-stage">
          <div className="swp-end">
            <Icon name="check" size={34} />
            <h2 className="swp-end-title">{t("swipe.empty_title")}</h2>
            <p className="muted">{t("swipe.empty_body")}</p>
            <button className="btn btn-primary btn-lg" onClick={onClose}>
              {t("common.close")}
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="swp-stage">
            <div className="swp-deck" data-testid="swipe-stack">
              {order.map(({ c, depth }) => (
                <DeckCard
                  key={c.id}
                  pid={pid}
                  card={c.id in scoreOver ? { ...c, viral_score: scoreOver[c.id], scored: c.manual ? scoreOver[c.id] != null : c.scored } : c}
                  title={titleOver[c.id]?.text ?? c.title}
                  depth={depth}
                  active={depth === 0 && !titles && !paused}
                  muted={muted}
                  setRef={(el) => (els.current[c.id] = el)}
                  onDown={depth === 0 ? onDown : undefined}
                  onMove={depth === 0 ? onMove : undefined}
                  onUp={depth === 0 ? onUp : undefined}
                  onTitles={depth === 0 && hasTitles(c) ? () => setTitles((v) => !v) : undefined}
                  paused={depth === 0 && paused}
                  onUnmute={() => setMuted(false)}
                  onMutedByBrowser={() => setMuted(true)}
                  onScoreChanged={(s) => setScoreOver((m) => ({ ...m, [c.id]: s }))}
                />
              ))}
              {done && !fly.length && (
                <Summary
                  picked={picked.length}
                  skipped={skipped}
                  pid={pid}
                  cards={picked}
                  onShare={() => onShare(picked.map((c) => c.id))}
                  onAgain={() => {
                    send(() => deckApi.again(pid).then(load));
                  }}
                  onClose={onClose}
                />
              )}
              {titles && current && (
                <div className="swp-titles" role="group" aria-label={t("swipe.titles")} data-testid="swipe-titles">
                  <div className="swp-titles-head">
                    <b>{t("swipe.titles")}</b>
                    <ChangeTitlesButton
                      pid={pid}
                      cid={current.id}
                      onChanged={() => {
                        const id = current.id;
                        setTitleOver((m) => {
                          const n = { ...m };
                          delete n[id];
                          return n;
                        });
                        load();
                      }}
                      label
                      testid="swipe-title-change"
                    />
                    <button className="btn btn-ghost icon-btn btn-sm" onClick={() => setTitles(false)} aria-label={t("common.close")}>
                      <Icon name="chevron-down" />
                    </button>
                  </div>
                  {(current.title_choice?.options ?? []).slice(0, 5).map((o, i) => {
                    const on = (titleOver[current.id]?.pick ?? current.title_choice?.pick) === i;
                    return (
                      <button key={i} className={`swp-topt${on ? " on" : ""}`} aria-pressed={on} onClick={() => pickTitle(current, i)} dir="auto">
                        <kbd>{i + 1}</kbd>
                        <span className="swp-topt-text">{o.text}</span>
                        {on && <Icon name="check" />}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          <div className="swp-actions">
            {!done && (
              <>
                <button className="swp-btn skip" onClick={() => decide("skip")} aria-label={t("swipe.skip")} title={`${t("swipe.skip")} (←)`} data-testid="swipe-skip">
                  <Icon name="x" size={28} />
                  <span>{t("swipe.skip")}</span>
                </button>
                <button
                  className="swp-btn small"
                  onClick={() => setTitles((v) => !v)}
                  disabled={!current || !hasTitles(current)}
                  aria-expanded={titles}
                  title={`${t("swipe.titles")} (↑)`}
                  data-testid="swipe-titles-btn"
                >
                  <Icon name="chevron-up" size={22} />
                  <span>{t("swipe.titles_short")}</span>
                </button>
                <button className="swp-btn small" onClick={() => setMuted((m) => !m)} aria-pressed={muted} title={`${muted ? t("swipe.sound_on") : t("swipe.sound_off")} (M)`}>
                  <Icon name={muted ? "volume-x" : "volume"} size={20} />
                  <span>{muted ? t("swipe.sound_on_short") : t("swipe.sound_off_short")}</span>
                </button>
                <button className="swp-btn pick" onClick={() => decide("pick")} aria-label={t("swipe.pick")} title={`${t("swipe.pick")} (→)`} data-testid="swipe-pick">
                  <Icon name="check" size={28} />
                  <span>{t("swipe.pick")}</span>
                </button>
              </>
            )}
          </div>
          <p className="swp-hint muted">{done ? "" : t("swipe.hint")}</p>
        </>
      )}
    </div>,
    document.body,
  );
}

function hasTitles(c: Card): boolean {
  return (c.title_choice?.options.length ?? 0) >= 2;
}

function DeckCard({
  pid,
  card,
  title,
  depth,
  active,
  paused,
  muted,
  setRef,
  onDown,
  onMove,
  onUp,
  onTitles,
  onUnmute,
  onMutedByBrowser,
  onScoreChanged,
}: {
  pid: string;
  card: Card;
  title: string;
  depth: number;
  active: boolean;
  paused: boolean;
  muted: boolean;
  setRef: (el: HTMLDivElement | null) => void;
  onDown?: (e: React.PointerEvent<HTMLDivElement>) => void;
  onMove?: (e: React.PointerEvent<HTMLDivElement>) => void;
  onUp?: (e: React.PointerEvent<HTMLDivElement>) => void;
  onTitles?: () => void;
  onUnmute: () => void;
  onMutedByBrowser: () => void;
  onScoreChanged: (score: number | null) => void;
}) {
  const { t, num } = useI18n();
  const v = useRef<HTMLVideoElement>(null);
  const [blocked, setBlocked] = useState(false);
  const kind = card.video.kind;
  const src = kind === "clip" ? urls.clip(pid, card.id, card.video.stamp) : null;
  const poster = kind === "clip" ? urls.clipPoster(pid, card.id, card.video.stamp) : undefined;

  useEffect(() => {
    const el = v.current;
    if (!el) return;
    el.muted = muted;
  }, [muted]);

  useEffect(() => {
    const el = v.current;
    if (!el) return;
    if (!active) {
      el.pause();
      return;
    }
    el.muted = muted;
    el.play().catch((e: DOMException) => {
      if (e?.name !== "NotAllowedError") return; // 1.2.99: an interrupted play() (AbortError) is not a sound block
      // the browser allows sound only after a click: play muted and show "Tap for sound"
      el.muted = true;
      setBlocked(true);
      onMutedByBrowser();
      el.play().catch(() => {});
    });
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps

  const score = card.viral_score;
  return (
    <div
      ref={setRef}
      className={`swp-card depth-${depth < 0 ? "fly" : depth}`}
      data-cid={card.id}
      data-depth={depth}
      onPointerDown={onDown}
      onPointerMove={onMove}
      onPointerUp={onUp}
      onPointerCancel={onUp}
      aria-hidden={depth !== 0 ? true : undefined}
      aria-label={depth === 0 ? title : undefined}
    >
      <div className="swp-media">
        {src ? (
          <video
            ref={v}
            className="swp-video"
            src={src}
            poster={poster}
            preload="auto"
            playsInline
            loop
            data-testid={depth === 0 ? "swipe-video" : undefined}
          />
        ) : kind === "source" ? (
          <LiveClip
            pid={pid}
            cid={card.id}
            start={card.start}
            end={card.end}
            playing={active}
            muted={muted}
            testid={depth === 0 ? "swipe-live" : undefined}
            title={title || t("swipe.no_title")}
            noteClass="swp-note"
            onBlocked={() => {
              setBlocked(true);
              onMutedByBrowser();
            }}
          />
        ) : (
          <div className="swp-novideo">
            <Icon name="film" size={34} />
          </div>
        )}
      </div>
      <span className="swp-tint pick" aria-hidden="true" />
      <span className="swp-tint skip" aria-hidden="true" />
      <span className="swp-stamp pick" aria-hidden="true">
        {t("swipe.pick")}
      </span>
      <span className="swp-stamp skip" aria-hidden="true">
        {t("swipe.skip")}
      </span>
      <div className="swp-meta">
        {/* 1.2.94: the score opens "Why this score?" (nothing is asked while it is closed); a clip made by
            hand keeps its badge until "Score it" */}
        {depth === 0 ? (
          <ScoreBadge
            pid={pid}
            cid={card.id}
            score={score}
            manual={card.manual}
            scored={card.scored}
            className={card.manual && !card.scored ? "swp-chip" : "swp-chip gold"}
            icon="sparkles"
            manualLabel={t("manual.badge")}
            testid={card.manual && !card.scored ? "swipe-manual" : "swipe-score"}
            onChanged={onScoreChanged}
          />
        ) : (
          <>
            {score != null && !(card.manual && !card.scored) && (
              <span className="swp-chip gold">
                <Icon name="sparkles" size={12} /> {num(score)}
              </span>
            )}
            {card.manual && !card.scored && <span className="swp-chip">{t("manual.badge")}</span>}
          </>
        )}
        <span className="swp-chip mono">{clock(card.duration)}</span>
      </div>
      {paused && depth === 0 && (
        <span className="swp-paused" aria-hidden="true">
          <Icon name="play" size={34} />
        </span>
      )}
      {blocked && muted && depth === 0 && (
        <button
          className="swp-unmute"
          onClick={() => {
            setBlocked(false);
            onUnmute();
            if (v.current) {
              v.current.muted = false;
              v.current.play().catch(() => {});
            }
          }}
        >
          <Icon name="volume" /> {t("swipe.tap_sound")}
        </button>
      )}
      <div className="swp-caption">
        <p className="swp-title" dir="auto" data-testid={depth === 0 ? "swipe-card-title" : undefined}>
          {title || t("swipe.no_title")}
        </p>
        {onTitles && (
          <button className="swp-more" onClick={onTitles}>
            <Icon name="chevron-up" size={14} /> {t("swipe.titles_short")}
          </button>
        )}
      </div>
    </div>
  );
}

function Summary({
  picked,
  skipped,
  pid,
  cards,
  onShare,
  onAgain,
  onClose,
}: {
  picked: number;
  skipped: number;
  pid: string;
  cards: Card[];
  onShare: () => void;
  onAgain: () => void;
  onClose: () => void;
}) {
  const { t, num } = useI18n();
  const go = useRef<HTMLButtonElement>(null);
  useEffect(() => go.current?.focus(), []);
  return (
    <div className="swp-end" data-testid="swipe-summary">
      <div className="swp-end-icon">
        <Icon name="check" size={30} />
      </div>
      <h2 className="swp-end-title" data-testid="swipe-summary-text">
        {t("swipe.summary_picked", { n: num(picked) })} · {t("swipe.summary_skipped", { n: num(skipped) })}
      </h2>
      {cards.length > 0 && (
        <div className="swp-end-strip" aria-hidden="true">
          {cards.slice(0, 6).map((c) => (
            <img key={c.id} src={c.video.kind !== "none" ? urls.clipPoster(pid, c.id, c.video.kind === "clip" ? c.video.stamp : `${c.start}-${c.end}`, 160) : undefined} alt="" />
          ))}
          {cards.length > 6 && <span className="swp-end-more">+{num(cards.length - 6)}</span>}
        </div>
      )}
      <p className="muted swp-end-body">{picked ? t("swipe.summary_body") : t("swipe.summary_none")}</p>
      <button ref={go} className="btn btn-primary btn-lg swp-share" onClick={onShare} disabled={!picked} data-testid="swipe-share">
        <Icon name="upload" /> {t("swipe.share", { n: num(picked) })}
      </button>
      <div className="swp-end-row">
        <button className="btn btn-ghost" onClick={onAgain} data-testid="swipe-again">
          <Icon name="repeat" /> {t("swipe.again")}
        </button>
        <button className="btn btn-ghost" onClick={onClose}>
          {t("common.close")}
        </button>
      </div>
    </div>
  );
}
