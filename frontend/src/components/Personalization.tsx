// 1.2.69 Settings > Personalization (Easy and Pro): mode, look (preset), accent colour, a live
// preview and reset. polish-1 (1.2.81): three looks + the accent; the own colours per mode, the
// readability list and theme files are gone (text stays readable: the automatic fix is always on).
import { useMemo } from "react";
import { useI18n } from "../i18n";
import {
  accentPalette,
  presetSwatches,
  PRESETS,
  resetPersonal,
  setPersonal,
  usePersonal,
  type ModeSetting,
  type PresetId,
} from "../personalize";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import { Segmented, Toggle } from "./ui";

export function Personalization({ easy }: { easy?: boolean }) {
  const { t } = useI18n();
  const toast = useToast();
  const { p, mode } = usePersonal();
  // swatches of the four looks in the current mode (read from themes.css)
  const swatches = useMemo(() => Object.fromEntries(PRESETS.map((id) => [id, presetSwatches(id, mode)])), [mode]);
  const palette = useMemo(() => accentPalette(), []);

  return (
    <section className={`card pz${easy ? " ez-set-card" : ""}`} id="personalization" aria-labelledby="pz-title">
      <div className="pz-head">
        <h2 id="pz-title">{t("pz.title")}</h2>
        <p className="muted">{t("pz.desc")}</p>
      </div>

      <div className="pz-body">
        <div className="pz-controls">
          {/* mode */}
          <div className="pz-block">
            <div className="field-label" id="pz-mode">{t("pz.mode")}</div>
            <Segmented<ModeSetting>
              label={t("pz.mode")}
              value={p.mode}
              options={(["light", "dark", "system"] as ModeSetting[]).map((m) => ({ value: m, label: t(`pz.mode.${m}`) }))}
              onChange={(m) => setPersonal({ mode: m })}
            />
            <div className="field-hint">{t("pz.mode_hint")}</div>
          </div>

          {/* look */}
          <fieldset className="pz-block pz-fieldset">
            <legend className="field-label">{t("pz.presets")}</legend>
            <div className="pz-presets" role="radiogroup" aria-label={t("pz.presets")}>
              {PRESETS.map((id: PresetId) => {
                const s = swatches[id];
                return (
                  <button
                    key={id}
                    type="button"
                    role="radio"
                    aria-checked={p.preset === id}
                    className={`pz-preset${p.preset === id ? " on" : ""}`}
                    onClick={() => setPersonal({ preset: id, accent: null, colors: { dark: {}, light: {} } })}
                  >
                    <span className="pz-preset-art" aria-hidden="true" style={{ background: s.bg }}>
                      <span className="pz-preset-card" style={{ background: s.surface }}>
                        <span className="pz-preset-line" style={{ background: s.text }} />
                        <span className="pz-preset-line short" style={{ background: s.muted }} />
                        <span className="pz-preset-btn" style={{ background: s.button }} />
                        <span className="pz-preset-dot" style={{ background: s.accent }} />
                      </span>
                    </span>
                    <span className="pz-preset-name">
                      {p.preset === id && <Icon name="check" size={14} />}
                      {t(`pz.preset.${id}`)}
                    </span>
                    <span className="pz-preset-desc muted">{t(`pz.preset.${id}_desc`)}</span>
                  </button>
                );
              })}
            </div>
            <div className="field-hint">{t("pz.preset_hint")}</div>
          </fieldset>

          {/* accent */}
          <fieldset className="pz-block pz-fieldset">
            <legend className="field-label">{t("pz.accent")}</legend>
            <div className="pz-accents" role="radiogroup" aria-label={t("pz.accent")}>
              <button
                type="button"
                role="radio"
                aria-checked={!p.accent}
                className={`pz-swatch pz-swatch-auto${!p.accent ? " on" : ""}`}
                title={t("pz.accent_auto")}
                aria-label={t("pz.accent_auto")}
                onClick={() => setPersonal({ accent: null })}
              >
                <span style={{ background: swatches[p.preset].accent }} />
              </button>
              {palette.map((c) => (
                <button
                  key={c}
                  type="button"
                  role="radio"
                  aria-checked={p.accent === c}
                  className={`pz-swatch${p.accent === c ? " on" : ""}`}
                  aria-label={t("pz.accent_color", { color: c })}
                  title={c}
                  onClick={() => setPersonal({ accent: c })}
                >
                  <span style={{ background: c }} />
                </button>
              ))}
              <label className={`pz-swatch pz-swatch-pick${p.accent && !palette.includes(p.accent) ? " on" : ""}`} title={t("pz.accent_custom")}>
                <span className="visually-hidden">{t("pz.accent_custom")}</span>
                <input
                  type="color"
                  value={p.accent ?? swatches[p.preset].accent.slice(0, 7)}
                  onChange={(e) => setPersonal({ accent: e.target.value })}
                />
                <Icon name="plus" size={14} />
              </label>
            </div>
            <div className="field-hint">{t("pz.accent_hint")}</div>
            <div className="toggle-line">
              <span>
                <b>{t("pz.titlebar")}</b>
                <span className="field-hint">{t("pz.titlebar_hint")}</span>
              </span>
              <Toggle checked={p.titlebar} onChange={(v) => setPersonal({ titlebar: v })} label={t("pz.titlebar")} disabled={!p.accent} />
            </div>
          </fieldset>

          {/* 1.2.112 glass */}
          <div className="pz-block">
            <div className="toggle-line" data-testid="pz-glass">
              <span>
                <b>{t("pz.glass")}</b>
                <span className="field-hint">{p.preset === "contrast" ? t("pz.glass_contrast") : t("pz.glass_hint")}</span>
              </span>
              <Toggle checked={p.glass && p.preset !== "contrast"} onChange={(v) => setPersonal({ glass: v })} label={t("pz.glass")} disabled={p.preset === "contrast"} />
            </div>
          </div>

          <div className="pz-actions">
            <button
              type="button"
              className="btn"
              onClick={() => {
                resetPersonal();
                toast({ kind: "ok", text: t("pz.reset_done") });
              }}
            >
              <Icon name="refresh" /> {t("pz.reset")}
            </button>
          </div>
        </div>

        {/* the preview: the real tokens, so it shows exactly what the app does */}
        <div className="pz-preview" aria-label={t("pz.preview")} role="group">
          <div className="pz-pv-title field-label">{t("pz.preview")}</div>
          <div className="pz-pv" aria-hidden="true">
            <div className="pz-pv-bar">
              <span className="pz-pv-mark" />
              <span className="pz-pv-tab on">{t("pz.pv.tab_a")}</span>
              <span className="pz-pv-tab">{t("pz.pv.tab_b")}</span>
            </div>
            <div className="pz-pv-card">
              <div className="pz-pv-h">{t("pz.pv.title")}</div>
              <p className="pz-pv-muted">{t("pz.pv.body")}</p>
              <p className="pz-pv-cap">
                {t("pz.pv.caption_a")} <span className="pz-pv-hl">{t("pz.pv.caption_word")}</span> <span className="pz-pv-bleep">{t("pz.pv.bleep")}</span>
              </p>
              <div className="pz-pv-progress">
                <span>{t("pz.pv.progress")}</span>
                <span className="progress"><span style={{ width: "62%" }} /></span>
              </div>
              <div className="pz-pv-chips">
                <span className="badge pz-pv-ok">{t("pz.pv.ok")}</span>
                <span className="badge pz-pv-warn">{t("pz.pv.warn")}</span>
                <span className="badge pz-pv-err">{t("pz.pv.err")}</span>
                <span className="pz-pv-link">{t("pz.pv.link")}</span>
              </div>
              <div className="pz-pv-btns">
                <span className="btn btn-primary btn-sm">{t("pz.pv.button")}</span>
                <span className="btn btn-sm">{t("pz.pv.button2")}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
