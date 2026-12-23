// 1.2.116 (Pro): Settings -> TikTok warm-up (a separate setting, not inside Accounts): the account
// warms up by itself every day — around the set time (+- a 15-minute spread, a different one each
// day) it opens TikTok, scrolls, watches, likes / reposts / saves now and then, sound off. It
// stops on a CAPTCHA / verification / login wall — it never bypasses them. "Warm up" runs it once.
import { useEffect, useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { accountsApi, type WarmupSchedule } from "../multipost";
import { useJobs } from "../jobs";
import { JobLine, Toggle } from "./ui";
import { useToast } from "../toast";
import { Icon } from "./Icons";

export function TikTokWarmupCard() {
  const { t } = useI18n();
  const toast = useToast();
  const { finishedTick } = useJobs();
  const [v, setV] = useState<WarmupSchedule | null>(null);
  const [busy, setBusy] = useState(false);
  const [at, setAt] = useState("18:00"); // the time draft (committed on blur / when the toggle moves)
  const [mins, setMins] = useState(15);
  const load = () =>
    accountsApi
      .warmupSchedule()
      .then((w) => {
        setV(w);
        setAt(w.schedule.at);
        setMins(w.schedule.minutes);
      })
      .catch(() => {});
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // a job finished somewhere: refresh (the view carries the running / last warm-up job)
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [finishedTick]);

  const active = v?.active ?? null;
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(async () => {
      try {
        const w = await accountsApi.warmupSchedule();
        setV(w);
        if (!w.active) {
          window.clearInterval(id);
          if (w.last?.status === "done") toast({ kind: "ok", text: t("tts.warmup_done") });
          else if (w.last?.status === "error") toast({ kind: "err", text: w.last.error?.message || t("tts.warmup_failed") });
        }
      } catch {
        /* the server restarts: try again */
      }
    }, 2000); // while it runs: progress + completion
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active?.id]);

  const commit = async (next: { enabled: boolean; at: string; minutes: number }) => {
    setBusy(true);
    try {
      const w = await accountsApi.setWarmupSchedule(next);
      setV(w);
      setAt(w.schedule.at);
      setMins(w.schedule.minutes);
    } catch (e: any) {
      toast({ kind: "err", text: e.message, hint: e.hint });
      load(); // back to what the server really has
    } finally {
      setBusy(false);
    }
  };

  const runNow = async () => {
    setBusy(true);
    try {
      await accountsApi.tbWarmup(mins);
      toast({ kind: "ok", text: t("tts.warmup_started") });
      load();
    } catch (e: any) {
      toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };

  const enabled = v?.schedule.enabled ?? false;
  const canUse = Boolean(v?.pro && v?.logged_in && v?.available);
  return (
    <section className="card setting" id="tiktok-warmup" aria-labelledby="warmup-title">
      <div>
        <h2 id="warmup-title">{t("tts.warmup_title")}</h2>
        <p>{t("tts.warmup_desc")}</p>
      </div>
      <div style={{ display: "grid", gap: 12, alignContent: "start" }}>
        {v && !v.pro && (
          <p className="acc-note" role="note">
            <Icon name="lock" size={14} /> {t("tts.warmup_pro")}
          </p>
        )}
        {v && v.pro && !v.logged_in && (
          <p className="acc-note acc-note-warn" role="note">
            <Icon name="alert" size={14} /> {t("tts.warmup_need_login")}
          </p>
        )}
        {v && v.pro && v.logged_in && !v.available && (
          <p className="acc-note acc-note-warn" role="note">
            <Icon name="alert" size={14} /> {t("tts.no_playwright")}
          </p>
        )}
        <div className="toggle-line">
          <Toggle
            checked={enabled}
            onChange={(on) => commit({ enabled: on, at, minutes: mins })}
            label={t("tts.warmup_daily")}
            disabled={busy || !canUse}
          />
          <span>{t("tts.warmup_daily")}</span>
        </div>
        {enabled && (
          <div className="acc-actions">
            <label className="field">
              <span className="field-label">{t("tts.warmup_time")}</span>
              <input
                className="input"
                type="time"
                value={at}
                disabled={busy || !canUse}
                onChange={(e) => setAt(e.target.value)}
                onBlur={() => at && at !== v?.schedule.at && commit({ enabled, at, minutes: mins })}
              />
            </label>
            <label className="field">
              <span className="field-label">{t("tts.warmup_minutes")}</span>
              <input
                className="input"
                type="number"
                min={1}
                max={120}
                value={mins}
                disabled={busy || !canUse}
                onChange={(e) => setMins(Math.max(1, Math.min(120, Number(e.target.value) || 15)))}
                onBlur={() => mins !== v?.schedule.minutes && commit({ enabled, at, minutes: mins })}
              />
            </label>
          </div>
        )}
        {active ? (
          <JobLine job={active} onCancel={() => api.cancelJob(active.id).catch(() => {})} />
        ) : (
          canUse && (
            <div className="acc-actions">
              <button className="btn btn-sm btn-primary" disabled={busy} onClick={runNow}>
                <Icon name="sparkles" /> {t("tts.warmup")}
              </button>
            </div>
          )
        )}
        {v?.last?.status === "done" && !active && (
          <p className="acc-note" role="status">
            <Icon name="check" size={14} /> {t("tts.warmup_last", { min: v.last.params?.minutes ?? 15 })}
          </p>
        )}
        <p className="acc-note" role="note">
          <Icon name="lock" size={14} /> {t("tts.warmup_note")}
        </p>
      </div>
    </section>
  );
}