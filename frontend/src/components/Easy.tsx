import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { EasyStep, EasyStepKey, Mode } from "../api";
import { api } from "../api";
import { useI18n } from "../i18n";
import { useJobs } from "../jobs";
import { useUiMode } from "../uimode";
import { governorLabel } from "./Governor";
import { Icon } from "./Icons";
import { LaughModelNote } from "./LaughModel";

// Shared pieces of Easy mode: the friendly progress list, the content-type chip, the Pro switch
// and the 3-step first-run tour.

export const MODE_ICON: Record<Mode, string> = { gaming: "gamepad", study: "book", music: "music" };
const STEP_ICON: Record<EasyStepKey, string> = {
  download: "download",
  transcribe: "message",
  find: "sparkles",
  titles: "wand",
  render: "film",
};

export function fmtEtaWords(sec: number | null | undefined, t: ReturnType<typeof useI18n>["t"], num: (n: number) => string): string | null {
  if (sec == null) return null;
  if (sec < 60) return t("easy.eta_soon");
  const min = Math.round(sec / 60);
  if (min < 60) return t("easy.eta_min", { n: num(min) });
  return t("easy.eta_hours", { h: num(Math.floor(min / 60)), m: num(min % 60) });
}

/** "Downloading the video -> Writing down what's said -> Looking for the best moments -> ..." */
export function EasyProgress({ steps, eta, compact }: { steps: EasyStep[]; eta: number | null; compact?: boolean }) {
  const { t, num } = useI18n();
  const { governor: g, jobs } = useJobs();
  const etaText = fmtEtaWords(eta, t, num);
  // 1.2.83 (issue #35): Easy mode has no resource widget, so a pause (a video playing in another app, a
  // game, a busy PC) looked like "nothing happens". Say it here, with the same "Resume anyway" as Pro.
  const paused = !!g?.paused && jobs.some((j) => j.status === "running");
  // 1.2.108: a clip is being shared first; the analysis goes on by itself in a moment (nothing to press)
  const aside = !paused && jobs.some((j) => j.status === "running" && j.paused === "share");
  return (
    <section className={`ez-progress${compact ? " compact" : ""}`} aria-labelledby="ez-progress-title">
      <div className="ez-progress-head">
        <h2 id="ez-progress-title">{t("easy.progress_title")}</h2>
        {etaText && (
          <span className="ez-eta">
            <Icon name="clock" size={15} /> {etaText}
          </span>
        )}
      </div>
      <ol className="ez-steps">
        {steps.map((s, i) => (
          <li key={s.key} className={`ez-step ez-step-${s.status}`} aria-current={s.status === "active" ? "step" : undefined}>
            {/* depth gauge: numbered marks on a rail; the active one is the yellow sign */}
            <span className="ez-step-dot" aria-hidden="true">
              {s.status === "done" ? (
                <Icon name="check" size={16} />
              ) : s.status === "active" ? (
                <Icon name={STEP_ICON[s.key]} size={16} />
              ) : (
                <span className="mono">{num(i + 1)}</span>
              )}
            </span>
            <span className="ez-step-text">
              {t(`easy.step.${s.key}`)}
              <span className="sr-only">, {t(`easy.step_status.${s.status}`)}</span>
              {s.status === "active" && s.progress != null && (
                <span className="ez-step-bar" aria-hidden="true">
                  <span style={{ inlineSize: `${Math.round(s.progress * 100)}%` }} />
                </span>
              )}
            </span>
            {s.status === "active" && s.progress != null && (
              <span className="ez-step-pct mono">{num(Math.round(s.progress * 100))}%</span>
            )}
          </li>
        ))}
      </ol>
      {paused && g && (
        <p className="ez-paused" role="status">
          <Icon name="pause" size={14} /> <span>{governorLabel(g, t)}</span>
          <button type="button" className="btn btn-sm" onClick={() => void api.resumeAnyway().catch(() => {})}>
            <Icon name="play" size={14} /> {t("gov.resume")}
          </button>
        </p>
      )}
      {aside && (
        <p className="ez-paused ez-aside" role="status">
          <Icon name="upload" size={14} /> <span>{t("gov.paused.share")}</span>
        </p>
      )}
      <LaughModelNote />
      {!compact && (
        <p className="ez-note">
          <Icon name="check" size={14} /> {t("easy.close_note")}
        </p>
      )}
    </section>
  );
}

/** Small changeable chip: the detected content type (gaming / study / music) or "detect". */
export function ModeChip({
  value,
  onChange,
  auto,
  allowAuto,
  disabled,
  showLabel,
}: {
  value: Mode | "auto";
  onChange: (m: Mode | "auto") => void;
  auto?: boolean;
  /** polish-1: "Content type:" shown, so "Detect automatically" reads clearly */
  showLabel?: boolean;
  allowAuto?: boolean;
  disabled?: boolean;
}) {
  const { t } = useI18n();
  const opts: (Mode | "auto")[] = allowAuto ? ["auto", "gaming", "study", "music"] : ["gaming", "study", "music"];
  return (
    <label className="ez-chip">
      <Icon name={value === "auto" ? "sparkles" : MODE_ICON[value]} size={14} />
      <span className={showLabel ? "ez-chip-label" : "sr-only"}>{t("easy.content_type")}</span>
      <select value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as Mode | "auto")} aria-label={t("easy.content_type")}>
        {opts.map((m) => (
          <option key={m} value={m}>
            {m === "auto" ? t("easy.mode_auto") : t(`mode.${m}`)}
          </option>
        ))}
      </select>
      {auto && value !== "auto" && <span className="ez-chip-note">{t("easy.detected")}</span>}
      <Icon name="chevron-down" size={13} />
    </label>
  );
}

/** "Pro mode" switch in the top bar (remembered). */
/** 1.2.102: no Pro switch any more (one simple flow). The full-tools view opens from Settings > Advanced;
 * while it is open, this button in its top bar goes back to the simple screen. */
export function SimpleViewButton() {
  const { t } = useI18n();
  const { mode, setMode } = useUiMode();
  if (mode !== "pro") return null;
  return (
    <button
      type="button"
      className="btn btn-sm simple-back"
      data-testid="simple-back"
      onClick={() => {
        setMode("easy");
        window.location.hash = "#/";
      }}
    >
      <Icon name="chevron-left" size={14} className="flip-rtl" /> {t("easy.switch_to_easy")}
    </button>
  );
}

// ---------------------------------------------------------------- first-run tour (3 tooltips)

// 1.2.78: "sample" points at "Try the sample" (a result without a video of your own); 1.2.102: no "pro" step
const TOUR = ["drop", "find", "sample"] as const;

let tourWanted = false;
/** 1.2.119: the tour only comes when somebody asks for it (Settings, Advanced); the first start has no tour. */
export const showTourAgain = () => void (tourWanted = true);
export const tourAsked = () => tourWanted;
export const tourOver = () => void (tourWanted = false);

export function EasyTour({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const [i, setI] = useState(0);
  const [box, setBox] = useState<{ top: number; left: number; width: number; below: boolean } | null>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const step = TOUR[i];

  useLayoutEffect(() => {
    const place = () => {
      const el = document.querySelector<HTMLElement>(`[data-tour="${step}"]`);
      if (!el) {
        setBox(null);
        return;
      }
      const r = el.getBoundingClientRect();
      const w = Math.min(320, window.innerWidth - 32);
      const below = r.bottom + 180 < window.innerHeight || r.top < 200;
      const left = Math.max(16, Math.min(window.innerWidth - w - 16, r.left + r.width / 2 - w / 2));
      setBox({ top: below ? r.bottom + 12 : r.top - 12, left, width: w, below });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [step]);

  useEffect(() => {
    tipRef.current?.focus();
    const key = (e: KeyboardEvent) => e.key === "Escape" && onDone();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [i, onDone]);

  const last = i === TOUR.length - 1;
  return (
    <div
      ref={tipRef}
      className={`ez-tip${box?.below === false ? " above" : ""}`}
      role="dialog"
      aria-modal="false"
      aria-labelledby="ez-tip-title"
      tabIndex={-1}
      style={box ? { top: box.top, left: box.left, width: box.width } : { top: 96, insetInlineEnd: 16, width: 300 }}
    >
      <div className="ez-tip-count mono">
        {i + 1} / {TOUR.length}
      </div>
      <h2 id="ez-tip-title">{t(`easy.tour.${step}_title`)}</h2>
      <p>{t(`easy.tour.${step}_body`)}</p>
      <div className="ez-tip-actions">
        <button className="btn btn-ghost btn-sm" onClick={onDone}>
          {t("easy.tour.skip")}
        </button>
        <button className="btn btn-primary btn-sm" onClick={() => (last ? onDone() : setI(i + 1))}>
          {last ? t("easy.tour.done") : t("easy.tour.next")}
        </button>
      </div>
    </div>
  );
}
