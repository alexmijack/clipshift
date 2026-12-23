import { lazy, Suspense, useEffect, useState, type ComponentType } from "react";
import { api } from "./api";
import { GovernorWidget } from "./components/Governor";
import { useAppState } from "./appstate";
import { UpdateBar, WindowFallbackNote } from "./components/UpdateBar";
import { BrandMark } from "./components/Brand";
import { Icon } from "./components/Icons";
import {
  DevBanner,
  Footer,
  StaleServerBar,
  WhatsNew,
} from "./components/Shell";
import { IgManualBar } from "./components/IgManual";
import { YoutubeSignedOutBanner } from "./components/YoutubeConnect";
import { SetupBanner } from "./components/SetupDownloads";
import Launch from "./components/Launch";
import { FirstStart } from "./components/Welcome";
import { jobLabel, Sep } from "./components/ui";
import { useI18n } from "./i18n";
import { isActive, useJobs } from "./jobs";
import Library from "./pages/Library";
import ProjectPage from "./pages/Project";
import EasyHome from "./pages/EasyHome";
import { EasyTour, SimpleViewButton, tourAsked, tourOver } from "./components/Easy";
import { useUiMode } from "./uimode";
import { HandoffHost } from "./components/Handoff";
import { CoreFlowGuard } from "./components/CoreFlowGuard";
import { DiskNotice } from "./components/DiskSpace";
/** A screen whose code loads when it is first needed. Once loaded it is drawn right away: React's own lazy()
 *  always starts with one empty frame, which a page change would show (1.2.112). */
function screen<P extends object>(load: () => Promise<{ default: ComponentType<P> }>) {
  let ready: ComponentType<P> | null = null;
  const get = () =>
    load().then((m) => {
      ready = m.default;
      return m;
    });
  const Later = lazy(get) as unknown as ComponentType<P>;
  const Screen = (props: P) => {
    const [Comp] = useState<{ c: ComponentType<P> }>(() => ({ c: ready ?? Later })); // never changes while it is open
    return <Comp.c {...props} />;
  };
  Screen.preload = get;
  return Screen;
}
const EasyProject = screen(() => import("./pages/EasyProject"));
const EasyLibrary = screen(() => import("./pages/EasyLibrary"));
const EasySettings = screen(() => import("./pages/EasySettings"));
// Less used screens load when first opened (smaller start-up bundle).
const BestOf = screen(() => import("./pages/BestOf"));
const Studio = screen(() => import("./pages/Studio"));
const Queue = screen(() => import("./pages/Queue"));
const Stats = screen(() => import("./pages/Stats"));
const ClipLibrary = screen(() => import("./pages/ClipLibrary"));
const Stories = screen(() => import("./pages/Stories"));
const Trash = screen(() => import("./pages/Trash"));
const Settings = screen(() => import("./pages/Settings"));
const Approve = screen(() => import("./pages/Approve"));
const Updates = screen(() => import("./pages/Updates"));
const ShareClips = screen(() => import("./pages/ShareClips"));
const UploadHistory = screen(() => import("./pages/UploadHistory"));
const SlideshowList = screen<object>(async () => ({ default: (await import("./pages/Slideshow")).SlideshowList }));
const SlideshowEditor = screen<{ id: string }>(async () => ({ default: (await import("./pages/Slideshow")).SlideshowEditor }));
import { MoreMenu } from "./components/MoreMenu";
import { ShareNotices } from "./components/ShareNotices";
import { AssistBar } from "./components/AssistBar";
import { BugReportHost } from "./components/BugReport";
import { href, setPreloader, useRoute, type Route } from "./router";
import { useScrolled } from "./scrolled";
import { useTheme } from "./theme";

// 1.2.112: the screen's code is fetched before the page change starts (router.ts), so the blend shows the new page
type Screens = Partial<Record<Route["name"], { preload: () => Promise<unknown> }>>;
const CODE: Screens = {
  bestof: BestOf, studio: Studio, queue: Queue, stats: Stats, stories: Stories, trash: Trash, approve: Approve, updates: Updates,
  share: ShareClips, history: UploadHistory, slideshows: SlideshowList, slideshow: SlideshowEditor,
};
const EASY_CODE: Screens = { project: EasyProject, publish: EasyLibrary, settings: EasySettings };
const PRO_CODE: Screens = { publish: ClipLibrary, settings: Settings };

/** The simple screen: three places, the theme and the small "..." menu. Nothing else (1.2.102: no Pro switch). */
function EasyTopBar() {
  const route = useRoute();
  const { t } = useI18n();
  const [theme, , toggle] = useTheme();
  const { connected } = useJobs();
  return (
    <header className="topbar ez-topbar">
      <a className="brand" href={href.library} aria-label="ClipShift">
        <span className="brand-mark">
          <BrandMark />
        </span>
        <span className="brand-name">ClipShift</span>
      </a>
      <nav className="nav">
        <a
          href={href.library}
          aria-current={
            route.name === "library" || (route.name === "project" && route.from !== "library") || route.name === "share" ||
            route.name === "slideshows" || route.name === "slideshow"
              ? "page"
              : undefined
          }
        >
          {t("easy.nav_create")}
        </a>
        <a
          href={href.publish()}
          aria-current={
            route.name === "publish" || route.name === "history" || (route.name === "project" && route.from === "library")
              ? "page"
              : undefined
          }
        >
          {t("easy.nav_library")}
        </a>
        <a
          href={href.settings}
          aria-current={
            route.name === "settings" || route.name === "trash"
              ? "page"
              : undefined
          }
        >
          {t("nav.settings")}
        </a>
      </nav>
      <div className="topbar-spacer" />
      <div className="topbar-actions">
        {!connected && (
          <span className="chip chip-danger" title={t("common.offline")}>
            <span className="dot" />
            offline
          </span>
        )}
        <button
          className="btn btn-ghost icon-btn"
          onClick={toggle}
          aria-label={t("theme.toggle")}
          title={theme === "dark" ? t("theme.light") : t("theme.dark")}
        >
          <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>
        <MoreMenu />
      </div>
    </header>
  );
}

function TopBar() {
  const route = useRoute();
  const { t, num } = useI18n();
  const [theme, , toggle] = useTheme();
  const { jobs, connected } = useJobs();
  const active = jobs.filter(isActive);
  const running = active.find((j) => j.status === "running") ?? active[0];

  return (
    <header className="topbar">
      <a className="brand" href={href.library} aria-label="ClipShift">
        <span className="brand-mark">
          <BrandMark />
        </span>
        <span className="brand-name">ClipShift</span>
      </a>
      <nav className="nav">
        <a
          href={href.library}
          aria-current={
            ["library", "project", "bestof", "stories", "slideshows", "slideshow"].includes(route.name) &&
            !(route.name === "project" && route.from === "library")
              ? "page"
              : undefined
          }
        >
          {t("nav.library")}
        </a>
        <a
          href={href.publish()}
          aria-current={route.name === "publish" || (route.name === "project" && route.from === "library") ? "page" : undefined}
        >
          {t("nav.publish")}
        </a>
        <a
          href={href.settings}
          aria-current={
            route.name === "settings" || route.name === "trash"
              ? "page"
              : undefined
          }
        >
          {t("nav.settings")}
        </a>
      </nav>
      <div className="topbar-spacer" />
      <div className="topbar-actions">
        {!connected && (
          <span className="chip chip-danger" title={t("common.offline")}>
            <span className="dot" />
            offline
          </span>
        )}
        <SimpleViewButton />
        <GovernorWidget />
        {running && (
          <a
            className="job-pill"
            href={href.queue}
            title={t("jobs.running", { n: active.length })}
          >
            {running.paused ? (
              <Icon name="pause" size={13} />
            ) : (
              <span className="spinner" style={{ width: 12, height: 12 }} />
            )}
            <b>{jobLabel(running, t, num)}</b>
            {active.length > 1 && <span>+{active.length - 1}</span>}
          </a>
        )}
        <button
          className="btn btn-ghost icon-btn"
          onClick={toggle}
          aria-label={t("theme.toggle")}
          title={theme === "dark" ? t("theme.light") : t("theme.dark")}
        >
          <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>
        <MoreMenu pro />
      </div>
    </header>
  );
}

/** "Shutting down in 42 s" - visible on every page while the countdown runs. */
function ShutdownBanner() {
  const { t, num } = useI18n();
  const { shutdown, shutdownAt } = useJobs();
  const [, tick] = useState(0);
  const counting = shutdown?.countdown != null;
  useEffect(() => {
    if (!counting) return;
    const id = window.setInterval(() => tick((n) => n + 1), 250);
    return () => window.clearInterval(id);
  }, [counting]);
  if (!shutdown) return null;
  if (shutdown.countdown == null) {
    return shutdown.fired_at &&
      shutdown.dry_run &&
      Date.now() / 1000 - shutdown.fired_at < 20 ? (
      <div className="shutdown-banner" role="status">
        <Icon name="power" size={18} />
        <span>{t("shutdown.dry_fired")}</span>
      </div>
    ) : null;
  }
  const left = Math.max(
    0,
    Math.ceil(shutdown.countdown - (performance.now() - shutdownAt) / 1000),
  );
  return (
    <div className="shutdown-banner" role="alert">
      <Icon name="power" size={18} />
      <span>
        <b>{t("shutdown.title")}</b> {t("shutdown.in", { s: num(left) })}
        {shutdown.dry_run && (
          <span className="muted"><Sep />{t("queue.shutdown_dry")}</span>
        )}
      </span>
      <button
        className="btn btn-primary btn-sm"
        onClick={() => api.cancelShutdown()}
        autoFocus
      >
        {t("shutdown.cancel")}
      </button>
    </div>
  );
}

export default function App() {
  const route = useRoute();
  const { state, set } = useAppState();
  const { mode, update: updateUi } = useUiMode();
  const easy = mode === "easy";
  useScrolled();
  useEffect(() => setPreloader((r) => ((easy ? EASY_CODE : PRO_CODE)[r.name] ?? CODE[r.name])?.preload() ?? Promise.resolve()), [easy]);
  const [splashDone, setSplashDone] = useState(false);
  const [onboarded, setOnboarded] = useState(false);
  const [manualWhatsNew, setManualWhatsNew] = useState(false);
  const [whatsNewClosed, setWhatsNewClosed] = useState(false);
  const showOnboarding = splashDone && !onboarded && !!state?.onboarding;
  const autoWhatsNew =
    splashDone && !showOnboarding && !!state?.whats_new && !whatsNewClosed;
  const showTour =
    easy &&
    splashDone &&
    !showOnboarding &&
    !autoWhatsNew &&
    !manualWhatsNew &&
    tourAsked() &&
    route.name === "library";
  const closeWhatsNew = () => {
    if (autoWhatsNew && state?.whats_new)
      api
        .whatsNewSeen(state.whats_new)
        .then(set)
        .catch(() => {});
    setWhatsNewClosed(true);
    setManualWhatsNew(false);
  };
  if (route.name === "approve") {
    // The phone approval page: full screen, no top bar (an installable web app on the Wi-Fi).
    return (
      <>
        <Suspense fallback={null}>
          <Approve />
        </Suspense>
        {!splashDone && <Launch onDone={() => setSplashDone(true)} />}
      </>
    );
  }
  return (
    <>
      <CoreFlowGuard />
      {easy ? <EasyTopBar /> : <TopBar />}
      <StaleServerBar />
      <UpdateBar />
      <WindowFallbackNote />
      <DevBanner />
      <DiskNotice />
      <YoutubeSignedOutBanner />
      <SetupBanner />
      <IgManualBar />
      <AssistBar />
      <ShutdownBanner />
      <BugReportHost />
      <div
        className="page-fx"
        key={mode + route.name + ("id" in route ? `:${route.id}` : "")}
      >
        <Suspense fallback={null}>
          {route.name === "library" && (easy ? <EasyHome /> : <Library />)}
          {route.name === "settings" &&
            (easy ? <EasySettings /> : <Settings />)}
          {route.name === "studio" && <Studio tab={route.tab} />}
          {route.name === "project" &&
            (easy ? (
              <EasyProject key={route.id} id={route.id} fromLibrary={route.from === "library"} />
            ) : (
              <ProjectPage key={route.id} id={route.id} />
            ))}
          {route.name === "bestof" && <BestOf key={route.id} id={route.id} />}
          {route.name === "stories" && <Stories key={route.id} id={route.id} />}
          {route.name === "share" && <ShareClips key={route.id} id={route.id} />}
          {route.name === "queue" && <Queue />}
          {route.name === "stats" && <Stats />}
          {route.name === "publish" &&
            (easy ? <EasyLibrary /> : <ClipLibrary view={route.view} />)}
          {route.name === "trash" && <Trash />}
          {route.name === "updates" && <Updates />}
          {route.name === "history" && <UploadHistory />}
          {route.name === "slideshows" && <SlideshowList />}
          {route.name === "slideshow" && <SlideshowEditor key={route.id} id={route.id} />}
        </Suspense>
      </div>
      <Footer onWhatsNew={() => setManualWhatsNew(true)} />
      <HandoffHost />
      <ShareNotices />
      {(autoWhatsNew || manualWhatsNew) && state && (
        <WhatsNew
          version={state.whats_new ?? state.version}
          onClose={closeWhatsNew}
        />
      )}
      {showOnboarding && <FirstStart onDone={() => setOnboarded(true)} />}
      {showTour && <EasyTour onDone={() => (tourOver(), updateUi({ tour_done: true }))} />}
      {!splashDone && <Launch ready={!!state} onDone={() => setSplashDone(true)} />}
    </>
  );
}
