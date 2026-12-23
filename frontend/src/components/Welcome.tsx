import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useAppState } from "../appstate";
import { useI18n } from "../i18n";
import { useUiMode } from "../uimode";
import { BrandLogo } from "./Brand";
import { Icon } from "./Icons";
import { LanguageSwitcher } from "./LanguageSwitcher";
import "../firststart.css";

/** 1.2.119 The very first start: one question, nothing else. Everything the old steps asked has a good default (Settings
 * changes it), and an account is only asked for when the first video is shared there. */
export function FirstStart({ onDone }: { onDone: () => void }) {
  const { t, lang } = useI18n();
  const { set } = useAppState();
  const { update } = useUiMode();
  const [saving, setSaving] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => title.current?.focus(), []);

  const finish = async (big: boolean) => {
    setSaving(true);
    try {
      await update({ big });
    } catch {
      /* the first question never blocks the app */
    }
    try {
      // 1.2.121: on its own, so a failed save of the letter size never brings the question back at every start
      set(await api.finishOnboarding({ ui_language: lang }));
    } catch {
      /* as above */
    }
    onDone();
  };
  // while the question is open the app behind it can't be reached; afterwards the page's heading has the focus
  useEffect(() => {
    const behind = [...(box.current?.parentElement?.children ?? [])].filter((e) => e !== box.current && !e.hasAttribute("inert"));
    behind.forEach((e) => e.setAttribute("inert", ""));
    return () => {
      behind.forEach((e) => e.removeAttribute("inert"));
      const h = document.querySelector<HTMLElement>("main h1");
      h?.setAttribute("tabindex", "-1");
      h?.focus();
    };
  }, []);

  return (
    <div ref={box} className="welcome fst" role="dialog" aria-modal="true" aria-labelledby="fst-title" data-testid="first-start">
      <div className="fst-card">
        <div className="fst-top">
          <BrandLogo className="welcome-logo" />
          <LanguageSwitcher big />
        </div>
        <h1 id="fst-title" tabIndex={-1} ref={title}>
          {t("big.q")}
        </h1>
        <div className="fst-two">
          {[true, false].map((big) => (
            <button key={String(big)} type="button" className="fst-pick" disabled={saving} onClick={() => finish(big)} data-testid={big ? "first-big" : "first-normal"}>
              <span className={big ? "fst-aa is-big" : "fst-aa"} aria-hidden="true">
                Aa
              </span>
              <b className={big ? "is-big" : ""}>{t(big ? "big.yes" : "big.no")}</b>
            </button>
          ))}
        </div>
        <p>{t("big.later")}</p>
      </div>
    </div>
  );
}

/** The first look at the home screen: what would you like to make? (Only until the first choice.) */
export function FirstChoice({ onClips, onPhotos }: { onClips: () => void; onPhotos: () => void }) {
  const { t } = useI18n();
  return (
    <div className="fst-home" data-testid="first-choice">
      <h1 className="display">{t("first.title")}</h1>
      <div className="fst-two">
        <button type="button" className="fst-pick" onClick={onClips} data-testid="first-clips">
          <StartArt kind="clips" />
          <b>{t("first.clips")}</b>
          <span>{t("first.clips_d")}</span>
        </button>
        <button type="button" className="fst-pick" onClick={onPhotos} data-testid="first-photos">
          <StartArt kind="photos" />
          <b>{t("first.photos")}</b>
          <span>{t("first.photos_d")}</span>
        </button>
      </div>
      <p className="fst-lang">
        <LanguageSwitcher big /> <Icon name="lock" size={18} /> {t("first.local")}
      </p>
    </div>
  );
}

/** The two little drawings: a long video that becomes a clip, photos that become a video. */
function StartArt({ kind }: { kind: "clips" | "photos" }) {
  return kind === "clips" ? (
    <svg className="fst-art" viewBox="0 0 200 110" aria-hidden="true">
        <rect className="fa-line" x="8" y="22" width="112" height="66" rx="8" />
        <path className="fa-gold" d="m54 43 22 12-22 12z" />
        <path className="fa-line" d="M128 55h14m-5-5 5 5-5 5" />
        <rect className="fa-fill" x="152" y="12" width="40" height="76" rx="8" />
        <path className="fa-gold" d="m167 42 13 8-13 8z" />
        <path className="fa-line" d="M20 98h88" />
        <path className="fa-mark" d="M38 98h14M74 98h20" />
      </svg>
  ) : (
    <svg className="fst-art" viewBox="0 0 200 110" aria-hidden="true">
        <rect className="fa-line" x="10" y="20" width="58" height="46" rx="6" />
        <rect className="fa-paper" x="32" y="34" width="58" height="46" rx="6" />
        <rect className="fa-paper" x="54" y="48" width="58" height="46" rx="6" />
        <circle className="fa-gold" cx="70" cy="62" r="5" />
        <path className="fa-line" d="m58 90 16-16 12 11 8-8 14 13" />
        <path className="fa-line" d="M122 55h16m-5-5 5 5-5 5" />
        <rect className="fa-fill" x="152" y="12" width="40" height="76" rx="8" />
        <path className="fa-gold" d="m167 42 13 8-13 8z" />
      </svg>
  );
}

/** An empty screen: a picture of what will be here, what to do, and one big button. */
export function EmptyScreen({ title, body, label, to }: { title: string; body: string; label?: string; to?: string }) {
  return (
    <div className="empty fst-empty">
      <StartArt kind="clips" />
      <h2 className="display">{title}</h2>
      <p>{body}</p>
      {label && to && (
        <a className="btn btn-primary btn-lg" href={to}>
          {label}
        </a>
      )}
    </div>
  );
}
