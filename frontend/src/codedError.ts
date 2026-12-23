// 1.2.95: errors with a known reason (Kick / Twitch downloads, Telegram network) are shown in the
// UI language; the server's English text stays the fallback for every other error.
import { plainError } from "./plainerror";
import type { T } from "./i18n";

export function codedError(t: T, code: string | null | undefined, message: string, hint?: string | null) {
  const k = code ? `errcode.${code}` : "";
  const m = k ? t(k) : k;
  if (!k || m === k) return plainError(message, hint);
  const h = t(`${k}_hint`);
  return { message: m, hint: h === `${k}_hint` ? plainError(message, hint).hint : h };
}
