// 1.2.36: one Publish button, three platforms (YouTube + Instagram Reels + TikTok) and the accounts.
import { req, type Job } from "./api";

export type Target = "youtube" | "tiktok" | "reels" | "facebook";
export type Social = Exclude<Target, "youtube">;
export const TARGETS: Target[] = ["youtube", "tiktok", "reels", "facebook"];
export const TARGET_NAME: Record<Target, string> = { youtube: "YouTube", tiktok: "TikTok", reels: "Instagram", facebook: "Facebook" };

export type PostStatus = "idle" | "scheduled" | "preparing" | "uploading" | "processing" | "ready" | "published" | "failed" | "cancelled" | "paused";

/** 1.2.39: semi (default for TikTok / Instagram) = ClipShift makes the file + copies the caption,
 *  you paste and share; api = posted by itself (automatic posting on + a working token). */
export type PostMode = "semi" | "api" | "browser" | "assist" | "service"; // 1.2.119 service: your own Zernio / Upload-Post key; 1.2.42 browser: TikTok Studio in ClipShift' own browser; 1.2.70 assist: filled in in your browser, you click Post

/** 1.2.42: why an automatic TikTok post stopped (it then went "by hand"). */
export interface AutoStop {
  reason: "captcha" | "verify" | "login" | "unknown" | "ui_changed" | "upload_failed" | "no_browser" | "error";
  message: string;
  hint: string | null;
  shot: string | null;
  at: number;
}

/** 1.2.42: the TikTok Studio login (ClipShift' own browser profile). 1.2.117: instagram.com
 *  returns the same shape, so both browsers share this type. */
export interface BrowserStatus {
  available: boolean;
  missing: string | null;
  logged_in: boolean;
  username: string | null;
  login_at: number | null;
  checked_at: number | null;
  pill: Pill | "not_connected";
  blocked: { reason: string; message: string; shot: string | null; at: number } | null;
  login: {
    state: "idle" | "opening" | "waiting" | "checking" | "done" | "not_logged_in" | "cancelled" | "error";
    error: string | null;
    started_at: number | null;
    reset?: string | null;
  };
  channel: string | null;
  busy: boolean;
  profile?: boolean;
}

/** @deprecated 1.2.117: use BrowserStatus (TikTok Studio + instagram.com share it). */
export type TikTokBrowser = BrowserStatus;

/** 1.2.116 (Pro): the TikTok warm-up — the Pro gate plus the running / last warm-up job. */
export interface WarmupView {
  pro: boolean;
  active: Job | null;
  last: Job | null;
}

/** 1.2.116 (Pro): the daily warm-up schedule (a separate setting): on / off, the time (a spread of
 *  up to ±15 minutes), the length, plus the Pro gate / login state and the running / last job. */
export interface WarmupSchedule {
  pro: boolean;
  logged_in: boolean;
  available: boolean;
  busy: boolean;
  schedule: { enabled: boolean; at: string; minutes: number };
  active: Job | null;
  last: Job | null;
}

export interface PostError {
  message: string;
  hint: string | null;
  code?: string | null;
  kind?: "auth" | "rate_limit" | "quota" | "transient" | "fatal" | "account";
}

export interface PostState {
  platform: Target;
  status: PostStatus;
  progress: number | null;
  url: string | null;
  privacy: string | null;
  publish_at: string | null;
  posted_at: string | null;
  late: boolean;
  error: PostError | null;
  views: number | null;
  likes: number | null;
  stats_at: number | string | null;
  next_try_at: number | string | null;
  make_public_url: string | null;
  locked?: boolean;
  job: string | null;
  mode?: PostMode | null;
  manual?: boolean;
  remind_at?: string | null;
  remote?: boolean;
  fallback?: AutoStop | null;
  shot?: string | null;
  /** 1.2.70: the assisted upload of this post */
  assist?: import("./assist").AssistSnap | null;
  /** 1.2.119: it was meant to go by itself with your own key; why it goes the helped way now */
  service_note?: { code: string; service: string } | null;
}

export type ClipPosts = Record<Target, PostState> & { total_views: number | null; everywhere: boolean };

export type Pill = "ok" | "attention" | "signed_out";

/** 1.2.112: a connected account (=connection) of TikTok / Reels */
export interface Connection {
  id: string;
  label: string;
  account: string | null;
  handle: string | null;
  added_at: number | string | null;
  active: boolean;
  connected: boolean;
}

export interface Account {
  platform: Target;
  connected: boolean;
  /** 1.2.50: Instagram automation is off (Manual mode only) */
  meta_off?: boolean;
  handle: string | null;
  name: string | null;
  avatar: boolean;
  health: { pill: Pill; reason: string | null; message: string | null };
  audited: boolean;
  has_app: boolean;
  app_id?: string | null;
  expires_at?: number | null;
  connected_at?: number | string | null;
  encrypted: boolean;
  stats?: boolean;
  via?: "browser";
  browser?: TikTokBrowser;
  scopes?: string[];
  redirect?: string | null;
  mode?: PostMode;
  upload_page?: string | null;
  /** 1.2.112: multiple accounts for TikTok / Reels */
  connections?: Connection[];
  active?: string;
  count?: number;
}

export interface Quota {
  used: number;
  total: number;
  approx?: boolean;
  auto?: boolean;
  uploads_left?: number;
  resets_at?: string;
  mode?: "own" | "shared" | null;
  exact?: boolean;
  mine_today?: number;
  exhausted?: boolean;
}

export type Accounts = Record<Target, Account> & { quota?: Record<Target, Quota | null> };

export interface Problem {
  platform: Target | "all";
  code: string;
  fix: string | null;
  params: Record<string, string | number>;
}

export interface TikTokSettings {
  privacy: string | null;
  allow_comment: boolean;
  allow_duet: boolean;
  allow_stitch: boolean;
  disclose: boolean;
  brand_organic: boolean;
  brand_content: boolean;
}

export interface TikTokView {
  ok: boolean;
  audited: boolean;
  error?: { message: string; hint: string | null; code?: string | null };
  creator?: { username: string | null; nickname: string | null };
  privacy_options?: string[];
  comment_disabled?: boolean;
  duet_disabled?: boolean;
  stitch_disabled?: boolean;
  max_seconds?: number;
  settings?: TikTokSettings;
  privacy?: string | null;
  music_url?: string;
  branded_url?: string;
}

export interface PublishView {
  project_id: string;
  clip_id: string;
  targets: Target[];
  drafts: {
    youtube: { title: string; description: string; full_description: string; hashtags: string[]; tags: string[]; edited: boolean };
    tiktok: { caption: string; edited: boolean };
    reels: { caption: string; edited: boolean };
    facebook: { caption: string; edited: boolean };
  };
  accounts: Accounts;
  states: ClipPosts;
  problems: Problem[];
  tiktok: TikTokView | null;
  quota: Record<Target, Quota | null>;
  limits: {
    youtube: { title: number; description: number; tags?: number; max_seconds: number; min_seconds: number };
    tiktok: { caption: number; max_seconds: number; min_seconds: number };
    reels: { caption: number; hashtags: number; max_seconds: number; min_seconds: number };
    facebook: { caption: number; hashtags: number; max_seconds: number; min_seconds: number };
  };
  duration: number;
  cover_ms: number;
  source: "clip" | "rendering" | "export";
  ai_voice: { dub: string; line: string | null; note: boolean; label: boolean };
  cover_kind: string;
  bleep_hold: number;
  lead_s: number;
  ready: boolean;
  modes: Record<Target, PostMode>;
  /** 1.2.89: the clip's 3 title options (one tap) and which one is its title now */
  title_choice?: TitleChoice;
}

/** 1.2.89: 3 title options; pick = the option that is the clip's title now (null = your own title) */
export interface TitleChoice {
  options: { text: string; score?: number; safe: boolean }[];
  pick: number | null;
}

export interface HandoffPlatform extends PostState {
  file: string | null;
  folder?: string | null;
  caption: string;
  upload_page: string;
  ai_label: boolean;
}

/** 1.2.50: Instagram posts waiting for you (Manual mode) and the paused automatic ones. */
export interface IgManualRow {
  project_id: string;
  clip_id: string;
  project_title: string;
  title: string;
  status: "paused" | "ready" | "preparing";
  when: string | null;
  file: string | null;
  folder: string | null;
}
export interface IgManual {
  due: IgManualRow[];
  upcoming: IgManualRow[];
  paused: IgManualRow[];
  preparing: IgManualRow[];
  meta_off: boolean;
}

const IG = (pid: string, cid: string) => `/api/instagram/manual/${encodeURIComponent(pid)}/${encodeURIComponent(cid)}`;
export const igManualApi = {
  list: () => req<IgManual>("GET", "/api/instagram/manual"),
  prepare: (pid: string, cid: string) => req<ClipPosts>("POST", `${IG(pid, cid)}/prepare`),
  prepareAll: () => req<{ prepared: number; failed: (IgManualRow & { error: string })[] }>("POST", "/api/instagram/manual/prepare-all"),
  snooze: (pid: string, cid: string, minutes = 60) => req<ClipPosts>("POST", `${IG(pid, cid)}/snooze`, { minutes }),
};

export interface Handoff {
  project_id: string;
  clip_id: string;
  platforms: Partial<Record<Social, HandoffPlatform>>;
}

export interface StartResult {
  results: Partial<Record<Target, { status: PostStatus; skipped?: boolean; publish_at?: string; moved?: boolean; paced_to?: string; pace_hours?: number; error?: PostError; mode?: PostMode; upload_page?: string; connection?: string }>>;
  view: PublishView;
}

const B = (pid: string, cid: string) => `/api/publish/${encodeURIComponent(pid)}/${encodeURIComponent(cid)}`;
const q = (targets?: Target[]) => (targets ? `?platforms=${targets.join(",")}` : "");

export const publishApi = {
  view: (pid: string, cid: string, targets?: Target[]) => req<PublishView>("GET", `${B(pid, cid)}${q(targets)}`),
  save: (pid: string, cid: string, body: { drafts?: Record<string, unknown>; tiktok?: Partial<TikTokSettings> }, targets?: Target[]) =>
    req<PublishView>("PUT", `${B(pid, cid)}${q(targets)}`, body),
  fix: (pid: string, cid: string, platform: string, code: string) => req<PublishView>("POST", `${B(pid, cid)}/fix`, { platform, code }),
  start: (
    pid: string,
    cid: string,
    body: { platforms: Target[]; when: string; consent?: boolean; drafts?: Record<string, unknown>; tiktok?: Partial<TikTokSettings>; accounts?: Partial<Record<"tiktok" | "reels", string>> },
  ) => req<StartResult>("POST", B(pid, cid), body),
  retry: (pid: string, cid: string, p: Target) => req<PublishView>("POST", `${B(pid, cid)}/retry/${p}`),
  unplan: (pid: string, cid: string, p: Target) => req<PublishView>("POST", `${B(pid, cid)}/unplan/${p}`),
  handoff: (pid: string, cid: string, targets?: Target[]) => req<Handoff>("GET", `${B(pid, cid)}/handoff${q(targets)}`),
  shared: (pid: string, cid: string, p: Target, url?: string) => req<Handoff>("POST", `${B(pid, cid)}/shared/${p}`, { url: url ?? "" }),
  /** 1.2.116 helped sharing, on this computer: text copied, upload page open, video selected in its folder */
  help: (pid: string, cid: string, p: Target) =>
    req<{ copied: boolean; opened: boolean; shown: boolean; stalls?: boolean; file: string; page: string; caption: string }>("POST", `${B(pid, cid)}/help/${p}`),
  targets: () => req<{ targets: Target[] }>("GET", "/api/publish/targets"),
  setTargets: (targets: Target[]) => req<{ targets: Target[] }>("PUT", "/api/publish/targets", { targets }),
};

/** 1.2.103 Settings: per platform only "Connected" / "Not connected". */
export type SimpleAccount = {
  platform: Target;
  connected: boolean;
  reconnect: boolean;
  can_connect: boolean;
  filled_page?: boolean;
  /** 1.2.119: shared by itself with your own key at this service */
  service?: string | null;
  service_account?: string | null;
  /** 1.2.116 Meta: the app is approved for everybody; note = how the last Connect ended */
  approved?: boolean;
  note?: { code: string; message: string | null; hint: string | null } | null;
  account?: string | null; // 1.2.105: which account is connected, with its picture
  avatar?: boolean;
  connected_at?: string | number | null;
  /** 1.2.112: multiple accounts for TikTok / Reels */
  connections?: Connection[];
  active?: string;
  count?: number;
};
export type SimpleAccounts = Record<Target, SimpleAccount>;

export const accountsApi = {
  list: () => req<Accounts>("GET", "/api/accounts"),
  simple: () => req<SimpleAccounts>("GET", "/api/accounts/simple"),
  officialConnect: (p: Social) =>
    req<{ url: string; opened: boolean }>("POST", `/api/platforms/${p}/official/connect`, { open: true }),
  officialGiveUp: (p: Social) => req<SimpleAccount>("POST", `/api/platforms/${p}/official/giveup`),
  check: (p: Target, conn?: string) => req<Accounts>("POST", `/api/accounts/${p}/check${conn ? `?conn=${encodeURIComponent(conn)}` : ""}`, {}),
  disconnect: (p: Social, conn?: string) => req<Accounts>("DELETE", `/api/accounts/${p}${conn ? `?conn=${encodeURIComponent(conn)}` : ""}`),
  avatar: (p: Target, stamp: string | number = "", conn?: string) => `/api/accounts/${p}/avatar?${conn ? `conn=${encodeURIComponent(conn)}&` : ""}v=${encodeURIComponent(String(stamp))}`,
  tiktokRedirect: () => req<{ redirect_uri: string }>("GET", "/api/platforms/tiktok/redirect"),
  tiktokConnect: (client_key: string, client_secret: string) =>
    req<{ url: string; redirect_uri: string }>("POST", "/api/platforms/tiktok/connect", { client_key, client_secret }),
  igRedirect: () => req<{ redirect_uri: string }>("GET", "/api/platforms/reels/redirect"),
  igToken: (token: string, account = "") => req<unknown>("POST", "/api/platforms/reels/connect", { token, account }),
  igOauth: (app_id: string, app_secret: string) => req<{ url: string; redirect_uri: string }>("POST", "/api/platforms/reels/oauth", { app_id, app_secret }),
  igFinish: (url: string) => req<Accounts>("POST", "/api/platforms/reels/oauth/finish", { url }),
  setAudited: (p: "tiktok" | "reels", audited: boolean) => req<unknown>("PUT", `/api/platforms/${p}/audited`, { audited }),
  tbStatus: () => req<TikTokBrowser>("GET", "/api/accounts/tiktok/browser"),
  tbLogin: () => req<TikTokBrowser>("POST", "/api/accounts/tiktok/browser/login"),
  tbCancel: () => req<TikTokBrowser>("POST", "/api/accounts/tiktok/browser/login/cancel"),
  tbCheck: () => req<TikTokBrowser>("POST", "/api/accounts/tiktok/browser/check"),
  tbLogout: () => req<TikTokBrowser>("POST", "/api/accounts/tiktok/browser/logout"),
  tbSettings: (body: { auto?: boolean }) => req<TikTokBrowser>("PUT", "/api/accounts/tiktok/browser/settings", body),
  /** 1.2.117: instagram.com in ClipShift' own browser profile (same shape as the TikTok browser). */
  ibStatus: () => req<BrowserStatus>("GET", "/api/accounts/reels/browser"),
  ibLogin: () => req<BrowserStatus>("POST", "/api/accounts/reels/browser/login"),
  ibCancel: () => req<BrowserStatus>("POST", "/api/accounts/reels/browser/login/cancel"),
  ibCheck: () => req<BrowserStatus>("POST", "/api/accounts/reels/browser/check"),
  ibLogout: () => req<BrowserStatus>("POST", "/api/accounts/reels/browser/logout"),
  ibSettings: (body: { auto?: boolean }) => req<BrowserStatus>("PUT", "/api/accounts/reels/browser/settings", body),
  /** 1.2.116 (Pro): TikTok warm-up — start one, and read the Pro gate + running / last job. */
  tbWarmup: (minutes: number) => req<Job>("POST", "/api/accounts/tiktok/browser/warmup", { minutes }),
  tbWarmupStatus: () => req<WarmupView>("GET", "/api/accounts/tiktok/browser/warmup"),
  /** 1.2.116 (Pro): the daily warm-up schedule (a separate setting): read + save on / off, time, length. */
  warmupSchedule: () => req<WarmupSchedule>("GET", "/api/tiktok/warmup-schedule"),
  setWarmupSchedule: (body: { enabled: boolean; at: string; minutes: number }) =>
    req<WarmupSchedule>("POST", "/api/tiktok/warmup-schedule", body),
  setMode: (p: "tiktok" | "reels", mode: PostMode) => req<unknown>("PUT", `/api/platforms/${p}/mode`, { mode }),
  /** 1.2.112: make another connected account the active one */
  setActive: (p: "tiktok" | "reels", conn: string) => req<Accounts>("POST", `/api/accounts/${p}/active`, { id: conn }),
};

/** Automatic = posted by ClipShift itself (the API, or TikTok Studio in its own browser). */
export const isAuto = (m: PostMode | null | undefined) => m === "api" || m === "browser";

/** Which platforms still need this post (idle / failed / cancelled). */
export function todo(posts: ClipPosts | undefined | null, targets: Target[]): Target[] {
  return targets.filter((p) => !posts || ["idle", "failed", "cancelled"].includes(posts[p]?.status ?? "idle"));
}

/** The platforms that go "by hand" after Publish: semi mode and not out yet. */
export function byHand(targets: Target[], modes: Partial<Record<Target, PostMode>> | null | undefined, posts?: ClipPosts | null): Target[] {
  return (["reels", "facebook", "tiktok"] as Target[]).filter(
    (p) => targets.includes(p) && (modes?.[p] ?? "semi") === "semi" && posts?.[p]?.status !== "published",
  );
}

export interface HandoffRequest {
  pid: string;
  cid: string;
  title?: string;
  platforms: Target[];
}

/** Opens the "post it yourself" steps (one platform after the other), wherever Publish was pressed. */
export function openHandoff(d: HandoffRequest) {
  if (d.platforms.length) window.dispatchEvent(new CustomEvent<HandoffRequest>("sc-handoff", { detail: d }));
}

export function busyState(s: PostStatus | undefined): boolean {
  return s === "preparing" || s === "uploading" || s === "processing";
}
