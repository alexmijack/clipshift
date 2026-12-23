// 1.2.122 "Bleep swears": one switch for ONE clip (the card and the Edit sheet). Off = the original voice (no bleep sound,
// no badge, no pop; the captions stay censored). The live preview changes at once, the file is made again in the
// background, and a share started meanwhile waits for the new file. On a clip that is already shared only the file on
// this computer changes: it is never posted again.
import { useEffect, useId, useState } from "react";
import { easyApi } from "../api";
import { useI18n } from "../i18n";
import { shareChanged } from "../share";
import { useToast } from "../toast";
import { Toggle } from "./ui";

export function BleepSwitch({
  pid,
  cid,
  on,
  shared,
  disabled,
  compact,
  title,
  onChanged,
}: {
  pid: string;
  cid: string;
  on: boolean;
  /** already out somewhere: only the local file changes */
  shared?: boolean;
  disabled?: boolean;
  /** the card: one line, the notes come as a short message */
  compact?: boolean;
  /** the clip's title: a screen reader hears which clip the switch belongs to (many cards, one board) */
  title?: string;
  onChanged?: (on: boolean) => void;
}) {
  const { t } = useI18n();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [mine, setMine] = useState<boolean | null>(null);
  const value = mine ?? on;
  const noteId = useId();
  useEffect(() => setMine(null), [on]); // the board's new answer replaces the quick local value

  const set = async (v: boolean) => {
    if (busy) return; // a second press while the first is on its way (the switch stays focusable)
    setBusy(true);
    setMine(v);
    try {
      await easyApi.edit(pid, cid, { bleep: v });
      if (compact && (!v || shared)) {
        toast({ kind: "info", text: shared ? t("bleep.shared_note") : t("bleep.off_note"), hint: shared && !v ? t("bleep.off_note") : undefined });
      }
      shareChanged();
      onChanged?.(v);
    } catch (e) {
      setMine(null);
      const err = e as { message?: string; hint?: string };
      toast({ kind: "err", text: err.message ?? String(e), hint: err.hint });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`toggle-line bleep-line${compact ? " is-compact" : ""}`} data-testid={compact ? "sh-bleep" : "ces-bleep"} data-on={value ? "1" : "0"}>
      <span>
        <b>{t("bleep.switch")}</b>
        {/* always there, so the note is read out when it appears (a polite live region) and with the switch */}
        {!compact && (
          <span id={noteId} aria-live="polite">
            {!value && (
              <span className="muted ez-hint" role="note" data-testid="bleep-off-note">
                {t("bleep.off_note")}
              </span>
            )}
            {shared && (
              <span className="muted ez-hint" role="note" data-testid="bleep-shared-note">
                {t("bleep.shared_note")}
              </span>
            )}
          </span>
        )}
      </span>
      <Toggle
        checked={value}
        onChange={(v) => void set(v)}
        label={title ? `${t("bleep.switch")}: ${title}` : t("bleep.switch")}
        describedBy={!compact ? noteId : undefined}
        busy={busy}
        disabled={disabled}
      />
    </div>
  );
}
