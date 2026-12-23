// 1.2.94 "Why this score?": the score badge's panel (backend/sharkyclips/scorewhy.py, web/score_api.py).
// Asked only when the panel opens: the cards carry just the number.
import { req, type NudgeAction } from "./api";

export type ScorePartKey = "moment" | "hook" | "retention" | "trend" | "length" | "quality" | "standalone";

export interface ScorePart {
  key: ScorePartKey;
  value: number; // 0..100 (standalone: 0)
  weight: number | null;
  max: number; // the most points this part can give
  points: number; // rounded so all points add up to the score
  level: "strong" | "ok" | "weak";
  kind?: "funny" | "exciting" | "useful"; // quality: the AI's highest rating
  range?: [number, number]; // length: the best length
  duration?: number;
  factor?: number; // standalone: the score x this
}

export interface ScoreSuggestion {
  action: NudgeAction;
  start: number;
  end: number;
  duration: number;
  gain: number;
  score_after: number;
}

export interface ScoreWhy {
  clip_id: string;
  manual: boolean;
  scored: boolean;
  mode: string;
  start: number;
  end: number;
  duration: number;
  available: boolean;
  reason?: "manual" | "no_ai";
  ai?: boolean;
  score?: number;
  parts?: ScorePart[];
  summary?: { strong: ScorePartKey[]; weak: ScorePartKey[] };
  sources?: { signal: string; peak: number }[];
  suggestion?: ScoreSuggestion | null;
  job?: { id: string } | null;
}

const P = (pid: string, cid: string) => `/api/projects/${encodeURIComponent(pid)}/clips/${encodeURIComponent(cid)}/score`;

export const scoreApi = {
  why: (pid: string, cid: string) => req<ScoreWhy>("GET", P(pid, cid)),
  /** a clip made by hand: the same parts (its analysis runs once when it has no AI ratings) */
  scoreIt: (pid: string, cid: string) => req<ScoreWhy>("POST", P(pid, cid)),
};

const TRIMS: NudgeAction[] = ["short", "end_sooner", "start_later"];
export const isTrim = (a: NudgeAction) => TRIMS.includes(a);

type T = (key: string, vars?: Record<string, string | number>) => string;

/** The part's name ("Hook", "Fun" / "Excitement" / "Usefulness" for the AI's highest rating). */
export function partName(t: T, p: Pick<ScorePart, "key" | "kind">): string {
  return p.key === "quality" ? t(`scw.part.quality_${p.kind ?? "exciting"}`) : t(`scw.part.${p.key}`);
}

/** The one-line summary, built only from the parts' levels (the same ones the bars show). */
export function summaryLine(t: T, why: ScoreWhy): string {
  const parts = why.parts ?? [];
  const byKey = (k: ScorePartKey) => parts.find((p) => p.key === k);
  const strong = (why.summary?.strong ?? []).map((k) => {
    const p = byKey(k);
    return k === "quality" ? t(`scw.s.quality_${p?.kind ?? "exciting"}`) : t(`scw.s.${k}`);
  });
  const weak = (why.summary?.weak ?? []).map((k) => {
    const p = byKey(k);
    if (k === "quality") return t(`scw.w.quality_${p?.kind ?? "exciting"}`);
    if (k === "length" && p?.range) return t("scw.w.length", { d: Math.round(p.duration ?? why.duration), lo: p.range[0], hi: p.range[1] });
    return t(`scw.w.${k}`);
  });
  const join = (xs: string[]) => (xs.length > 1 ? t("scw.and", { a: xs[0], b: xs[1] }) : xs[0]);
  if (strong.length && weak.length) return t("scw.sum.both", { s: join(strong), w: join(weak) });
  if (strong.length) return t("scw.sum.strong", { s: join(strong) });
  if (weak.length) return t("scw.sum.weak", { w: join(weak) });
  return t("scw.sum.even");
}
