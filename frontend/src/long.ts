// 1.2.109 the long video: types, calls, and the two clocks (the recording's time <-> the finished video's time).
import { useCallback, useEffect, useState } from "react";
import { req } from "./api";
import { useJobs } from "./jobs";

export type CutKind = "quiet" | "death" | "outside" | "weak" | "yours";
export const CUT_KINDS: CutKind[] = ["quiet", "death", "outside", "weak", "yours"];

export interface LongPlan {
  duration: number;
  cuts: { a: number; b: number; kind: CutKind }[];
  /** what stays, in order: from a to b of the recording, at `out` of the finished video */
  kept: { a: number; b: number; out: number }[];
  open: [number, number] | null;
  cold_open: boolean;
  can_open: boolean;
  edits: number;
  deaths: number;
  match_data: boolean;
}
export interface LongSettings {
  target_min: number;
  target_max: number;
  quiet_db: number;
  quiet_s: number;
  cold_open: boolean;
  time: string; // HH:MM, when it goes public
}
export type LongMode = "edited" | "raw" | "off";
type Problem = { message: string; hint?: string | null };
export interface LongView {
  mode: LongMode;
  possible: boolean;
  connected: boolean;
  picked: boolean;
  status: string | null;
  error: Problem | null;
  job: { id: string; stage: string | null; status: string; progress: number | null; kind: string } | null;
  source_duration: number;
  settings: LongSettings;
  plan?: LongPlan;
  /** mine = the name you typed: writing them again leaves it alone */
  chapters?: { t: number; label: string; mine?: boolean }[];
  file?: { url: string; size: number; width: number; height: number; duration: number } | null;
  upload: {
    status: string | null;
    share: boolean;
    error: Problem | null;
    progress: number | null;
    url: string | null;
    studio_url: string | null;
    locked: boolean;
    publish_at: string | null;
    /** it waits for your clips' uploads */
    waits: boolean;
    /** the same recording already went up from another project */
    again: { title: string | null; url: string } | null;
  };
  texts?: { title: string; titles: string[]; description: string; cover: string | null; cover_text: string };
}

const L = (pid: string) => `/api/projects/${encodeURIComponent(pid)}/long`;
export const longApi = {
  view: (pid: string) => req<LongView>("GET", L(pid)),
  make: (pid: string, fresh = false) => req<LongView>("POST", `${L(pid)}/make`, { fresh }),
  edit: (pid: string, body: { do?: "restore" | "cut" | "undo" | "reset"; a?: number; b?: number; cold_open?: boolean }) =>
    req<LongView>("POST", `${L(pid)}/edit`, body),
  cover: (pid: string, body: { text?: string; t?: number }) => req<LongView>("POST", `${L(pid)}/cover`, body),
  pick: (pid: string, on: boolean) => req<LongView>("POST", `${L(pid)}/pick`, { on }),
  share: (pid: string, undo_s = 0, again = false) => req<LongView>("POST", `${L(pid)}/share`, { undo_s, again }),
  chapter: (pid: string, t: number, label: string) => req<LongView>("POST", `${L(pid)}/chapters`, { t, label }),
  rewriteChapters: (pid: string) => req<LongView>("POST", `${L(pid)}/chapters`, { rewrite: true }),
  unshare: (pid: string) => req<LongView>("POST", `${L(pid)}/unshare`),
  settings: () => req<LongSettings & { mode: LongMode }>("GET", "/api/settings/long-video"),
  saveSettings: (body: Partial<LongSettings & { mode: LongMode }>) =>
    req<LongSettings & { mode: LongMode }>("PUT", "/api/settings/long-video", body),
};

export const isOut = (v: LongView) => ["uploading", "scheduled", "published"].includes(v.upload.status ?? "");
/** the file the card plays is the one that goes up: the edited one, or with "Raw" the recording itself */
export const isMade = (v: LongView) => (v.mode === "raw" ? !!v.texts : !!v.file);

/** A moment of the finished video -> the recording's time (the preview at the start: that moment itself). */
export function toSource(p: LongPlan, out: number): number {
  const first = p.kept[0];
  if (p.open && first && out < first.out) return Math.min(p.open[1], p.open[0] + out);
  let hit = first;
  for (const k of p.kept) if (k.out <= out + 1e-6) hit = k;
  return hit ? Math.min(hit.b, hit.a + Math.max(0, out - hit.out)) : 0;
}

/** The recording's time -> the finished video (null: that part was cut). */
export function toOut(p: LongPlan, src: number): number | null {
  const k = p.kept.find((x) => src >= x.a - 1e-6 && src < x.b);
  return k ? k.out + Math.max(0, src - k.a) : null;
}

/** The long video of a project, kept fresh: every 2 s while something happens, else now and then. */
export function useLong(pid: string) {
  const { finishedTick } = useJobs();
  const [view, setView] = useState<LongView | null>(null);
  const reload = useCallback(() => {
    longApi.view(pid).then(setView).catch(() => {});
  }, [pid]);
  useEffect(reload, [reload, finishedTick]);
  const busy = !!view && (!!view.job || view.upload.status === "uploading" || view.upload.share);
  useEffect(() => {
    const iv = window.setInterval(() => document.visibilityState === "visible" && reload(), busy ? 2000 : 20000);
    window.addEventListener("sc-share-changed", reload);
    return () => {
      window.clearInterval(iv);
      window.removeEventListener("sc-share-changed", reload);
    };
  }, [busy, reload]);
  return { view, setView };
}
