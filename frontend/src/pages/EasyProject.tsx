// Easy mode, 1.2.68: three steps only. 1 the video was dropped in (Home) -> 2 the Shorts appear in
// one big grid, all at once -> 3 tick YouTube / Instagram / TikTok and press Share. Notices say per
// clip "Shared to YouTube ✓" (with the link) or what went wrong. Everything else is in Pro mode.
import { plainError } from "../plainerror";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api, easyApi, urls, type EasyView } from "../api";
import { ClipEditor } from "../components/ClipEditor";
import { EasyProgress } from "../components/Easy";
import { ShareSheet } from "../components/ShareSheet";
import { Icon } from "../components/Icons";
import { useI18n } from "../i18n";
import { useJobs } from "../jobs";
import { href } from "../router";
import { openedTitle } from "../vt";
import { shareChanged } from "../share";
import { ShareBoardView } from "./ShareClips";
import MatchTimeline from "../components/MatchTimeline";
import { LongCard } from "../components/LongVideo";
import { useLong } from "../long";

export default function EasyProject({ id, fromLibrary = false }: { id: string; fromLibrary?: boolean }) {
  const { t } = useI18n();
  const { finishedTick } = useJobs();
  const [view, setView] = useState<EasyView | null>(null);
  const [missing, setMissing] = useState(false);
  const prepared = useRef(false);
  // 1.2.85: a clip by hand also while the video is worked on, or when no clips were found
  const [cutting, setCutting] = useState(false);
  const [cutFrom, setCutFrom] = useState<{ start: number; end: number } | null>(null); // 1.2.93 "Clip from here"
  const [sharing, setSharing] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      // the first call starts what the clips still need (renders); later ones only read
      const v = prepared.current ? await easyApi.view(id) : await easyApi.prepare(id);
      prepared.current = true;
      setView(v);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setMissing(true);
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load, finishedTick]);
  const working = view?.state === "working";
  const nClips = view?.clips.length ?? 0;
  useEffect(() => {
    if (nClips) shareChanged(); // new Shorts are ready: the board shows them at once
  }, [nClips]);
  useEffect(() => {
    const iv = window.setInterval(() => document.visibilityState === "visible" && load(), working ? 2000 : 20000);
    return () => window.clearInterval(iv);
  }, [working, load]);

  if (missing) {
    return (
      <main className="page ez-page">
        <div className="empty">
          <Icon name="film" size={30} />
          <h1 className="display">{t("easy.missing")}</h1>
          <a className="btn btn-primary btn-lg" href={href.library}>
            {t("easy.new_video")}
          </a>
        </div>
      </main>
    );
  }
  if (!view) {
    return (
      <main className="page ez-page" aria-busy="true">
        {/* 1.2.112: opened from a list: its title is known, show it at once (it flies here from the list) */}
        {openedTitle(id) ? (
          <h1 className="display ez-opening" dir="auto" data-vt-project>
            {openedTitle(id)}
          </h1>
        ) : (
          <div className="skeleton" style={{ height: 40, width: "50%", marginBottom: 24 }} />
        )}
        <div className="ez-grid">
          {[0, 1, 2].map((i) => (
            <div key={i} className="skeleton ez-card-skel" />
          ))}
        </div>
      </main>
    );
  }

  const hasClips = view.clips.length > 0;
  return (
    <main className="page ez-page share-page">
      {/* 1.2.82: opened from the Library -> back to the Library (it said "New video") */}
      <a className="ez-back" href={fromLibrary ? href.publish() : href.library}>
        <Icon name="chevron-left" size={16} className="flip-rtl" /> {fromLibrary ? t("easy.nav_library") : t("easy.new_video")}
      </a>
      {!hasClips && (
        <div className="ez-head">
          <div className="ez-head-text">
            <h1 className="ez-title" dir="auto">
              {view.title}
            </h1>
          </div>
          {view.state !== "error" && (
            <button type="button" className="btn ce-new-btn" data-testid="ce-new" onClick={() => setCutting(true)}>
              <Icon name="scissors" /> {t("ce.new_btn")}
            </button>
          )}
        </div>
      )}
      {working && <EasyProgress steps={view.steps} eta={view.eta_seconds} compact={hasClips} />}
      {working && <EasyNow view={view} />}
      {/* 1.2.98: placeholder cards while the first clips are found (the real ones take their place) */}
      {working && !hasClips && view.state !== "error" && (
        <div className="ez-grid" aria-hidden="true" data-testid="ez-skeleton">
          {[0, 1, 2].map((i) => (
            <div key={i} className="skeleton ez-card-skel" />
          ))}
        </div>
      )}
      {working && view.pc?.slow && <SlowPcNote light={view.pc.light} />}
      {working && !!view.stuck_games?.length && <StuckGameNote games={view.stuck_games} />}
      {view.state === "error" && view.error && (
        <div className="notice notice-danger ez-error" role="alert">
          <Icon name="alert" />
          <div style={{ flex: 1 }}>
            <div className="notice-title">{t("easy.failed")}</div>
            <div className="muted">{plainError(view?.error?.message, view?.error?.hint).message}</div>
          </div>
          <button
            className="btn"
            onClick={() =>
              easyApi
                .retry(id)
                .then(setView)
                .catch(() => {})
            }
          >
            {t("common.retry")}
          </button>
        </div>
      )}
      {view.state === "empty" && !working && (
        <div className="empty">
          <Icon name="sparkles" size={30} />
          <h2 className="display">{t("easy.no_clips")}</h2>
          <p style={{ maxWidth: "46ch", margin: 0 }}>{t("easy.no_clips_body")}</p>
        </div>
      )}
      {hasClips && <ShareBoardView id={id} easy />}
      {view.state === "empty" && !working && <LongOnly pid={id} />}
      {/* 1.2.102: the full video + match timeline is there when you want it, folded away from the main screen */}
      {view.state !== "error" && (
        <details className="ez-match-fold" data-testid="ez-match-fold" open={!hasClips && !working ? true : undefined}>
          <summary>
            <Icon name="film" size={16} /> {t("pick.full_video")}
          </summary>
          <EasyMatch pid={id} rev={nClips} onClip={(r) => (setCutFrom(r), setCutting(true))} />
        </details>
      )}
      {cutting && (
        <ClipEditor
          pid={id}
          cid={null}
          initial={cutFrom}
          onClose={() => {
            setCutting(false);
            setCutFrom(null);
          }}
          onDone={() => {
            load();
            shareChanged();
          }}
          onShare={(cid) => setSharing(cid)}
        />
      )}
      {sharing && <ShareSheet pid={id} clipIds={[sharing]} onClose={() => setSharing(null)} onChanged={() => shareChanged()} />}
    </main>
  );
}

/** 1.2.109: no clip was found: the long video can still be made and shared. */
function LongOnly({ pid }: { pid: string }) {
  const { view, setView } = useLong(pid);
  return view && <LongCard pid={pid} view={view} setView={setView} />;
}

/** 1.2.93: the full video with the match timeline under it (find a missed moment, clip it). */
function EasyMatch({ pid, rev, onClip }: { pid: string; rev: number; onClip: (r: { start: number; end: number }) => void }) {
  const { t } = useI18n();
  const video = useRef<HTMLVideoElement>(null);
  const [bad, setBad] = useState(false);
  const tries = useRef(0);
  const [err, setErr] = useState("");
  if (bad) return null;
  // 1.2.99: one failed load (a busy PC, a dropped connection) used to hide the whole match section for good: try
  // again twice first; only a video that keeps failing hides it
  const onError = () => {
    const v = video.current;
    setErr(String(v?.error?.code ?? "?"));
    (window as unknown as { __matchVideoError?: string }).__matchVideoError = `${v?.error?.code ?? "?"} ${v?.error?.message ?? ""}`.trim();
    if (!v || tries.current >= 2) return setBad(true);
    tries.current += 1;
    window.setTimeout(() => v.load(), 1500 * tries.current);
  };
  return (
    <div className="ez-match" data-testid="ez-match" data-video-error={err || undefined}>
      <MatchTimeline
        media={
          <video
            ref={video}
            className="ez-match-video"
            src={urls.source(pid)}
            preload="metadata"
            controls
            playsInline
            aria-label={t("tl.video")}
            onError={onError}
          />
        }
        pid={pid}
        video={video}
        rev={rev}
        onSeek={(t) => {
          const v = video.current;
          if (v) v.currentTime = t;
        }}
        onClip={(r) => {
          video.current?.pause();
          onClip(r);
        }}
      />
    </div>
  );
}

/** 1.2.102: a game left open in the background still holds video memory: say it calmly, never close it. */
function StuckGameNote({ games }: { games: { name: string; vram_mb: number }[] }) {
  const { t } = useI18n();
  return (
    <div className="notice perf-note" role="status" data-testid="stuck-game" style={{ marginTop: 12, justifyContent: "flex-start", gap: 10 }}>
      <Icon name="gamepad" />
      <span>{t("stuck.note", { game: games[0].name })}</span>
    </div>
  );
}

function SlowPcNote({ light }: { light: boolean }) {
  const { t } = useI18n();
  const [on, setOn] = useState(light);
  const [busy, setBusy] = useState(false);
  return (
    <div className={`notice perf-note${on ? "" : " notice-warn"}`} role="status" style={{ marginTop: 12 }}>
      <span>
        {t("perf.slow_pc")} {on && t("perf.slow_pc_light")}
      </span>
      {!on && (
        <button
          className="btn btn-sm"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            api
              .saveSettings({ performance_preset: "light" })
              .then(() => setOn(true))
              .catch(() => {})
              .finally(() => setBusy(false));
          }}
        >
          {busy && <span className="spinner" />} {t("perf.use_light")}
        </button>
      )}
    </div>
  );
}

/** 1.2.98: one plain sentence about what happens now ("Writing down what is said... 40%",
 * "3 clips ready, the analysis goes on"); a first look says it can only be watched for now. */
function EasyNow({ view }: { view: EasyView }) {
  const { t, num } = useI18n();
  const active = view.steps.find((s) => s.status === "active");
  const n = view.clips.length;
  let text: string | null = null;
  if (view.preliminary) text = t("easy.now_first_look", { n: num(n) });
  else if (n > 0 && active && (active.key === "titles" || active.key === "render"))
    text = t("easy.now_clips_ready", { n: num(n), titled: num(view.titled ?? 0) });
  else if (active) {
    const pct = active.progress != null ? ` ${num(Math.round(active.progress * 100))}%` : "";
    text = `${t(`easy.now.${active.key}`)}${pct}`;
  }
  if (!text) return null;
  return (
    <p className={`ez-now${view.preliminary ? " ez-now-first" : ""}`} role="status" aria-live="polite" data-testid="ez-now">
      <Icon name={view.preliminary ? "eye" : "sparkles"} size={15} /> <span>{text}</span>
    </p>
  );
}
