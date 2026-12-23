import { StoryPick } from "../components/StoryBox";
import { useCallback, useEffect, useRef, useState } from "react";
import { LanguageSwitcher } from "../components/LanguageSwitcher";
import { api, ApiError, easyApi, setPickedBleep, uploadEasyFile, urls, type EasyProjectRow, type Mode } from "../api";
import { clientLog, fileInfo, onDroppedVideo } from "../importFlow";
import { EasyProgress, ModeChip } from "../components/Easy";
import { Icon } from "../components/Icons";
import { ChannelSource, ConnectChannelCard } from "../components/Channels";
import { FirstChoice } from "../components/Welcome";
import { SetupDownloads } from "../components/SetupDownloads";
import { useAppState } from "../appstate";
import { useUiMode } from "../uimode";
import { DeleteDialog, useUndoToast } from "../components/Trash";
import { ProgressBar, Toggle } from "../components/ui";
import { ImportFix } from "../components/ImportFix";
import { codedError } from "../codedError";
import { AlreadyShared, useSharedBefore } from "../components/SharedBefore";
import type { HistorySummary } from "../share";
import { fmtTime } from "../format";
import { useI18n } from "../i18n";
import { useJobs } from "../jobs";
import { useMeta } from "../meta";
import { go, href } from "../router";
import { mayBePhotos } from "../slideshow";
import { rememberOpened } from "../vt";

const PENDING = "sc-easy-pending"; // the import job this browser is waiting for (survives a reload)

function readPending(): string | null {
  try {
    return sessionStorage.getItem(PENDING);
  } catch {
    return null;
  }
}
function writePending(id: string | null) {
  try {
    if (id) sessionStorage.setItem(PENDING, id);
    else sessionStorage.removeItem(PENDING);
  } catch {
    /* ignore */
  }
}

/** Easy mode home: one big drop zone, one button. */
export default function EasyHome() {
  const { t, num, lang } = useI18n();
  const meta = useMeta();
  const { jobs, finishedTick } = useJobs();
  const [link, setLink] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<Mode | "auto">("auto");
  // 1.2.122 "Bleep swears" for the next video: the Settings default until you flip it here
  const [bleepPick, setBleepPick] = useState<boolean | null>(null);
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [upload, setUpload] = useState<number | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [pending, setPending] = useState<string | null>(readPending);
  const [recent, setRecent] = useState<EasyProjectRow[] | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  // 1.2.69: "Clips from this video were shared on ..." right after the drop (kept while it imports)
  const before = useSharedBefore(file, link);
  const [importBefore, setImportBefore] = useState<HistorySummary | null>(null);
  const undoDelete = useUndoToast();
  const input = useRef<HTMLInputElement>(null);
  const abortRef = useRef<(() => void) | undefined>(undefined);

  // 1.2.119: an empty home asks one thing first: clips from a video, or a video from photos?
  const { settings, update } = useUiMode();
  const bleep = bleepPick ?? settings?.bleep !== false;
  const pickBleep = (v: boolean) => {
    setBleepPick(v);
    setPickedBleep(v);
  };
  useEffect(() => () => setPickedBleep(null), []); // leaving the screen: the next video starts from Settings again
  const { state } = useAppState();
  const [chosen, setChosen] = useState(false);
  const fresh = !!settings && !settings.tour_done && !chosen;
  const choose = () => (setChosen(true), void update({ tour_done: true }));

  const load = useCallback(() => {
    easyApi.projects().then(setRecent).catch(() => setRecent([]));
  }, []);
  useEffect(load, [load, finishedTick]);

  // Dragging a video over any part of this screen lights up the drop zone. The drop itself is
  // taken by the zone, or by the app-wide guard (App.tsx), which hands it over here.
  useEffect(() => {
    const over = (e: DragEvent) => e.dataTransfer?.types.includes("Files") && setDrag(true);
    const leave = (e: DragEvent) => !e.relatedTarget && setDrag(false);
    const end = () => setDrag(false);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", end);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", end);
    };
  }, []);

  const job = pending ? jobs.find((j) => j.id === pending) : undefined;
  const finish = useCallback((j: { id: string; status: string; project_id: string | null; error?: { message: string; hint: string | null; code?: string | null } | null }) => {
    // 1.2.98: the import tells its project as soon as the video is linked / probed: open the
    // project page at once (it shows the import's progress and its error, if any)
    if ((j.status === "done" || j.status === "running") && j.project_id) {
      clientLog("import.open_project", { job: j.id, project: j.project_id });
      writePending(null);
      go(href.project(j.project_id));
    } else if (j.status === "done" || j.status === "error" || j.status === "cancelled") {
      writePending(null);
      setPending(null);
      const err = j.error
        ? new ApiError(j.error.message, j.error.hint, 400, j.error.code ?? null)
        : j.status === "cancelled"
          ? new ApiError(t("easy.import_cancelled"), null, 0)
          : new ApiError(t("easy.import_no_project"), t("easy.import_lost_hint"), 0);
      clientLog("import.failed", { job: j.id, status: j.status, message: err.message }, "error");
      setError(err);
    }
  }, [t]);
  // The import finished: its project opens by itself (or its error shows here).
  useEffect(() => {
    if (job) finish(job);
  }, [job, finish]);
  // 1.2.80 (docs/core-flow-fix.md): the upload's answer arrives before the live job list has the
  // new job. Until 1.2.79 this screen took "not in the list" as "gone" and silently dropped the
  // job: the video vanished and nothing seemed to happen. Now it asks the server for that one job
  // until the list has it, and only a job the server really doesn't know ends with a message.
  useEffect(() => {
    if (!pending || job) return;
    const id = pending;
    let stop = false;
    const check = () =>
      api.job(id).then((j) => {
        if (!stop) finish(j);
      }).catch((e) => {
        if (stop || !(e instanceof ApiError) || e.status !== 404) return; // offline: try again
        stop = true;
        writePending(null);
        setPending(null);
        clientLog("import.lost", { job: id }, "error");
        setError(new ApiError(t("easy.import_lost"), t("easy.import_lost_hint"), 404));
      });
    const timer = window.setInterval(check, 2500);
    const first = window.setTimeout(check, 800);
    return () => {
      stop = true;
      window.clearInterval(timer);
      window.clearTimeout(first);
    };
  }, [pending, job, finish, t]);

  const startRef = useRef<(f?: File) => void>(() => {});
  /** 1.2.80: a dropped / chosen video starts at once (no second click). */
  const pick = (f: File | null | undefined) => {
    if (!f) return;
    clientLog("import.picked", fileInfo(f));
    setFile(f);
    setLink("");
    setError(null);
    startRef.current(f);
  };
  useEffect(() => onDroppedVideo((f) => pick(f)), []); // eslint-disable-line react-hooks/exhaustive-deps

  const lastLink = useRef("");
  const start = async (retryLink?: string, picked?: File) => {
    const f = picked ?? file;
    setBusy(true);
    setError(null);
    try {
      let j;
      if (f && retryLink == null) {
        clientLog("import.upload_start", fileInfo(f));
        const up = uploadEasyFile(f, mode, setUpload);
        abortRef.current = up.abort;
        j = await up.promise;
        clientLog("import.upload_done", { job: j?.id, name: f.name });
        if (!j?.id) throw new ApiError(t("easy.import_no_job"), t("easy.import_lost_hint"), 0);
      } else {
        const v = (retryLink ?? link).trim();
        lastLink.current = v;
        j = await easyApi.create(/^https?:\/\//i.test(v) ? { url: v, mode, language: "auto", content_language: lang } : { path: v, mode, language: "auto", content_language: lang });
      }
      writePending(j.id);
      setPending(j.id);
      setImportBefore(before);
      setFile(null);
      setLink("");
    } catch (e) {
      if (e instanceof ApiError && e.message === "aborted") return;
      const err = e instanceof ApiError ? e : new ApiError(String(e), null, 0);
      clientLog("import.start_failed", { name: f?.name ?? null, status: err.status, message: err.message }, "error");
      setError(err);
    } finally {
      setBusy(false);
      setUpload(null);
    }
  };
  startRef.current = (f?: File) => {
    if (busy) return; // one upload at a time: the picked file stays shown with its Find clips button
    void start(undefined, f);
  };

  // 1.2.78: the built-in sample project (no video of your own needed, a result in under a minute)
  const trySample = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await easyApi.sample();
      if (r.project_id) go(href.project(r.project_id));
      else if (r.job) {
        writePending(r.job.id);
        setPending(r.job.id);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(String(e), null, 0));
    } finally {
      setBusy(false);
    }
  };

  const can = !busy && !pending && (!!file || link.trim().length > 3);
  const working = !!pending;

  if (fresh && !working && !file && !busy && !error) {
    if (!recent) return <main className="page ez-page" aria-busy="true" />;
    if (!recent.length)
      return (
        <main className="page ez-page">
          <FirstChoice onClips={choose} onPhotos={() => (choose(), go(href.slideshows))} />
        </main>
      );
  }

  return (
    <main className="page ez-page">
      <div className="ez-hero">
        <h1 className="display">{t("easy.create_title")}</h1>
        <p className="lede">{t("easy.create_lede")}</p>
        <div className="ez-lang">
          <LanguageSwitcher big />
        </div>
      </div>

      {/* the speech and AI files, when the video path needs them (the photo path never asks) */}
      {chosen && state?.setup_needed && <SetupDownloads />}
      <div className="sl-home-row">
      {working ? (
        <div className="ez-working">
          {importBefore && <AlreadyShared h={importBefore} />}
          <EasyProgress
            steps={[
              { key: "download", status: "active", progress: job?.status === "running" ? job.progress : null },
              { key: "transcribe", status: "todo", progress: null },
              { key: "find", status: "todo", progress: null },
              { key: "titles", status: "todo", progress: null },
              { key: "render", status: "todo", progress: null },
            ]}
            eta={null}
          />
        </div>
      ) : (
        <form
          className="ez-create"
          onSubmit={(e) => {
            e.preventDefault();
            if (can) start();
          }}
        >
          <div
            className={`ez-drop${drag ? " drag" : ""}${file ? " has-file" : ""}`}
            data-tour="drop"
            onDragOver={(e) => {
              e.preventDefault();
              setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              setDrag(false);
              if (mayBePhotos(e.dataTransfer)) return; // 1.2.117 photos or a folder: the app-wide guard (CoreFlowGuard)
              e.preventDefault();
              e.stopPropagation();
              pick(e.dataTransfer.files?.[0]);
            }}
          >
            <span className="ez-drop-icon" aria-hidden="true">
              <Icon name={file ? "film" : "upload"} size={30} />
            </span>
            {file ? (
              <div className="ez-file">
                <strong dir="auto">{file.name}</strong>
                <span className="muted mono">{(file.size / 1024 ** 3).toFixed(2)} GB</span>
                <button type="button" className="link-btn" onClick={() => setFile(null)}>
                  {t("easy.change_video")}
                </button>
              </div>
            ) : (
              <>
                <strong className="ez-drop-title">{t("easy.drop_title")}</strong>
                <label className="ez-link">
                  <span className="sr-only">{meta?.is_local ? t("easy.link_label_local") : t("easy.link_label")}</span>
                  <Icon name="link" size={18} />
                  <input
                    className="input"
                    dir="ltr"
                    value={link}
                    placeholder={t("easy.link_placeholder")}
                    onChange={(e) => setLink(e.target.value)}
                    onPaste={(e) => {
                      const f = e.clipboardData.files?.[0];
                      if (f) {
                        e.preventDefault();
                        pick(f);
                      }
                    }}
                  />
                  {/* polish-1: no big "Find clips" button any more; a link starts with Enter or this */}
                  {link.trim().length > 3 && (
                    <button type="submit" className="btn btn-primary btn-sm icon-btn ez-link-go" disabled={!can}
                      aria-label={t("easy.find_clips")} title={t("easy.find_clips")}>
                      {busy ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="chevron-right" className="flip-rtl" />}
                    </button>
                  )}
                </label>
                <button type="button" className="link-btn ez-choose" onClick={() => input.current?.click()}>
                  {t("easy.choose_file")}
                </button>
              </>
            )}
            <input ref={input} type="file" accept="video/*,.mkv,.flv,.ts" hidden onChange={(e) => pick(e.target.files?.[0])} />
            {upload != null && (
              <div className="ez-upload-bar">
                <ProgressBar value={upload} label={t("easy.sending")} />
                <span className="muted">{t("easy.sending_pct", { p: num(Math.round(upload * 100)) })}</span>
              </div>
            )}
          </div>

          {before && <AlreadyShared h={before} />}
          {!file && !link && (
            <div className="ez-sample" data-tour="sample">
              <span className="muted">{t("sample.no_video")}</span>
              <button type="button" className="btn btn-sm" onClick={trySample} disabled={busy || !!pending}>
                <Icon name="play" size={14} /> {t("sample.try")}
              </button>
            </div>
          )}
          <div className="ez-create-row" data-tour="find">
            <ModeChip value={mode} onChange={setMode} allowAuto showLabel />
            {/* 1.2.122 "Bleep swears" for THIS video (starts as in Settings) */}
            <span className="ez-chip ez-bleep" data-testid="import-bleep" data-on={bleep ? "1" : "0"}>
              <span className="ez-chip-label">{t("bleep.switch")}</span>
              <Toggle checked={bleep} onChange={pickBleep} label={`${t("bleep.switch")}, ${t("bleep.video_hint")}`} disabled={busy} describedBy="ez-bleep-note" />
            </span>
          </div>
          <StoryPick disabled={busy} />
          <div id="ez-bleep-note" aria-live="polite">
            {!bleep && (
              <p className="muted ez-hint ez-bleep-note" role="note">
                {t("bleep.off_note")}
              </p>
            )}
          </div>
          {error && (
            <div className="notice notice-danger" role="alert">
              <Icon name="alert" />
              <div>
                <div className="notice-title">{codedError(t, error.code, error.message).message}</div>
                {codedError(t, error.code, error.message, error.hint).hint && <div className="muted">{codedError(t, error.code, error.message, error.hint).hint}</div>}
                <ImportFix code={error.code} onRetry={lastLink.current ? () => void start(lastLink.current) : undefined} onPickFile={() => input.current?.click()} />
              </div>
            </div>
          )}
        </form>
      )}

      {/* 1.2.117: photos instead of a video */}
      <a className="sl-home" href={href.slideshows} data-testid="sl-home">
        <span className="sl-home-icon" aria-hidden="true">
          <Icon name="image" size={34} />
        </span>
        <span>
          <b>{t("slideshow.home_title")}</b>
          <span>{t("slideshow.home_text")}</span>
        </span>
        <Icon name="chevron-right" size={26} className="flip-rtl" />
      </a>
      </div>

      {!chosen && <ConnectChannelCard />}

      {recent && recent.length > 0 && (
        <section className="ez-recent" aria-labelledby="ez-recent-title">
          <h2 id="ez-recent-title">{t("easy.recent")}</h2>
          <ul className="ez-recent-list">
            {recent.slice(0, 8).map((p) => (
              <li key={p.id}>
                <a className="ez-recent-item" href={href.project(p.id)} data-vt-item={p.id} onClick={() => rememberOpened(p.id, p.title)}>
                  <span className="ez-recent-thumb">
                    {p.duration ? <img src={urls.thumb(p.id, String(p.clips))} alt="" loading="lazy" /> : <Icon name="film" />}
                  </span>
                  <span className="ez-recent-text">
                    <b dir="auto" data-vt-title>{p.title}</b>
                    <span className="muted">
                      {p.busy ? t("easy.recent_working") : p.clips ? t("easy.recent_clips", { n: p.clips }) : t("easy.recent_empty")}
                      {p.duration ? `, ${fmtTime(p.duration)}` : ""}
                    </span>
                    <ChannelSource c={p.channel} />
                  </span>
                  <Icon name="chevron-right" size={18} className="flip-rtl" />
                </a>
                <button className="btn btn-ghost icon-btn ez-recent-del" onClick={() => setDeleting(p.id)}
                  aria-label={t("trash.delete_named", { title: p.title })} title={t("trash.delete_project")}>
                  <Icon name="trash" size={15} />
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {deleting && (
        <DeleteDialog
          projectId={deleting}
          clipIds={null}
          onClose={() => setDeleting(null)}
          onDeleted={(item) => {
            setDeleting(null);
            load();
            undoDelete(item, load);
          }}
        />
      )}
      <p className="ez-trash-link">
        <a className="link-btn" href={href.trash}>
          <Icon name="trash" size={13} /> {t("trash.title")}
        </a>
      </p>
    </main>
  );
}
