import { plainError } from "../plainerror";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, type Job } from "../api";
import { useAppState } from "../appstate";
import { useI18n } from "../i18n";
import { isActive, useJobs } from "../jobs";
import { useMeta } from "../meta";
import { Icon } from "./Icons";
import { Markdown } from "./Shell";
import { Modal } from "./ui";

/** Settings' "Update now" starts the same flow as the bar (one place decides). */
const START_EVENT = "sharkyclips-update-start";
export function requestUpdate() {
  window.dispatchEvent(new Event(START_EVENT));
}

/** 1.2.56 / 1.2.97: the installer closes the old server and starts the new one (the git copy
 * restarts); reload once the server answers with another version. Up to 30 minutes: it waits
 * for running jobs first. */
async function reloadWhenNewVersion(old: string) {
  for (let i = 0; i < 1800; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    try {
      const res = await fetch("/api/meta", { cache: "no-store" });
      if (res.ok && (await res.json()).version !== old) {
        window.location.reload();
        return;
      }
    } catch {
      // closed for the update, not back yet
    }
  }
}

type Phase = "idle" | "ask" | "running" | "waiting" | "error";

/** 1.2.97: "New version ready (1.2.x) - Update / Later / What's new?". Calm: one slim bar, "Later"
 * hides it for the rest of the day, nothing is downloaded before "Update". Update: running jobs
 * are never cut short (asked first, then installed when they are done), the download shows its
 * progress and is checked (SHA-256) before anything runs; a failure keeps the old version. */
export function UpdateBar() {
  const { t } = useI18n();
  const { state, refresh } = useAppState();
  const meta = useMeta();
  const { jobs } = useJobs();
  const notice = state?.update_notice ?? null;
  const avail = notice?.available;
  const failed = notice?.failed;
  const [phase, setPhase] = useState<Phase>("idle");
  const [jobId, setJobId] = useState<string | null>(null);
  const [busyN, setBusyN] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [notes, setNotes] = useState(false);
  const watching = useRef(false);
  const job: Job | undefined = jobs.find((j) => j.kind === "update" && (j.id === jobId || isActive(j)));

  const start = (whenIdle = false) => {
    setError(null);
    api
      .updateApply({ when_idle: whenIdle, restart: true })
      .then((j) => {
        setJobId(j.id);
        setPhase("running");
      })
      .catch((e: ApiError) => {
        if (e.code === "update_busy") {
          setBusyN(Number(e.raw.match(/\d+/)?.[0] ?? 1));
          setPhase("ask");
        } else {
          setError(e.message);
          setPhase("error");
        }
      });
  };
  const startRef = useRef(start);
  startRef.current = start;
  useEffect(() => {
    const on = () => startRef.current(false);
    window.addEventListener(START_EVENT, on);
    return () => window.removeEventListener(START_EVENT, on);
  }, []);

  useEffect(() => {
    if (!job || phase !== "running") return;
    if (job.status === "done") {
      setPhase("waiting");
      if (!watching.current) {
        watching.current = true;
        void reloadWhenNewVersion(meta?.version ?? state?.version ?? "");
      }
    } else if (job.status === "error" || job.status === "cancelled") {
      setError(plainError(job?.error?.message, job?.error?.hint).message || t("update.failed"));
      setPhase("error");
    }
  }, [job, phase, meta?.version, state?.version, t]);

  if (!meta?.is_local) return null;

  const later = () => api.updateSnooze().then(refresh).catch(() => undefined);
  const dismissFailed = () => api.updateDismissFailed().then(refresh).catch(() => undefined);
  const current = state?.version ?? "";

  let body: React.ReactNode = null;
  let tone = "";
  if (phase === "ask")
    body = (
      <>
        <span className="dev-banner-text">
          <b>{t("upd.busy_title")}</b> <span className="dev-banner-task">{t("upd.busy_body", { n: busyN })}</span>
        </span>
        <button className="btn btn-sm btn-primary" onClick={() => start(true)}>
          {t("upd.busy_ok")}
        </button>
        <button className="btn btn-sm btn-ghost" onClick={() => setPhase("idle")}>
          {t("common.cancel")}
        </button>
      </>
    );
  else if (phase === "running") {
    const pct = job?.progress != null ? Math.round(job.progress * 100) : null;
    const verifying = job?.stage === "update_verify";
    body = (
      <>
        <span className="dev-banner-text">
          <b>{verifying ? t("upd.verifying") : t("upd.downloading", { p: pct ?? 0 })}</b>
        </span>
        <span className="upd-progress" role="progressbar" aria-label={t("common.progress")}
          aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? 0}>
          <span style={{ width: `${pct ?? 0}%` }} />
        </span>
      </>
    );
  } else if (phase === "waiting")
    body = (
      <span className="dev-banner-text">
        <b>{t("upd.installing")}</b>
      </span>
    );
  else if (phase === "error") {
    tone = " upd-bad";
    body = (
      <>
        <span className="dev-banner-text">
          <b>{t("upd.error", { msg: error ?? "", v: current })}</b>
        </span>
        <button className="btn btn-sm" onClick={() => start(false)}>
          {t("upd.retry")}
        </button>
        <button className="btn btn-sm btn-ghost" onClick={() => setPhase("idle")} aria-label={t("upd.dismiss")} title={t("upd.dismiss")}>
          <Icon name="x" size={14} />
        </button>
      </>
    );
  } else if (failed) {
    tone = " upd-bad";
    body = (
      <>
        <span className="dev-banner-text">
          <b>{t("upd.failed_install", { to: failed.to, v: current })}</b>
        </span>
        <button className="btn btn-sm" onClick={() => { void dismissFailed(); start(false); }}>
          {t("upd.retry")}
        </button>
        <button className="btn btn-sm btn-ghost" onClick={dismissFailed} aria-label={t("upd.dismiss")} title={t("upd.dismiss")}>
          <Icon name="x" size={14} />
        </button>
      </>
    );
  } else if (avail && !avail.snoozed)
    body = (
      <>
        <span className="dev-banner-text">
          <b>{t("upd.bar_ready", { v: avail.version })}</b>
        </span>
        <button className="btn btn-sm btn-primary" onClick={() => start(false)}>
          <Icon name="download" size={14} />
          {t("upd.bar_update")}
        </button>
        <button className="btn btn-sm btn-ghost" onClick={later}>
          {t("upd.bar_later")}
        </button>
        <button className="btn btn-sm btn-ghost" onClick={() => setNotes(true)}>
          {t("upd.bar_whats_new")}
        </button>
      </>
    );
  if (!body) return null;
  return (
    <>
      <div className={`dev-banner upd-bar${tone}`} role="status" data-testid="update-bar">
        <Icon name={tone ? "alert" : "sparkles"} size={15} />
        {body}
      </div>
      {notes && avail && (
        <Modal
          title={t("upd.notes_title", { v: avail.version })}
          onClose={() => setNotes(false)}
          footer={
            <>
              <button className="btn" onClick={() => setNotes(false)}>
                {t("common.close")}
              </button>
              <button className="btn btn-primary" onClick={() => { setNotes(false); start(false); }}>
                {t("upd.bar_update")}
              </button>
            </>
          }
        >
          {avail.notes?.markdown ? (
            <Markdown text={avail.notes.markdown} />
          ) : (
            <p>
              {t("upd.notes_none")}{" "}
              <a href={avail.releases_url} target="_blank" rel="noreferrer">
                {t("upd.open_github")}
              </a>
            </p>
          )}
        </Modal>
      )}
    </>
  );
}

const WHY: Record<string, string> = {
  no_webview2: "win.why_no_webview2",
  no_gui_libs: "win.why_no_gui",
  no_pywebview: "win.why_failed",
  window_failed: "win.why_failed",
};

/** 1.2.97: ClipShift had to open in the browser: say why, once per reason (×). */
export function WindowFallbackNote() {
  const { t } = useI18n();
  const { state } = useAppState();
  const meta = useMeta();
  const w = state?.window;
  const key = `sharkyclips.window-note.${w?.reason ?? ""}`;
  const [hidden, setHidden] = useState(() => {
    try {
      return window.localStorage.getItem(key) === "1";
    } catch {
      return false;
    }
  });
  if (!meta?.is_local || !w || w.mode !== "browser" || !w.reason || !WHY[w.reason] || hidden || "pywebview" in window)
    return null;
  const hide = () => {
    try {
      window.localStorage.setItem(key, "1");
    } catch {
      /* private mode: hidden for this page view */
    }
    setHidden(true);
  };
  return (
    <div className="dev-banner" role="status">
      <Icon name="alert" size={15} />
      <span className="dev-banner-text">
        <b>{t("win.browser_note")}</b> <span className="dev-banner-task">{t(WHY[w.reason])}</span>
      </span>
      {w.reason === "no_webview2" && (
        <a className="btn btn-sm" href="https://developer.microsoft.com/microsoft-edge/webview2/" target="_blank" rel="noreferrer">
          {t("win.get_webview2")}
        </a>
      )}
      <button className="btn btn-sm btn-ghost" onClick={hide} aria-label={t("upd.dismiss")} title={t("upd.dismiss")}>
        <Icon name="x" size={14} />
      </button>
    </div>
  );
}
