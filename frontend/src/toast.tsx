import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { Icon } from "./components/Icons";
import { openFeedback } from "./feedback";
import { useI18n } from "./i18n";
import { isUserFix } from "./api";
import { plainError, rawError } from "./plainerror";

interface Toast {
  id: number;
  kind: "ok" | "err" | "info";
  text: string;
  hint?: string | null;
  action?: { label: string; run: () => void };
  /** how long it stays (an undo toast stays longer) */
  ms?: number;
  /** issues #24 / #28: something the user fixes themselves (not a bug): no "Report" button */
  noReport?: boolean;
}

const Ctx = createContext<(t: Omit<Toast, "id">) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const { t: tr } = useI18n();
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    const p = t.kind === "err" ? plainError(t.text, t.hint) : null;
    setToasts((ts) => [...ts.slice(-3), { ...t, ...(p && { text: p.message, hint: p.hint }), id }]);
    // 1.2.117: on the photo slideshow's screens no message goes away by itself (no time pressure)
    if (location.hash.startsWith("#/slideshow")) return;
    window.setTimeout(() => setToasts((ts) => ts.filter((x) => x.id !== id)), t.ms ?? (t.kind === "err" ? 9000 : 4500));
  }, []);
  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.kind}`}>
            <Icon name={t.kind === "err" ? "alert" : "check"} className="icon" />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div>{t.text}</div>
              {t.hint && <div className="muted" style={{ fontSize: "max(12.5px, var(--fs-min, 0px))", marginTop: 2 }}>{t.hint}</div>}
            </div>
            {!t.action && t.kind === "err" && !t.noReport && !isUserFix(t.text) && (
              // 1.2.74: every error message offers "Report" (a pre-filled GitHub form, see feedback.ts)
              <button
                className="btn btn-sm btn-ghost"
                title={tr("fb.hint")}
                onClick={() => openFeedback("bug", rawError(t.text) !== t.text ? rawError(t.text) : [t.text, t.hint].filter(Boolean).join(" - "))}
              >
                {tr("fb.report")}
              </button>
            )}
            {t.action && (
              <button
                className="btn btn-sm btn-ghost"
                onClick={() => {
                  setToasts((ts) => ts.filter((x) => x.id !== t.id));
                  t.action!.run();
                }}
              >
                {t.action.label}
              </button>
            )}
            {location.hash.startsWith("#/slideshow") && (
              <button className="btn btn-sm" onClick={() => setToasts((ts) => ts.filter((x) => x.id !== t.id))}>
                {tr("slideshow.ok")}
              </button>
            )}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export const useToast = () => useContext(Ctx);
