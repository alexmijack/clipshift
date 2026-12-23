// 1.2.109 the long video on the project page. The card: cover, "42 min -> 12 min 30 s", what was kept / cut on one
// strip, its own tick (part of the next Share), "Share to YouTube" (one line asks, 1.2.113) and Edit (LongSheet.tsx).
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { urls } from "../api";
import { useI18n } from "../i18n";
import { isMade, isOut, longApi, type LongPlan, type LongView } from "../long";
import { shareChanged, whenText } from "../share";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import { LongSheet } from "./LongSheet";
import { PlatformIcon } from "./PlatformIcons";
import { ProgressBar } from "./ui";
import "../longvideo.css";

/** 750 -> "12 min 30 s" */
export function useSpell() {
  const { t, num } = useI18n();
  return useCallback(
    (sec: number) => {
      const s = Math.round(sec);
      const m = Math.floor(s / 60);
      if (m >= 60) return t("unit.hour_min", { h: num(Math.floor(m / 60)), m: num(m % 60) });
      const rest = s % 60;
      return [m ? t("unit.min", { n: num(m) }) : "", rest || !m ? t("unit.sec", { n: num(rest) }) : ""].filter(Boolean).join(" ");
    },
    [t, num],
  );
}

/** What happens to it right now, in one short line (progress undefined = nothing is being made). */
export function useLongStatus(v: LongView): { text: string; progress?: number | null; tone?: "ok" | "bad" } {
  const { t, lang } = useI18n();
  const up = v.upload;
  if (up.status === "uploading") return { text: up.waits ? t("long.s_clips_first") : t("long.s_uploading"), progress: up.progress };
  if (up.status === "published") return { text: t("long.s_published"), tone: "ok" };
  if (up.status === "scheduled")
    return up.locked ? { text: t("full.studio_note") } : { text: t("long.s_scheduled", { when: whenText(up.publish_at, lang) }), tone: "ok" };
  if (v.job) {
    if (v.job.status === "queued") return { text: t("long.s_waiting") };
    const st = v.job.stage ?? "";
    const text =
      v.job.kind === "swearscan"
        ? t("long.s_swears")
        : st === "long_looking"
          ? t("long.s_looking")
          : st === "long_render"
            ? t("long.s_render")
            : st === "long_chapters"
              ? t("long.ch_writing")
              : t("long.s_writing");
    return { text, progress: v.job.progress };
  }
  const err = up.error ?? v.error;
  if (err) return { text: err.message, tone: "bad" };
  if (up.share) return { text: t("long.s_share") };
  if (isMade(v)) return { text: v.connected ? t("long.s_ready") : t("long.s_connect") };
  if (up.status === "wanted") return { text: t("long.s_later") };
  return { text: t("long.s_none", { min: v.settings.target_min, max: v.settings.target_max }) };
}

/** The recording from left to right: what stays is tall, what was cut is low, in the colour of its reason. */
export function Strip({ plan, total, children, onPick }: { plan: LongPlan; total: number; children?: ReactNode; onPick?: (t: number) => void }) {
  const pct = (x: number) => `${(100 * x) / Math.max(1, total)}%`;
  return (
    <div
      className={`lv-strip${onPick ? " is-live" : ""}`}
      dir="ltr"
      aria-hidden="true"
      data-testid={onPick ? "lvs-strip" : "lv-strip"}
      onClick={
        onPick &&
        ((e) => {
          const r = e.currentTarget.getBoundingClientRect();
          onPick(((e.clientX - r.left) / r.width) * total);
        })
      }
    >
      {plan.cuts.map((c) => (
        <span key={c.a} className={`lv-cut lv-${c.kind}`} style={{ left: pct(c.a), width: pct(c.b - c.a) }} />
      ))}
      {plan.kept.map((k) => (
        <span key={k.a} className="lv-kept" style={{ left: pct(k.a), width: pct(k.b - k.a) }} />
      ))}
      {children}
    </div>
  );
}

/** "Share" for the long video alone: 10 seconds of Undo, like every share. */
export function useShareLong(pid: string, setView: (v: LongView) => void) {
  const { t } = useI18n();
  const toast = useToast();
  return useCallback(() => {
    const bad = (e: { message: string; hint?: string }) => toast({ kind: "err", text: e.message, hint: e.hint });
    return longApi
      .share(pid, 10)
      .then((v) => {
        setView(v);
        toast({
          kind: "ok",
          text: t("long.shared"),
          hint: v.job || !isMade(v) ? t("long.s_share") : undefined,
          ms: 10000,
          action: { label: t("share.undo"), run: () => void longApi.unshare(pid).then(setView).catch(bad) },
        });
        shareChanged();
      })
      .catch(bad);
  }, [pid, setView, t, toast]);
}

export function LongCard({
  pid,
  view: v,
  setView,
}: {
  pid: string;
  view: LongView;
  setView: (v: LongView) => void;
}) {
  const { t, num, lang } = useI18n();
  const toast = useToast();
  const spell = useSpell();
  const status = useLongStatus(v);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const yes = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (asking) yes.current?.focus();
  }, [asking]);
  const run = (p: Promise<LongView>) => {
    setBusy(true);
    return p
      .then(setView)
      .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }))
      .finally(() => setBusy(false));
  };
  const out = isOut(v);
  if (!v.possible || (v.mode === "off" && !v.plan && !out)) return null;
  const made = isMade(v);
  const edited = v.mode === "edited" ? v.plan : undefined;
  const again = v.upload.again;
  const canTick = v.connected && !out && v.mode !== "off" && !again;
  const canShare = !out && v.mode !== "off" && !v.upload.share;
  const stopAsking = () => {
    setAsking(false);
    window.setTimeout(() => opener.current?.focus());
  };
  const share = () => {
    setAsking(false);
    run(longApi.share(pid, 0, !!again)).then(shareChanged);
  };
  const failed = !v.job && !!v.error;
  const canMake = !v.job && !made && !out && (failed || (!v.plan && v.upload.status !== "wanted" && !v.upload.share));
  return (
    <section className={`lv-card${v.picked && canTick ? " is-on" : ""}`} aria-labelledby="lv-h" data-testid="long-card" data-ready={made ? "1" : "0"}>
      <button type="button" className="lv-poster" onClick={() => setOpen(true)} disabled={!made && !edited} aria-label={t("long.watch")}>
        <img src={v.texts?.cover ?? urls.thumb(pid)} alt="" decoding="async" />
        {made && (
          <span className="lv-poster-play" aria-hidden="true">
            <Icon name="play" size={18} />
          </span>
        )}
      </button>
      <div className="lv-main">
        <div className="lv-top">
          <h2 className="lv-h" id="lv-h">
            {t("long.title")}
          </h2>
          {edited && (
            <span className="lv-from mono" data-testid="lv-from">
              {spell(v.source_duration)} <Icon name="chevron-right" size={13} className="flip-rtl" /> <b>{spell(edited.duration)}</b>
            </span>
          )}
        </div>
        {v.texts?.title && (
          <p className="lv-name" dir="auto" title={v.texts.title}>
            {v.texts.title}
          </p>
        )}
        {edited && <Strip plan={edited} total={v.source_duration} />}
        <p className={`lv-status${status.tone === "bad" ? " is-bad" : ""}`} data-testid="lv-status">
          {status.tone && <Icon name={status.tone === "ok" ? "check" : "alert"} size={14} />}
          <span className="lv-say">{status.text}</span>
          {status.progress != null && <span className="mono">{num(Math.round(status.progress * 100))}%</span>}
          {v.upload.url && (
            <a href={(v.upload.locked && v.upload.studio_url) || v.upload.url} target="_blank" rel="noreferrer">
              {v.upload.locked ? t("full.open_studio") : t("long.open_yt")}
            </a>
          )}
        </p>
        {status.progress !== undefined && <ProgressBar value={status.progress} label={status.text} />}
      </div>
      <div className="lv-side">
        {canTick && (
          <label className="lv-tick">
            <input
              type="checkbox"
              checked={v.picked}
              data-testid="lv-tick"
              onChange={(e) => {
                setView({ ...v, picked: e.target.checked });
                run(longApi.pick(pid, e.target.checked));
              }}
            />
            <span>{t("long.tick")}</span>
          </label>
        )}
        {(v.upload.status === "uploading" || (v.upload.share && !out)) && (
          <button type="button" className="btn btn-sm btn-ghost" disabled={busy} onClick={() => run(longApi.unshare(pid))}>
            {t("common.cancel")}
          </button>
        )}
        {(made || edited) && (
          <button type="button" className="btn btn-sm" data-testid="lv-edit" onClick={() => setOpen(true)}>
            <Icon name={out ? "play" : "scissors"} size={15} /> {out ? t("long.watch") : t("long.edit")}
          </button>
        )}
        {canMake && (
          <button type="button" className="btn btn-sm" disabled={busy} data-testid="lv-make" onClick={() => run(longApi.make(pid))}>
            <Icon name={failed ? "refresh" : "sparkles"} size={15} /> {failed ? t("common.retry") : t("long.make")}
          </button>
        )}
        {canShare &&
          (v.connected ? (
            <button
              type="button"
              ref={opener}
              className="btn btn-sm lv-yt"
              disabled={busy}
              aria-expanded={asking}
              onClick={() => setAsking(!asking)}
              data-testid="lv-share"
            >
              <PlatformIcon p="youtube" size={15} /> {t("long.yt")}
            </button>
          ) : (
            <a className="btn btn-sm" href="#/settings" data-testid="lv-connect">
              <PlatformIcon p="youtube" size={15} /> {t("yt.connect")}
            </a>
          ))}
      </div>
      {asking && canShare && (
        <div
          className="lv-ask"
          role="group"
          aria-labelledby="lv-ask-t"
          data-testid="lv-ask"
          onKeyDown={(e) => {
            if (e.key === "Escape") stopAsking();
          }}
        >
          <p id="lv-ask-t">
            {again
              ? t("long.ask_again")
              : made
                ? t("long.ask", { length: spell(edited?.duration ?? v.source_duration), when: whenText(v.upload.publish_at, lang) })
                : t("long.ask_wait")}{" "}
            {again && (
              <a href={again.url} target="_blank" rel="noreferrer">
                {t("long.open_yt")}
              </a>
            )}
          </p>
          <button type="button" ref={yes} className="btn btn-primary btn-sm" disabled={busy} onClick={share} data-testid="lv-ask-yes">
            <Icon name="upload" size={15} /> {t("share.share")}
          </button>
          <button type="button" className="btn btn-sm btn-ghost" onClick={stopAsking}>
            {t("common.cancel")}
          </button>
        </div>
      )}
      {open && <LongSheet pid={pid} view={v} setView={setView} onClose={() => setOpen(false)} />}
    </section>
  );
}
