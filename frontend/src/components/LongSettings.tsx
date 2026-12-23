// 1.2.109 Settings > Long video: edited / raw / don't upload and the release time; the numbers of the cut (length,
// when something counts as quiet, the preview at the start) are folded away under "Fine tuning".
import { useEffect, useState } from "react";
import { easyApi } from "../api";
import { useI18n } from "../i18n";
import { longApi, type LongMode, type LongSettings as Values } from "../long";
import { useToast } from "../toast";
import { Advanced, Segmented, Toggle } from "./ui";

const FIELDS: { key: "target_min" | "target_max" | "quiet_s" | "quiet_db"; min: number; max: number; step: number }[] = [
  { key: "target_min", min: 1, max: 120, step: 1 },
  { key: "target_max", min: 2, max: 180, step: 1 },
  { key: "quiet_s", min: 1.5, max: 15, step: 0.5 },
  { key: "quiet_db", min: -60, max: -15, step: 1 },
];

export function LongSettings({ easy = false }: { easy?: boolean }) {
  const { t } = useI18n();
  const toast = useToast();
  const [s, setS] = useState<(Values & { mode: LongMode }) | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  useEffect(() => {
    longApi.settings().then(setS).catch(() => {});
  }, []);
  const save = (body: Partial<Values & { mode: LongMode }>) =>
    longApi
      .saveSettings(body)
      .then((x) => {
        setS(x);
        setDraft({});
      })
      .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
  return (
    <section className={easy ? "card ez-set-card" : "card setting"} id="full-video">
      <div>
        <h2>{t("long.title")}</h2>
        <p className="muted" style={easy ? { margin: "6px 0 0" } : undefined}>
          {t("long.set_desc")}
        </p>
      </div>
      <div style={{ display: "grid", gap: 14, alignContent: "start", minWidth: 0 }}>
        {s && (
          <div data-testid="long-mode">
            <Segmented<LongMode>
              label={t("long.title")}
              value={s.mode}
              onChange={(mode) => save({ mode })}
              options={(["edited", "raw", "off"] as LongMode[]).map((m) => ({ value: m, label: t(`long.m_${m}`) }))}
            />
            <p className="field-hint" style={{ marginBottom: 0 }}>
              {t(`long.m_${s.mode}_hint`, { min: s.target_min, max: s.target_max })}
            </p>
          </div>
        )}
        {s && s.mode !== "off" && (
          <label className="field" style={{ maxWidth: 220 }}>
            <span className="field-label">{t("full.settings_time")}</span>
            <input className="input" type="time" value={s.time} onChange={(e) => e.target.value && save({ time: e.target.value })} />
            <span className="field-hint">{t("full.settings_time_hint")}</span>
          </label>
        )}
        {s?.mode === "edited" && (
          <Advanced label={t("long.fine")}>
            <div className="brand-grid">
              {FIELDS.map((f) => (
                <label className="field" key={f.key}>
                  <span className="field-label">{t(`long.f_${f.key}`)}</span>
                  <input
                    className="input"
                    type="number"
                    min={f.min}
                    max={f.max}
                    step={f.step}
                    value={draft[f.key] ?? String(s[f.key])}
                    data-testid={`long-${f.key}`}
                    onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
                    onBlur={(e) => e.target.value !== "" && Number(e.target.value) !== s[f.key] && save({ [f.key]: Number(e.target.value) })}
                  />
                </label>
              ))}
            </div>
            <div className="toggle-line" style={{ marginTop: 12 }}>
              <span>
                <b>{t("long.cold_open")}</b>
                <span className="muted ez-hint">{t("long.cold_open_hint")}</span>
              </span>
              <Toggle checked={s.cold_open} onChange={(v) => save({ cold_open: v })} label={t("long.cold_open")} />
            </div>
          </Advanced>
        )}
      </div>
    </section>
  );
}

/** Settings > Advanced: the question at the end of every new Short (off by default; one clip: Edit). */
export function QuestionSetting() {
  const { t } = useI18n();
  const toast = useToast();
  const [on, setOn] = useState<boolean | null>(null);
  useEffect(() => {
    easyApi.settings().then((s) => setOn(!!s.comment_question)).catch(() => {});
  }, []);
  return (
    <section className="card setting" id="comment-question">
      <div>
        <h2>{t("cq.title")}</h2>
        <p>{t("cq.set_desc")}</p>
      </div>
      <div className="toggle-line" style={{ alignSelf: "start" }}>
        <Toggle
          checked={!!on}
          disabled={on === null}
          label={t("cq.set_switch")}
          onChange={(v) =>
            easyApi
              .saveSettings({ comment_question: v })
              .then((s) => setOn(!!s.comment_question))
              .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }))
          }
        />
        <span>{t("cq.set_switch")}</span>
      </div>
    </section>
  );
}
