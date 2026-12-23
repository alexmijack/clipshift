import { useCallback, useEffect, useState } from "react";
import { ApiError, liveApi, phoneApi, type PhoneStatus } from "../api";
import { PhoneConnect } from "../components/Phone";
import { AboutCard } from "../components/Licenses";
import { LicenseCard } from "../components/License";
import { Icon } from "../components/Icons";
import { ChannelsCard } from "../components/Channels";
import { href } from "../router";
import { useToast } from "../toast";
import { Toggle } from "../components/ui";
import { LongSettings } from "../components/LongSettings";
import { MyGuideCard } from "../components/MyGuide";
import { AutopilotCard } from "../components/EasyAuto";
import { showTourAgain } from "../components/Easy";
import { SimpleAccounts } from "../components/SimpleAccounts";
import { UI_LANGUAGES, useI18n } from "../i18n";
import { chooseLanguage, useMeta } from "../meta";
import { StorageCard } from "../components/Storage";
import { DiskCard } from "../components/DiskSpace";
import { VoiceClipCard } from "../components/VoiceClip";
import { Personalization } from "../components/Personalization";
import { useUiMode } from "../uimode";
import { TrashCard } from "../components/Trash";
import { LanguageSpeedCard } from "../components/SpeedSettings";
import { CaptionWordsCard } from "../components/CaptionWords";

/** Settings, 1.2.102: on top only accounts, content language, app language, theme and the save folder;
 * everything else in ONE closed "Advanced" section (nothing removed; the old Pro settings and the
 * full-tools view open from there too). */
export default function EasySettings() {
  const { t, lang, setLang } = useI18n();
  const meta = useMeta();
  const { settings, update, setMode } = useUiMode();
  const [phone, setPhone] = useState<PhoneStatus | null>(null);
  // "#/settings?advanced=1" (a toast's "Open Advanced" button) opens the section
  const [adv, setAdv] = useState(() => /[?&]advanced=1/.test(window.location.hash));
  const openAdvanced = () => {
    setAdv(true);
    window.setTimeout(() => document.getElementById("ez-advanced")?.scrollIntoView({ behavior: "smooth", block: "start" }), 30);
  };
  // the link can also arrive while this page is already open (a toast elsewhere): follow the hash
  useEffect(() => {
    const onHash = () => {
      if (/[?&]advanced=1/.test(window.location.hash)) setAdv(true);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const [folder, setFolder] = useState<string | null>(null);
  const toast = useToast();
  const onPhone = useCallback((s: PhoneStatus) => setPhone(s), []);

  useEffect(() => {
    liveApi
      .get()
      .then((l) => setFolder(l.watch.folders[0] ?? ""))
      .catch(() => {});
    phoneApi.get().then(setPhone).catch(() => {});
  }, []);

  const setAuto = async (v: boolean) => {
    try {
      await update({ auto_clip: v });
      const l = await liveApi.get();
      if (l.watch.enabled !== v) {
        await update({ auto_clip: l.watch.enabled }); // the switch shows what really happened
        throw new ApiError(t("auto.no_folder"), null, 400);
      }
      if (v) toast({ kind: "ok", text: t("auto.on_toast") });
    } catch (e) {
      if (e instanceof ApiError)
        toast({ kind: "err", text: e.message, hint: e.hint, action: { label: t("pick.open_advanced"), run: openAdvanced } });
    }
  };

  return (
    <main className="page ez-page ez-settings">
      <div className="ez-hero">
        <h1 className="display">{t("nav.settings")}</h1>
        <a className="btn btn-ghost" href={href.trash}>
          <Icon name="trash" size={15} /> {t("trash.disk_link")}
        </a>
      </div>

      {/* 1.2.119: one switch for the whole app */}
      <section className="card ez-set-card ez-set-big" aria-labelledby="ez-set-big">
        <div className="toggle-line">
          <div>
            <h2 id="ez-set-big">{t("big.title")}</h2>
            <span className="muted ez-hint">{t("big.hint")}</span>
          </div>
          <Toggle checked={!!settings?.big} onChange={(v) => update({ big: v })} label={t("big.title")} />
        </div>
      </section>

      <section className="card ez-set-card ez-set-accounts" id="accounts" aria-labelledby="ez-set-acc">
        <h2 id="ez-set-acc">{t("acc.title")}</h2>
        <SimpleAccounts />
      </section>

      <LanguageSpeedCard part="language" />

      <LicenseCard easy />

      <section className="card ez-set-card" aria-labelledby="ez-set-look">
        <h2 id="ez-set-look">{t("lang.label")}</h2>
        <select className="select" aria-label={t("lang.label")} value={lang} onChange={(e) => chooseLanguage(e.target.value, setLang)}>
          {UI_LANGUAGES.map((l) => (
            <option key={l.code} value={l.code}>
              {l.name}
            </option>
          ))}
        </select>
      </section>

      {/* 1.2.122 "Bleep swears": what a NEW video starts with; an existing clip changes on the clip itself */}
      <section className="card ez-set-card" aria-labelledby="ez-set-bleep" data-testid="set-bleep">
        <div className="toggle-line">
          <div>
            <h2 id="ez-set-bleep">{t("bleep.switch")}</h2>
            <span className="muted ez-hint" id="ez-set-bleep-hint">{t("bleep.settings_hint")}</span>
            <span id="ez-set-bleep-note" aria-live="polite">
              {settings?.bleep === false && (
                <span className="muted ez-hint" role="note">
                  {t("bleep.off_note")}
                </span>
              )}
            </span>
          </div>
          <Toggle checked={settings?.bleep !== false} onChange={(v) => update({ bleep: v })} label={t("bleep.switch")} describedBy="ez-set-bleep-hint ez-set-bleep-note" />
        </div>
      </section>

      <Personalization easy />

      <StorageCard easy />

      <details
        className="ez-advanced"
        id="ez-advanced"
        open={adv}
        onToggle={(e) => setAdv((e.currentTarget as HTMLDetailsElement).open)}
        data-testid="ez-advanced"
      >
        <summary>
          <span className="ez-advanced-title">{t("pick.advanced")}</span>
          <span className="muted ez-hint">{t("pick.advanced_hint")}</span>
        </summary>
        {adv && (
          <div className="ez-advanced-body">
            <LanguageSpeedCard part="speed" />
            {meta?.is_local && (
            <section className="card ez-set-card" aria-labelledby="ez-set-pub">
              <h2 id="ez-set-pub">{t("easy.set_publishing")}</h2>
                <div className="toggle-line">
                  <span>
                    <b>{t("easy.set_open_folder")}</b>
                    <span className="muted ez-hint" dir="ltr">
                      {settings?.downloads}
                    </span>
                  </span>
                  <Toggle checked={settings?.open_folder !== false} onChange={(v) => update({ open_folder: v })} label={t("easy.set_open_folder")} />
                </div>
            </section>
            )}

            <AutopilotCard />

            <LongSettings easy />

            <MyGuideCard easy />

            <ChannelsCard easy />

            <section className="card ez-set-card" aria-labelledby="ez-set-auto">
              <h2 id="ez-set-auto">{t("easy.set_auto")}</h2>
              <div className="toggle-line">
                <span>
                  <b>{t("auto.switch")}</b>
                  <span className="muted ez-hint">
                    {folder === "" ? t("auto.no_folder") : folder ? t("easy.auto_hint", { dir: folder }) : t("auto.switch_hint")}
                  </span>
                </span>
                <Toggle checked={!!settings?.auto_clip} onChange={setAuto} label={t("auto.switch")} />
              </div>
              <span className="muted ez-hint">{t("easy.auto_marker_hint")}</span>
            </section>

            <section className="card ez-set-card" aria-labelledby="ez-set-fx">
              <h2 id="ez-set-fx">{t("easy.set_fx")}</h2>
              <div className="toggle-line">
                <span>
                  <b>{t("easy.swear_strict")}</b>
                  <span className="muted ez-hint">{t("easy.swear_strict_hint")}</span>
                </span>
                <Toggle
                  checked={(settings?.swear_strict ?? "auto") === "auto"}
                  onChange={(v) => update({ swear_strict: v ? "auto" : "normal" })}
                  label={t("easy.swear_strict")}
                />
              </div>
              <div className="toggle-line">
                <span>
                  <b>{t("easy2.set_banner")}</b>
                  <span className="muted ez-hint">{t("easy2.set_banner_hint")}</span>
                </span>
                <Toggle checked={settings?.banner !== false} onChange={(v) => update({ banner: v })} label={t("easy2.set_banner")} />
              </div>
              <div className="toggle-line">
                <span>
                  <b>{t("easy2.set_speedup")}</b>
                  <span className="muted ez-hint">{t("easy2.set_speedup_hint")}</span>
                </span>
                <Toggle checked={!!settings?.speedup} onChange={(v) => update({ speedup: v })} label={t("easy2.set_speedup")} />
              </div>
              <div className="toggle-line">
                <span>
                  <b>{t("fx.replay")}</b>
                  <span className="muted ez-hint">{t("fx.replay_hint")}</span>
                </span>
                <Toggle checked={!!settings?.replay} onChange={(v) => update({ replay: v })} label={t("fx.replay")} />
              </div>
              <div className="toggle-line" id="comment-question">
                <span>
                  <b>{t("cq.title")}</b>
                  <span className="muted ez-hint">{t("cq.set_desc")}</span>
                </span>
                <Toggle checked={!!settings?.comment_question} onChange={(v) => update({ comment_question: v })} label={t("cq.set_switch")} />
              </div>
              <div className="toggle-line">
                <span>
                  <b>{t("fx.bubbles")}</b>
                  <span className="muted ez-hint">{t("fx.bubbles_hint")}</span>
                </span>
                <Toggle checked={!!settings?.bubbles} onChange={(v) => update({ bubbles: v })} label={t("fx.bubbles")} />
              </div>
              <div className="toggle-line">
                <span>
                  <b>{t("fx.memes")}</b>
                  <span className="muted ez-hint">{t("fx.memes_hint")}</span>
                </span>
                <Toggle checked={(settings?.memes ?? "off") !== "off"} onChange={(v) => update({ memes: v ? "light" : "off" })} label={t("fx.memes")} />
              </div>
              <div className="toggle-line">
                <span>
                  <b>{t("gfx.label")}</b>
                  <span className="muted ez-hint">{t("gfx.hint")}</span>
                </span>
                <Toggle checked={settings?.graphics !== false} onChange={(v) => update({ graphics: v })} label={t("gfx.label")} />
              </div>
              <div className="toggle-line">
                <span>
                  <b>{t("extras.cards")}</b>
                  <span className="muted ez-hint">{t("extras.cards_hint")}</span>
                </span>
                <Toggle
                  checked={(settings?.study_cards ?? "auto") === "auto"}
                  onChange={(v) => update({ study_cards: v ? "auto" : "off" })}
                  label={t("extras.cards")}
                />
              </div>
              <div className="toggle-line">
                <span>
                  <b>{t("extras.viz")}</b>
                  <span className="muted ez-hint">{t("extras.viz_hint")}</span>
                </span>
                <Toggle
                  checked={(settings?.visualizer ?? "auto") === "auto"}
                  onChange={(v) => update({ visualizer: v ? "auto" : "off" })}
                  label={t("extras.viz")}
                />
              </div>
            </section>

            <section className="card ez-set-card" aria-labelledby="ez-set-caps">
              <h2 id="ez-set-caps">{t("caps.title")}</h2>
              <label className="field">
                <span className="field-label">{t("caps.lang")}</span>
                <select
                  className="select"
                  value={settings?.caption_lang ?? ""}
                  onChange={(e) => update({ caption_lang: e.target.value })}
                >
                  <option value="">{t("caps.lang_original")}</option>
                  {UI_LANGUAGES.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.name}
                    </option>
                  ))}
                </select>
                <span className="muted ez-hint">{t("caps.lang_hint")}</span>
              </label>
              <div className="toggle-line">
                <span>
                  <b>{t("caps.vary")}</b>
                  <span className="muted ez-hint">{t("caps.vary_hint")}</span>
                </span>
                <Toggle checked={!!settings?.vary_style} onChange={(v) => update({ vary_style: v })} label={t("caps.vary")} />
              </div>
            </section>

            <CaptionWordsCard easy />

            <VoiceClipCard easy />

            <TrashCard easy />

            <section className="card ez-set-card" aria-labelledby="ez-set-phone">
              <h2 id="ez-set-phone">{t("easy.set_phone")}</h2>
              <p className="muted" style={{ marginTop: 0 }}>{t("easy.phone_body")}</p>
              <PhoneConnect status={phone} onStatus={onPhone} compact />
            </section>

            <DiskCard easy />

            <AboutCard easy />

            <section className="card ez-set-card" aria-labelledby="ez-set-tour">
              <h2 id="ez-set-tour">{t("easy.set_look")}</h2>
              <button className="link-btn" onClick={() => (showTourAgain(), (window.location.hash = "#/"))}>
                <Icon name="sparkles" size={14} /> {t("easy.set_tour_again")}
              </button>
            </section>

            <section className="card ez-set-card ez-set-pro">
              <div>
                <h2>{t("pick.all_tools")}</h2>
                <p className="muted" style={{ margin: 0 }}>{t("pick.all_tools_body")}</p>
              </div>
              <button className="btn btn-lg" data-testid="open-all-tools" onClick={() => setMode("pro")}>
                {t("pick.all_tools_open")}
              </button>
            </section>
          </div>
        )}
      </details>
    </main>
  );
}
