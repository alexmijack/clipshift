// Labels for game events (kills, multikills, ...) and why a game was detected. Moved out of the
// Game debug page, which polish-1 (1.2.81) removed from the app.

/** "Multikill ×3", "Quadra kill · Yasuo" */
export function gameReasonLabel(t: (k: string) => string, code: string, value?: string | null): string {
  const base = t(`reason.${code}`);
  if (!value) return base;
  if (code === "df_multikill") return `${base} ×${value}`;
  if (code.startsWith("lol_")) return `${base}, ${value}`;
  return base;
}

export function whyText(t: (k: string, v?: Record<string, string | number>) => string, why: string, detected: string | null) {
  const [kind, ...rest] = (why || "").split(":");
  if (!detected) return t("game.why_none");
  if (kind === "title") return t("game.why_title");
  return t("game.why_transcript", { detail: rest.join(":").trim() });
}
