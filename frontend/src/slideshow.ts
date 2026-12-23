// Photo slideshow (1.2.72, rebuilt in 1.2.117, for small businesses in 1.2.118): photos -> a video (backend/sharkyclips/slideshow.py).
import { ApiError, req, type Job } from "./api";
import type { ShareStatus } from "./share";
import type { SlideOverlay, SlideShape, SlideTimeline, SlideTransition, SlideZoom } from "./slideplay";

export interface SlidePhoto {
  id: string;
  name: string | null;
  width: number | null;
  height: number | null;
  taken_at: string | null;
  /** the user's own words on it ("" = none) */
  text: string;
  /** the whole photo stays in sight (over its blurred copy), nothing is cut */
  whole: boolean;
  /** small photo: may look soft */
  low: boolean;
}

export type SlideKind = "steps" | "beforeafter" | "progress" | "product" | "memory";
export type SlideFormat = "tall" | "wide" | "both";

export interface SlideSettings {
  /** null = the one that fits the kind */
  transition: SlideTransition | null;
  /** what is used now */
  style: SlideTransition;
  xfade: number;
  outro: boolean;
  hook: boolean;
  order_mode: "date" | "manual";
  subject: string;
  format: SlideFormat;
  step: "edit" | "share";
}

export interface SlideWords {
  titles: string[];
  title: string;
  description: string;
  hashtags: string[];
  tags: string[];
  /** place of the cover photo */
  cover: number;
  /** written from the photos by the local AI (not the plain ones) */
  ai: boolean;
  fresh: boolean;
}

export interface SlideBusiness {
  name: string;
  phone: string;
  instagram: string;
  city: string;
  logo: string | null;
  /** the logo in the corner */
  mark: boolean;
  /** the closing card */
  card: boolean;
}

export interface SlideFrames {
  w: number;
  h: number;
  overlays: SlideOverlay[];
  sprite: { w: number; h: number; cols: number };
  card: string | null;
  photos: { sig: string; zoom: SlideZoom; low: boolean }[];
}

export interface SlideExport {
  stamp: number | null;
  size_bytes: number;
  duration: number;
  fresh: boolean;
}

export interface SlideshowView {
  id: string;
  title: string;
  created_at: string | null;
  language: string;
  settings: SlideSettings;
  kind: { value: SlideKind; own: SlideKind | null; suggested: SlideKind; sure: boolean };
  before: string | null;
  after: string | null;
  hook_text: string;
  photos: SlidePhoto[];
  timeline: SlideTimeline;
  shapes: SlideShape[];
  frames: Partial<Record<SlideShape, SlideFrames>>;
  length: { total: number; auto: number; own: boolean; min: number; max: number; per_photo: number };
  limits: { min_photos: number; max_photos: number; text_max: number; hook_max: number; max_bytes: number };
  tidy: { similar: string[]; blurry: string[]; dark: string[]; ask: boolean };
  many: { ask: boolean; auto: boolean; best: number; advice: "all" | "best"; how: "all" | "best" | null };
  transitions: SlideTransition[];
  undo: number;
  redo: number;
  words: SlideWords;
  business: SlideBusiness;
  exports: Partial<Record<SlideShape, SlideExport>>;
  export: (SlideExport & { folder: string | null }) | null;
  share: Partial<Record<SlideShape, ShareStatus>> | null;
  jobs: Partial<Record<"slideshow_texts" | "slideshow_captions" | "slideshow_export", Job>>;
  /** when the finished video went to the phone */
  phone_sent: string | null;
}

export interface SlideshowRow {
  id: string;
  title: string;
  created_at: string | null;
  photos: number;
  first: string | null;
  duration: number;
  exported: boolean;
  share: { kind: string } | null;
}

export interface SlidePhone {
  open: boolean;
  what?: "photos" | "video";
  url?: string;
  qr?: { size: number; path: string };
  left?: number;
  seen?: boolean;
  received?: number;
  expected?: number;
  failed?: { name: string; code: string }[];
  finished?: boolean;
  saved?: boolean;
  copied?: boolean;
  opened?: string[];
}

export type SlideChange = Partial<Pick<SlideSettings, "transition" | "outro" | "hook" | "subject" | "format" | "step">> & {
  order?: string[];
  sort?: "date";
  kind?: SlideKind | null;
  before?: string;
  after?: string;
  length?: number | null;
  hook_text?: string | null;
  title?: string;
  texts?: Record<string, string>;
  whole?: Record<string, boolean>;
  cover?: string;
  pick?: string;
  own?: { title?: string | null; description?: string | null; hashtags?: string[] | null; tags?: string[] | null };
};

/** The clips of a slideshow: the upright video and the wide one. */
export const SLIDE_CID: Record<SlideShape, string> = { tall: "c01", wide: "c02" };
export const KINDS: SlideKind[] = ["steps", "beforeafter", "progress", "product", "memory"];

const base = (id: string) => `/api/slideshow/${encodeURIComponent(id)}`;
const BIZ = "/api/slideshow-business";

export const slideshowApi = {
  list: () => req<{ rows: SlideshowRow[]; guide: boolean }>("GET", "/api/slideshow"),
  guide: (hidden: boolean) => req<{ guide: boolean }>("POST", "/api/slideshow/guide", { hidden }),
  create: () => req<SlideshowView>("POST", "/api/slideshow", {}),
  get: (id: string) => req<SlideshowView>("GET", base(id)),
  update: (id: string, body: SlideChange) => req<SlideshowView>("PUT", base(id), body),
  remove: (id: string, photo: string) => req<SlideshowView>("POST", `${base(id)}/photos/${photo}/remove`),
  tidy: (id: string, yes: boolean) => req<SlideshowView>("POST", `${base(id)}/tidy`, { yes }),
  many: (id: string, how: "all" | "best") => req<SlideshowView>("POST", `${base(id)}/many`, { how }),
  undo: (id: string) => req<SlideshowView>("POST", `${base(id)}/undo`),
  redo: (id: string) => req<SlideshowView>("POST", `${base(id)}/redo`),
  words: (id: string, again = false) => req<{ job: Job | null; view: SlideshowView }>("POST", `${base(id)}/words`, { again }),
  captions: (id: string) => req<Job>("POST", `${base(id)}/captions`),
  export: (id: string) => req<Job>("POST", `${base(id)}/export`),
  save: (id: string) => req<{ folder: string; files: string[] }>("POST", `${base(id)}/save`),
  openFolder: (id: string) => req<{ folder: string; opened: boolean }>("POST", `${base(id)}/open-folder`),
  phone: (id: string, what: "photos" | "video") => req<SlidePhone>("POST", `${base(id)}/phone`, { what }),
  phoneState: (id: string) => req<SlidePhone>("GET", `${base(id)}/phone`),
  phoneStop: (id: string) => req<SlidePhone>("DELETE", `${base(id)}/phone`),
  business: (body: Partial<SlideBusiness>) => req<SlideBusiness>("PUT", BIZ, body),
};

export const slideUrls = {
  thumb: (id: string, photo: string) => `${base(id)}/photos/${photo}/thumb`,
  view: (id: string, photo: string, shape: SlideShape, sig: string) => `${base(id)}/photos/${photo}/view?shape=${shape}&s=${sig}`,
  text: (id: string, key: string) => `${base(id)}/text/${key}.png`,
  outro: (id: string, shape: SlideShape) => `${base(id)}/outro.jpg?shape=${shape}`,
  card: (id: string, shape: SlideShape, key: string) => `${base(id)}/card.jpg?shape=${shape}&k=${key}`,
  logo: (digest: string) => `${BIZ}/logo.png?v=${digest}`,
};

function put<R>(url: string, file: File): Promise<R> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.onload = () => {
      let data: any = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as R);
      else reject(new ApiError(data?.error || xhr.statusText, data?.hint || null, xhr.status, data?.code ?? null));
    };
    xhr.onerror = () => reject(new ApiError("Network error", null, 0, "offline"));
    xhr.send(file);
  });
}

/** One photo, raw body (the file's own date travels along: used when the photo has none). */
export const uploadPhoto = (id: string, file: File, batch: string, twice = false) =>
  put<{ photo: string }>(
    `${base(id)}/photos?${new URLSearchParams({ filename: file.name, modified: String(file.lastModified || 0), batch, ...(twice ? { twice: "true" } : {}) })}`,
    file,
  );

export const uploadLogo = (file: File) => put<SlideBusiness>(`${BIZ}/logo`, file);

// ------------------------------------------------------------------ choosing files

const PHOTO_EXT = [".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".avif"];
export const PHOTO_ACCEPT = ["image/*", ...PHOTO_EXT].join(",");
const VIDEO_EXT = /\.(mp4|mov|mkv|avi|webm|flv|ts|m4v|wmv|mpe?g)$/i;

export const isPhoto = (f: File) => /\.(jpe?g|png|webp|hei[cf]|avif)$/i.test(f.name) || /^image\/(jpeg|png|webp|hei[cf]|avif)$/.test(f.type);
export const isVideo = (f: File) => VIDEO_EXT.test(f.name) || f.type.startsWith("video/");

/** The file window of the computer, opened in the Pictures folder. null = this browser has no such window (use the <input>). */
export async function openPhotos(): Promise<File[] | null> {
  const open = (window as any).showOpenFilePicker as ((o: unknown) => Promise<{ getFile(): Promise<File> }[]>) | undefined;
  if (!open) return null;
  try {
    const picked = await open({ id: "sharkyclips-photos", startIn: "pictures", multiple: true, types: [{ accept: { "image/*": PHOTO_EXT } }] });
    return await Promise.all(picked.map((h) => h.getFile()));
  } catch (e) {
    return (e as Error)?.name === "AbortError" ? [] : null;
  }
}

async function walk(entry: any, out: File[]): Promise<void> {
  if (!entry || out.length > 500) return;
  if (entry.isFile) {
    const f = await new Promise<File | null>((ok) => entry.file(ok, () => ok(null)));
    if (f) out.push(f);
  } else if (entry.isDirectory) {
    const reader = entry.createReader();
    for (;;) {
      const some = await new Promise<any[]>((ok) => reader.readEntries(ok, () => ok([])));
      if (!some.length) break;
      for (const e of some) await walk(e, out);
    }
  }
}

export interface Dropped {
  photos: File[];
  videos: File[];
  other: File[];
}

/** What was dropped, folders opened. Call it inside the drop event (the list is gone afterwards). */
export function sortDrop(dt: DataTransfer): Promise<Dropped> {
  const entries = Array.from(dt.items || []).map((i) => (i.kind === "file" ? (i as any).webkitGetAsEntry?.() : null));
  const plain = Array.from(dt.files || []);
  const split = (files: File[]): Dropped => ({
    photos: files.filter(isPhoto),
    videos: files.filter((f) => !isPhoto(f) && isVideo(f)),
    other: files.filter((f) => !isPhoto(f) && !isVideo(f) && !/^(\.|desktop\.ini$|thumbs\.db$)/i.test(f.name)),
  });
  if (!entries.some((e) => e?.isDirectory)) return Promise.resolve(split(plain));
  return (async () => {
    const out: File[] = [];
    for (const e of entries) await walk(e, out);
    return split(out);
  })();
}

/** Is there anything for a slideshow in this drop (a photo or a folder)? Cheap and at once. */
export function mayBePhotos(dt: DataTransfer): boolean {
  return (
    Array.from(dt.files || []).some(isPhoto) ||
    Array.from(dt.items || []).some((i) => i.kind === "file" && (i as any).webkitGetAsEntry?.()?.isDirectory)
  );
}

/** Files chosen on another screen: the new slideshow's page picks them up and adds them. */
let handoff: { id: string; files: File[] } | null = null;
export async function startSlideshow(files: File[]): Promise<string> {
  const v = await slideshowApi.create();
  handoff = { id: v.id, files };
  return v.id;
}
export function takeFiles(id: string): File[] {
  if (!handoff || handoff.id !== id) return [];
  const f = handoff.files;
  handoff = null;
  return f;
}

/** A new one whose photos come from the phone: its page shows the code at once. */
let byPhone = "";
export async function startWithPhone(): Promise<string> {
  byPhone = (await slideshowApi.create()).id;
  return byPhone;
}
export function takePhone(id: string): boolean {
  const yes = byPhone === id;
  if (yes) byPhone = "";
  return yes;
}

/** Photos and a video in one drop: CoreFlowGuard asks one question. */
export const MIXED = "sc-mixed-drop";
export const askMixed = (d: Dropped) => window.dispatchEvent(new CustomEvent<Dropped>(MIXED, { detail: d }));
