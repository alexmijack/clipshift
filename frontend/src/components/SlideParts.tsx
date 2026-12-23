// Small parts of the photo slideshow's three screens (1.2.117): steps, "Choose photos", messages that stay, the first-time help.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useI18n } from "../i18n";
import { openPhotos, PHOTO_ACCEPT } from "../slideshow";
import { Icon } from "./Icons";
import { Toggle } from "./ui";

export function Steps({ at }: { at: 1 | 2 | 3 }) {
  const { t } = useI18n();
  return (
    <ol className="sl-steps" aria-label={t("slideshow.steps")}>
      {([1, 2, 3] as const).map((i) => (
        <li key={i} aria-current={i === at ? "step" : undefined} className={i < at ? "is-done" : ""}>
          <span className="sl-step-n" aria-hidden="true">{i < at ? <Icon name="check" size={18} /> : i}</span>
          <span className="sl-step-name">{t(`slideshow.step_${i}`)}</span>
        </li>
      ))}
    </ol>
  );
}

/** "Choose photos": the computer's own file window, opened in the Pictures folder. */
export function ChoosePhotos({ onFiles, label, primary, busy }: { onFiles: (f: File[]) => void; label: string; primary?: boolean; busy?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const click = async () => {
    const files = await openPhotos();
    if (files === null) input.current?.click();
    else if (files.length) onFiles(files);
  };
  return (
    <>
      <button type="button" className={`btn sl-btn${primary ? " btn-primary sl-main-btn" : ""}`} onClick={click} disabled={busy} data-testid="sl-choose">
        {busy ? <span className="spinner" /> : <Icon name="image" size={primary ? 28 : 22} />} {label}
      </button>
      <input
        ref={input}
        type="file"
        multiple
        accept={PHOTO_ACCEPT}
        hidden
        data-testid="sl-file"
        onChange={(e) => {
          const files = Array.from(e.target.files || []);
          e.target.value = "";
          if (files.length) onFiles(files);
        }}
      />
    </>
  );
}

/** "Photos from the phone": the other big button. */
export function FromPhone({ onClick, big }: { onClick: () => void; big?: boolean }) {
  const { t } = useI18n();
  return (
    <button type="button" className={`btn sl-btn${big ? " sl-main-btn" : ""}`} onClick={onClick} data-testid="sl-from-phone">
      <Icon name="phone" size={big ? 28 : 22} /> {t("slideshow.from_phone")}
    </button>
  );
}

export interface Note {
  id: string;
  kind: "info" | "warn";
  text: string;
  action?: { label: string; run: () => void };
}

/** Messages that stay until they are closed. */
export function Notes({ notes, close }: { notes: Note[]; close: (id: string) => void }) {
  const { t } = useI18n();
  return (
    <div className="sl-notes" role="status" aria-live="polite">
      {notes.map((n) => (
        <div key={n.id} className={`sl-note sl-note-${n.kind}`} data-testid={`sl-note-${n.id}`}>
          <Icon name={n.kind === "warn" ? "alert" : "check"} size={24} />
          <p dir="auto">{n.text}</p>
          {n.action && (
            <button
              type="button"
              className="btn sl-btn"
              onClick={() => {
                close(n.id);
                n.action!.run();
              }}
            >
              {n.action.label}
            </button>
          )}
          <button type="button" className="btn sl-btn" onClick={() => close(n.id)}>
            {t("slideshow.ok")}
          </button>
        </div>
      ))}
    </div>
  );
}

export function Guide({ onClose }: { onClose: (forever: boolean) => void }) {
  const { t } = useI18n();
  const [never, setNever] = useState(false);
  return (
    <section className="sl-guide" aria-labelledby="sl-guide-h" data-testid="sl-guide">
      <h2 id="sl-guide-h">{t("slideshow.guide_title")}</h2>
      <ol>
        {([1, 2, 3] as const).map((i) => (
          <li key={i}>
            <span className="sl-step-n" aria-hidden="true">{i}</span>
            <span>
              <b>{t(`slideshow.step_${i}`)}</b>
              <span>{t(`slideshow.guide_${i}`)}</span>
            </span>
          </li>
        ))}
      </ol>
      <div className="sl-guide-foot">
        <label className="sl-check">
          <input type="checkbox" checked={never} onChange={(e) => setNever(e.target.checked)} /> {t("slideshow.guide_never")}
        </label>
        <button type="button" className="btn sl-btn" onClick={() => onClose(never)} data-testid="sl-guide-close">
          {t("slideshow.guide_close")}
        </button>
      </div>
    </section>
  );
}

export function Switch({ on, set, name, hint, children, testId }: { on: boolean; set: (x: boolean) => void; name: string; hint: string; children?: ReactNode; testId?: string }) {
  return (
    <div className="sl-switch" data-testid={testId}>
      <div>
        <b>{name}</b>
        <p dir="auto">{hint}</p>
      </div>
      <Toggle checked={on} onChange={set} label={name} />
      {children}
    </div>
  );
}

/** A text that saves itself when you are done with it. */
export function SaveText({ value, max, label, hint, onSave, rows, testId }: { value: string; max: number; label: string; hint?: string; onSave: (x: string) => unknown; rows?: number; testId?: string }) {
  const [x, setX] = useState(value);
  useEffect(() => setX(value), [value]);
  const save = () => x.trim() !== value.trim() && onSave(x.trim());
  const same = { dir: "auto" as const, className: "input sl-input", value: x, maxLength: max, onBlur: save, "data-testid": testId };
  return (
    <label className="sl-text">
      <span>{label}</span>
      {hint && <span className="sl-text-hint">{hint}</span>}
      {rows ? (
        <textarea {...same} rows={rows} onChange={(e) => setX(e.target.value)} />
      ) : (
        <input {...same} onChange={(e) => setX(e.target.value)} onKeyDown={(e) => e.key === "Enter" && save()} />
      )}
    </label>
  );
}
