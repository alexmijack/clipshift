// 1.2.94 "Why this score?": the score badge (Share board card, Quick pick, share sheet) opens a small panel
// with the parts the score is made of (backend scorewhy.py: the same numbers the analysis added up), a
// one-line summary built from those parts, the strongest signals and at most one tap that really raises the
// score (the card's own trim / extend button). A clip made by hand keeps its "Manual" badge; its panel offers
// "Score it" (the same parts).
//
// Nothing is asked or drawn while the panel is closed (the badge is a plain button): the Quick pick deck
// keeps its frame time. The panel is a portal with fixed position, so a card's overflow never cuts it.
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ApiError, easyApi } from "../api";
import { useI18n } from "../i18n";
import { isTrim, partName, scoreApi, summaryLine, type ScorePart, type ScoreWhy } from "../scorewhy";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import "../scorewhy.css";

interface Props {
  pid: string;
  cid: string;
  score: number | null;
  manual?: boolean;
  scored?: boolean | null;
  /** the badge's own look (the card's existing classes) */
  className: string;
  /** "zap" on the board, "sparkles" in Quick pick */
  icon?: string;
  /** label of the manual badge (the board says "Manual", Quick pick "Yours") */
  manualLabel?: string;
  testid?: string;
  /** after "Score it" or an applied suggestion, with the new score: the card / board updates */
  onChanged?: (score: number | null) => void;
}

const HOVER_OPEN_MS = 280;
const HOVER_CLOSE_MS = 220;
const POLL_MS = 3000;

export function ScoreBadge({ pid, cid, score, manual, scored, className, icon = "zap", manualLabel, testid, onChanged }: Props) {
  const { t, num } = useI18n();
  const [open, setOpen] = useState(false);
  const pinned = useRef(false);
  const btn = useRef<HTMLButtonElement>(null);
  const timer = useRef<number | null>(null);
  const panelId = useId();
  const showManual = !!manual && !scored;

  const clear = () => {
    if (timer.current != null) window.clearTimeout(timer.current);
    timer.current = null;
  };
  useEffect(() => clear, []);
  const hoverable = () => typeof window !== "undefined" && window.matchMedia?.("(hover: hover) and (pointer: fine)").matches;

  const enter = () => {
    if (!hoverable() || pinned.current) return;
    clear();
    timer.current = window.setTimeout(() => setOpen(true), open ? 0 : HOVER_OPEN_MS);
  };
  const leave = () => {
    if (!hoverable() || pinned.current) return;
    clear();
    timer.current = window.setTimeout(() => setOpen(false), HOVER_CLOSE_MS);
  };
  const close = useCallback((focusBack = false) => {
    pinned.current = false;
    clear();
    setOpen(false);
    if (focusBack) btn.current?.focus();
  }, []);

  if (!showManual && score == null) return null;
  const label = showManual ? t("scw.manual_aria") : t("scw.badge_aria", { n: num(Math.round(score ?? 0)) });
  return (
    <>
      <button
        ref={btn}
        type="button"
        className={`${className} scw-badge`}
        aria-label={label}
        title={label}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-haspopup="dialog"
        data-testid={testid}
        data-scw-cid={cid}
        // the Quick pick card is dragged with the pointer: a tap on the badge is not a swipe
        onPointerDown={(e) => e.stopPropagation()}
        onClick={(e) => {
          e.stopPropagation();
          clear();
          if (open && pinned.current) close();
          else {
            pinned.current = true;
            setOpen(true);
          }
        }}
        onMouseEnter={enter}
        onMouseLeave={leave}
      >
        {showManual ? (
          <>
            <Icon name="scissors" size={12} /> {manualLabel ?? t("mc.badge")}
          </>
        ) : (
          <>
            <Icon name={icon} size={12} /> {num(Math.round(score ?? 0))}
          </>
        )}
      </button>
      {open && (
        <ScorePanel
          id={panelId}
          pid={pid}
          cid={cid}
          anchor={btn}
          onClose={close}
          onEnter={() => {
            clear();
          }}
          onLeave={leave}
          onChanged={onChanged}
        />
      )}
    </>
  );
}

function ScorePanel({
  id,
  pid,
  cid,
  anchor,
  onClose,
  onEnter,
  onLeave,
  onChanged,
}: {
  id: string;
  pid: string;
  cid: string;
  anchor: React.RefObject<HTMLButtonElement | null>;
  onClose: (focusBack?: boolean) => void;
  onEnter: () => void;
  onLeave: () => void;
  onChanged?: (score: number | null) => void;
}) {
  const { t, num } = useI18n();
  const toast = useToast();
  const [why, setWhy] = useState<ScoreWhy | null>(null);
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState(false); // "Score it" started the clip's analysis
  const [pos, setPos] = useState<{ left: number; top: number; width: number } | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const titleId = `${id}-t`;

  const load = useCallback(
    () =>
      scoreApi
        .why(pid, cid)
        .then((w) => {
          setWhy(w);
          return w;
        })
        .catch((e) => {
          if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
          return null;
        }),
    [pid, cid, toast],
  );
  useEffect(() => {
    load();
  }, [load]);

  // "Score it" ran the clip's analysis: look again every few seconds while the panel is open
  useEffect(() => {
    if (!waiting) return;
    const h = window.setInterval(() => {
      load().then((w) => {
        if (w?.available) {
          setWaiting(false);
          onChanged?.(w.score ?? null);
        }
      });
    }, POLL_MS);
    return () => window.clearInterval(h);
  }, [waiting, load, onChanged]);

  // place it under the badge (above when there is no room), inside the window
  const place = useCallback(() => {
    const a = anchor.current?.getBoundingClientRect();
    if (!a) return;
    const vw = document.documentElement.clientWidth;
    const vh = window.innerHeight;
    const width = Math.min(320, vw - 16);
    const h = ref.current?.offsetHeight ?? 280;
    const rtl = document.documentElement.dir === "rtl";
    let left = rtl ? a.left : a.right - width;
    left = Math.max(8, Math.min(left, vw - width - 8));
    let top = a.bottom + 6;
    if (top + h > vh - 8 && a.top - 6 - h >= 8) top = a.top - 6 - h;
    top = Math.max(8, Math.min(top, vh - h - 8));
    setPos({ left, top, width });
  }, [anchor]);
  useLayoutEffect(() => {
    place();
  }, [place, why, busy, waiting]);
  useEffect(() => {
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [place]);

  // Esc closes the panel only (not the deck / dialog behind it); a click outside closes it
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      // immediate: the Quick pick deck listens on window too; React may remove the panel between two listeners
      // of the same event, so the deck must never see this Esc (it would close the deck)
      e.stopImmediatePropagation();
      onClose(true);
    };
    const down = (e: PointerEvent) => {
      const n = e.target as Node;
      if (ref.current?.contains(n) || anchor.current?.contains(n)) return;
      onClose();
    };
    window.addEventListener("keydown", key, true);
    document.addEventListener("pointerdown", down, true);
    return () => {
      window.removeEventListener("keydown", key, true);
      document.removeEventListener("pointerdown", down, true);
    };
  }, [onClose, anchor]);

  const scoreIt = async () => {
    setBusy(true);
    try {
      const w = await scoreApi.scoreIt(pid, cid);
      setWhy(w);
      if (w.job && !w.available) setWaiting(true);
      else onChanged?.(w.score ?? null);
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };
  const apply = async () => {
    const s = why?.suggestion;
    if (!s) return;
    setBusy(true);
    try {
      await easyApi.nudge(pid, cid, s.action); // the card's own trim / extend button
      const w = await load();
      onChanged?.(w?.score ?? null);
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };

  const parts = why?.parts ?? [];
  const length = parts.find((p) => p.key === "length");
  const sug = why?.suggestion;
  return createPortal(
    <div
      ref={ref}
      id={id}
      className="scw-panel"
      role="dialog"
      aria-labelledby={titleId}
      data-testid="scw-panel"
      style={pos ? { left: pos.left, top: pos.top, width: pos.width } : { visibility: "hidden" }}
      onPointerDown={(e) => e.stopPropagation()}
      onClick={(e) => e.stopPropagation()}
      onMouseEnter={onEnter}
      onMouseLeave={onLeave}
    >
      <div className="scw-head">
        <h3 id={titleId} className="scw-title">
          {why?.available && why.score != null ? t("scw.title", { n: num(why.score) }) : t("scw.title_plain")}
        </h3>
        <button type="button" className="btn btn-ghost icon-btn scw-x" aria-label={t("common.close")} onClick={() => onClose(true)}>
          <Icon name="x" size={14} />
        </button>
      </div>
      {!why ? (
        <div className="scw-loading">
          <span className="spinner" aria-label={t("scw.loading")} />
        </div>
      ) : !why.available ? (
        <div className="scw-empty">
          {why.reason === "manual" ? (
            <>
              <p>{t("scw.manual_text")}</p>
              <button type="button" className="btn btn-sm btn-primary" onClick={scoreIt} disabled={busy} data-testid="scw-score-it">
                <Icon name="zap" size={14} /> {t("scw.score_it")}
              </button>
            </>
          ) : waiting || why.job ? (
            <p className="scw-wait" role="status">
              <span className="spinner" aria-hidden="true" /> {t("scw.scoring")}
            </p>
          ) : (
            <p>{t("scw.no_ai")}</p>
          )}
        </div>
      ) : (
        <>
          <ul className="scw-parts" data-testid="scw-parts">
            {parts.map((p) => (
              <PartRow key={p.key} p={p} />
            ))}
          </ul>
          <p className="scw-sum" data-testid="scw-summary">
            {summaryLine(t, why)}
          </p>
          {!!why.sources?.length && (
            <p className="scw-src muted">
              {t("scw.sources", { list: why.sources.map((s) => t(`signal.${s.signal}`)).join(", ") })}
            </p>
          )}
          {sug && (
            <button type="button" className="btn btn-sm btn-primary scw-sug" onClick={apply} disabled={busy} data-testid="scw-suggest">
              <Icon name="scissors" size={14} />
              <span>
                {t(isTrim(sug.action) ? "scw.sug_trim" : "scw.sug_longer", { d: num(Math.round(sug.duration)), n: num(sug.gain) })}
                {length?.range && <small>{t("scw.sug_why", { lo: length.range[0], hi: length.range[1] })}</small>}
              </span>
            </button>
          )}
          <p className="scw-foot muted">{t("scw.foot")}</p>
        </>
      )}
    </div>,
    document.body,
  );
}

function PartRow({ p }: { p: ScorePart }) {
  const { t, num } = useI18n();
  const name = partName(t, p);
  const hint =
    p.key === "length" && p.range
      ? t("scw.hint.length", { d: num(Math.round(p.duration ?? 0)), lo: p.range[0], hi: p.range[1] })
      : t(`scw.hint.${p.key}`);
  const pts = p.points > 0 ? `+${num(p.points)}` : p.points < 0 ? `−${num(-p.points)}` : num(0);
  return (
    <li className={`scw-part is-${p.level}`} data-key={p.key} data-points={p.points} data-value={p.value}>
      <span className="scw-name">{name}</span>
      {p.key === "standalone" ? (
        <span className="scw-bar is-penalty" aria-hidden="true" />
      ) : (
        <span className="scw-bar" aria-hidden="true">
          <i style={{ inlineSize: `${Math.max(2, Math.min(100, p.value))}%` }} />
        </span>
      )}
      <span className="scw-pts mono">{pts}</span>
      <span className="sr-only">{p.key === "standalone" ? t("scw.sr_penalty", { n: num(-p.points) }) : t("scw.sr_part", { v: num(Math.round(p.value)), n: num(p.points), max: num(p.max) })}</span>
      <span className="scw-hint">{hint}</span>
    </li>
  );
}
