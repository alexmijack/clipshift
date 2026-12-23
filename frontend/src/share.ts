// 1.2.66 "Share clips" board + 1.2.68 "share now": everything goes now, up to what YouTube
// really allows today; a choice for the rest; manual uploads; history; free up space.
import { req } from "./api";
import type { ClipPosts, PostError, PostMode, Target, TitleChoice } from "./multipost";

export type ShareKind = "not_shared" | "scheduled" | "working" | "shared" | "failed";

export interface ShareStatus {
  kind: ShareKind;
  shared: { platform: Target; url: string | null }[];
  planned: { platform: Target; at: string | null; by_hand: boolean }[];
  failed: { platform: Target; message: string | null; hint: string | null }[];
  busy: Target[];
  next_at: string | null;
  progress: number | null;
  /** 1.2.68: why a clip that should go now still waits (never silent) */
  waits: { platform: Target; code: string; message: string | null; hint?: string | null; next_try_at?: string | null }[];
  /** 1.2.68: YouTube kept it private although public was asked for */
  private: { platform: Target; studio_url: string | null }[];
  /** 1.2.119: why a platform with your own key goes the helped way after all */
  notes?: { platform: Target; code: string; service: string }[];
  /** 1.2.70: filled in in your browser, waiting for your click on Post (or "did you post it?") */
  assist?: ({ platform: Target } & import("./assist").AssistSnap)[];
}

export interface ShareCard {
  id: string;
  rank: number;
  title: string;
  duration: number;
  start: number;
  end: number;
  peak: number;
  viral_score: number | null;
  viral_label: string | null;
  video: { kind: "clip"; stamp: string } | { kind: "source" } | { kind: "none" };
  status: ShareStatus;
  posts: ClipPosts;
  /** 1.2.85: a clip made by hand ("Manual" badge, no score) */
  manual?: boolean;
  /** 1.2.94: a clip made by hand that was scored ("Score it" in the score panel) */
  scored?: boolean | null;
  /** 1.2.89: 3 title options, one tap */
  title_choice?: TitleChoice;
  /** 1.2.90: the Swipe-to-pick decision ("skip" = the board's "Skipped" filter; nothing is deleted) */
  deck?: DeckDecision | null;
  /** 1.2.102: ticked to share (high score / your tick / Quick pick's pick); only clips not shared yet */
  checked?: boolean;
  /** 1.2.122 "Bleep swears" of this clip (clip > video > on) */
  bleep?: boolean;
}

export type DeckDecision = "pick" | "skip";

/** 1.2.90 Swipe to pick: the clips not shared anywhere yet, best score first, with each one's decision. */
export interface Deck {
  project_id: string;
  title: string;
  cards: (ShareCard & { decision: DeckDecision | null })[];
  log: string[];
  picked: number;
  skipped: number;
  position: number;
  total: number;
}

export interface DeckCounts {
  picked: number;
  skipped: number;
  log: string[];
}

const D = (pid: string) => `/api/deck/${encodeURIComponent(pid)}`;

export const deckApi = {
  get: (pid: string) => req<Deck>("GET", D(pid)),
  decide: (pid: string, clip_id: string, decision: DeckDecision) => req<DeckCounts>("POST", `${D(pid)}/decide`, { clip_id, decision }),
  undo: (pid: string) => req<DeckCounts & { undone: string | null }>("POST", `${D(pid)}/undo`),
  restore: (pid: string, clips: string[]) => req<DeckCounts>("POST", `${D(pid)}/restore`, { clips }),
  again: (pid: string) => req<DeckCounts>("POST", `${D(pid)}/again`),
  /** 1.2.102: the Share board's tick boxes (tick = pick, untick = skip) */
  check: (pid: string, clips: string[], on: boolean) => req<DeckCounts>("POST", `${D(pid)}/check`, { clips, on }),
};

/** What YouTube really allows today (its upload bucket; 100 a day by default). */
export interface DailyLimit {
  limit: number;
  used: number;
  left: number;
  max: number;
  resets_at: string;
  connected?: boolean;
  /** 1.2.75: with the shared client "left" is not exact (one pool for everyone) */
  mode?: "own" | "shared" | null;
  exact?: boolean;
  mine_today?: number;
  exhausted?: boolean;
}

export interface HistorySummary {
  count: number;
  by_platform: Partial<Record<Target, number>>;
  first_at: string | null;
  last_at: string | null;
  clips: number;
}

export interface SourceHistory {
  fingerprint: string | null;
  before: HistorySummary | null;
  before_projects: string[];
}

export interface ProjectHistory {
  fingerprint: string | null;
  before: HistorySummary | null;
  before_projects: string[];
  here: HistorySummary;
}

export interface SpaceView {
  bytes: number;
  source_bytes: number;
  render_bytes: number;
  original: { path: string; bytes: number } | null;
  clips: number;
  shared: number;
  all_shared: boolean;
  any_shared: boolean;
  waiting: { clip_id: string; platform: Target; status: string }[];
  freed_at: string | null;
  freed_bytes: number | null;
}

export interface HistoryRow {
  key: string;
  at: string;
  project_id: string;
  project_title: string;
  clip_id: string;
  title: string;
  game: string | null;
  platform: Target;
  url: string | null;
  video_id: string | null;
  manual: boolean;
  private: boolean;
  /** 1.2.108 YouTube: how YouTube shows it (asked after the upload), null = not known yet */
  yt_kind?: "short" | "video" | null;
  /** a 16:9 upload: a normal video on purpose */
  wide?: boolean | null;
}

export interface ManualView {
  project_id: string;
  clip_id: string;
  platform: Target;
  status: "idle" | "preparing" | "ready" | "failed" | "shared";
  file: string | null;
  folder: string | null;
  error: { message: string; hint: string | null } | null;
  url: string | null;
  fixed: string[];
  upload_page: string;
  texts: { title: string; description: string; hashtags: string; caption: string };
  progress: number | null;
}

export interface SharePlatform {
  platform: Target;
  name: string;
  usable: boolean;
  waits_reconnect?: boolean;
  connected: boolean;
  mode: PostMode;
  by_hand: boolean;
  manual: boolean;
  handle: string | null;
  avatar?: boolean;
  connected_at?: string | number | null;
  pill: string;
  auto_note: "assist" | "tiktok_beta" | "tiktok_manual" | "ig_manual" | "ig_browser" | null;
  assist?: boolean;
  /** 1.2.119: goes by itself with your own key at this service ("Zernio") */
  service?: string | null;
  /** Facebook without a connected Page: goes by hand */
  no_page?: boolean;
}

/** 1.2.116 "Share everywhere": why a platform was left out (the others go). */
export interface LeftOut {
  code: string;
  message?: string | null;
  hint?: string | null;
  params?: Record<string, string | number>;
}

export interface BatchRow {
  clip_id: string;
  title: string;
  when: string;
  state: "queued" | "starting" | "done" | "failed";
  platforms: Target[];
  error: PostError | null;
  left?: Partial<Record<Target, LeftOut>>;
}

export interface Batch {
  id: string;
  started_at: number;
  finished_at: number | null;
  state: "running" | "done" | "stopped" | "waiting" | "undone";
  /** 1.2.79: a "waiting" batch starts at this time (seconds) unless Undo is pressed */
  go_at?: number | null;
  rows: BatchRow[];
  skipped: { clip_id: string; reason: string }[];
  dismissed?: boolean;
}

export interface ShareBoard {
  project_id: string;
  title: string;
  clips: ShareCard[];
  limit: DailyLimit;
  platforms: Record<Target, SharePlatform>;
  targets: Target[];
  batch: Batch | null;
  ig_gap_hours: number;
  history: ProjectHistory | null;
  space: SpaceView;
  language: string;
  language_set: boolean;
  has_source: boolean;
  /** 1.2.85: "Free up space" deleted the full video */
  source_freed?: boolean;
  /** "stream" | "slideshow" (1.2.72) */
  kind?: string;
}

export interface PlanPlatform {
  platform: Target;
  when: string; // "now" | ISO
  moved: "ig_pace" | null;
  mode: PostMode;
  by_hand: boolean;
  manual: boolean;
  /** over today's YouTube uploads: "ask" until a choice is made */
  over: "ask" | "manual" | "tomorrow" | "date" | null;
  force_manual?: boolean;
  /** 1.2.79: goes at the time picked in the share sheet's "More options" */
  scheduled?: boolean;
}

export interface PlanProblem {
  platform: Target | "all";
  code: string;
  fix: string | null;
  params: Record<string, string | number>;
}

export interface PlanRow {
  clip_id: string;
  title?: string;
  duration?: number;
  already: { platform: Target; status: string; url: string | null; at: string | null }[];
  not_connected?: Target[];
  platforms: PlanPlatform[];
  skipped: "already" | "no_platform" | "missing" | "cant" | null;
  problems: PlanProblem[];
  /** platforms this clip can't go to (too long / too short there): left out with the reason */
  dropped?: PlanProblem[];
  warnings?: ({ code: "ig_pace"; hours: number; last_at: string | null } | { code: "hand_fix"; platform: Target; problem: string })[];
  left?: Partial<Record<Target, LeftOut>>;
  day?: string;
  when?: string;
  rolled?: boolean;
}

export interface SharePlan {
  rows: PlanRow[];
  limit: DailyLimit;
  uses_today: number;
  left_after: number;
  days: { day: string; count: number }[];
  count: number;
  skipped: number;
  duplicates: number;
  problems: number;
  needs_consent: boolean;
  /** 1.2.119: TikTok goes with your own key: its one line belongs next to the button */
  tiktok_line?: boolean;
  platforms: Record<Target, SharePlatform>;
  ig_gap_hours: number;
  over: number;
  overflow: Overflow | null;
  overflow_at: string | null;
  warnings: number;
  when?: string;
}

export type Overflow = "manual" | "tomorrow" | "date";

export interface ShareBody {
  clips: string[];
  platforms: Target[];
  per_clip?: Record<string, { platforms: Target[] }>;
  /** 1.2.116: every platform at once, nothing is asked */
  everywhere?: boolean;
  consent?: boolean;
  overflow?: Overflow;
  overflow_date?: string;
  /** 1.2.117: the user finishes these platforms themselves this time (to add music there) */
  by_hand?: Target[];
  /** 1.2.79: "now" or an ISO time for the whole share */
  when?: string;
  /** 1.2.79 (publish): wait this many seconds first; Undo stops it before anything is sent */
  undo_s?: number;
}

const S = (pid: string) => `/api/share/${encodeURIComponent(pid)}`;

export const shareApi = {
  board: (pid: string) => req<ShareBoard>("GET", S(pid)),
  plan: (pid: string, body: ShareBody) => req<SharePlan>("POST", `${S(pid)}/plan`, body),
  publish: (pid: string, body: ShareBody) => req<{ batch: Batch; plan: SharePlan }>("POST", `${S(pid)}/publish`, body),
  unschedule: (pid: string, clips: string[]) =>
    req<{ done: { clip_id: string; platform: Target }[]; errors: { clip_id: string; message: string }[] }>("POST", `${S(pid)}/unschedule`, { clips }),
  retry: (pid: string, clips: string[]) =>
    req<{ done: { clip_id: string; platform: Target }[]; errors: { clip_id: string; message: string; hint: string | null }[] }>(
      "POST",
      `${S(pid)}/retry`,
      { clips },
    ),
  undo: (pid: string, batch_id: string) => req<{ batch: Batch }>("POST", `${S(pid)}/batch/undo`, { batch_id }),
  go: (pid: string, batch_id: string) => req<{ batch: Batch | null }>("POST", `${S(pid)}/batch/go`, { batch_id }),
  dismiss: (pid: string) => req<{ batch: Batch | null }>("POST", `${S(pid)}/batch/dismiss`),
  limit: () => req<DailyLimit>("GET", "/api/share/limit"),
  space: (pid: string) => req<SpaceView>("GET", `/api/space/${encodeURIComponent(pid)}`),
  freeSpace: (pid: string, original: boolean) =>
    req<{ freed: number; files: number; space: SpaceView }>("POST", `/api/space/${encodeURIComponent(pid)}/free`, { confirm: true, original }),
  history: (q: string, platform?: Target) =>
    req<{ rows: HistoryRow[]; total: number; all: number }>(
      "GET",
      `/api/history?q=${encodeURIComponent(q)}${platform ? `&platform=${platform}` : ""}`,
    ),
  projectHistory: (pid: string) => req<ProjectHistory>("GET", `/api/history/project/${encodeURIComponent(pid)}`),
  sourceHistory: (fp: string) => req<SourceHistory>("GET", `/api/history/source?fp=${encodeURIComponent(fp)}`),
  pathHistory: (path: string) => req<SourceHistory>("POST", "/api/history/check-path", { path }),
  setLanguage: (pid: string, language: string) =>
    req<{ language: string }>("PUT", `/api/projects/${encodeURIComponent(pid)}/content-language`, { language }),
};

const MAN = (pid: string, cid: string, p: Target) =>
  `/api/manual/${encodeURIComponent(pid)}/${encodeURIComponent(cid)}/${p}`;

export const manualApi = {
  view: (pid: string, cid: string, p: Target) => req<ManualView>("GET", MAN(pid, cid, p)),
  prepare: (pid: string, cid: string, p: Target) => req<ManualView>("POST", MAN(pid, cid, p)),
  open: (pid: string, cid: string, p: Target) => req<{ ok: boolean; folder: string }>("POST", `${MAN(pid, cid, p)}/open`),
  done: (pid: string, cid: string, p: Target, url: string) => req<ManualView>("POST", `${MAN(pid, cid, p)}/done`, { url }),
};

/** "4.6 GB" */
export function gb(bytes: number, num: (n: number, digits?: number) => string): string {
  if (bytes >= 1024 ** 3) return `${num(bytes / 1024 ** 3, 1)} GB`;
  return `${num(Math.max(0, bytes) / 1024 ** 2)} MB`;
}

/** Tell the "uploads left today" pill (and other screens) that something was shared / changed. */
export function shareChanged() {
  window.dispatchEvent(new CustomEvent("sc-share-changed"));
}

/** "18:00" today, "Tue 24 Nov 12:00" another day (the viewer's language). */
export function whenText(iso: string | null | undefined, lang: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  const today = new Date();
  const same = d.toDateString() === today.toDateString();
  const time = d.toLocaleTimeString(`${lang}-u-nu-latn`, { hour: "2-digit", minute: "2-digit" });
  if (same) return time;
  return `${d.toLocaleDateString(`${lang}-u-nu-latn`, { weekday: "short", day: "numeric", month: "short" })} ${time}`;
}
