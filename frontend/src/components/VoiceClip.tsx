// 1.2.96 "Say clip it": the live microphone marker (backend: voiceclip.py, /api/voiceclip in web/live.py).
// Off by default; only the picked microphone is heard; the sound is never recorded, saved or sent.
import "../sharesheet.css";
import { useCallback, useEffect, useId, useState } from "react";
import { ApiError, req } from "../api";
import { useI18n } from "../i18n";
import { useMeta } from "../meta";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import { Segmented, Toggle } from "./ui";

type Sens = "low" | "normal" | "high";
interface VoiceView {
  enabled: boolean;
  device: string;
  sensitivity: Sens;
  sound: boolean;
  phrases: string[];
  models_ready: boolean;
  download: { state: "idle" | "downloading" | "done" | "failed"; done: number; total: number; error: string | null };
  download_mb: number;
  supported: boolean;
  listener: { status: string; error: string | null; cpu_one_core_pct: number | null } | null;
  devices?: { name: string; id: string }[];
}

export function VoiceClipCard({ easy = false }: { easy?: boolean }) {
  const { t, num } = useI18n();
  const toast = useToast();
  const meta = useMeta();
  const [v, setV] = useState<VoiceView | null>(null);
  const [devices, setDevices] = useState<{ name: string; id: string }[] | null>(null);
  const [phr, setPhr] = useState<string | null>(null);
  const micId = useId();
  const phrId = useId();
  const load = useCallback(
    (withDevices = false) =>
      req<VoiceView>("GET", `/api/voiceclip${withDevices ? "?devices=true" : ""}`)
        .then((r) => {
          setV(r);
          if (r.devices) setDevices(r.devices);
        })
        .catch(() => {}),
    [],
  );
  useEffect(() => {
    load(true);
  }, [load]);
  const busy = !!v && v.enabled && (v.download.state === "downloading" || !v.listener || v.listener.status === "starting");
  useEffect(() => {
    if (!v?.enabled) return;
    const iv = window.setInterval(() => load(false), busy ? 1500 : 10000);
    return () => window.clearInterval(iv);
  }, [v?.enabled, busy, load]);

  const put = async (body: Record<string, unknown>) => {
    try {
      const r = await req<VoiceView>("PUT", "/api/voiceclip", body);
      setV(r);
      if (r.devices) setDevices(r.devices);
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    }
  };
  const savePhrases = async () => {
    if (phr == null) return;
    try {
      await req("PUT", "/api/live/markers", { phrases: phr });
      setPhr(null);
      toast({ kind: "ok", text: t("common.saved") });
      load(false);
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    }
  };

  const remote = !!meta && !meta.is_local;
  let status = "";
  if (v) {
    if (!v.enabled) status = v.models_ready ? t("vc.status.off") : t("vc.need_model", { mb: num(v.download_mb) });
    else if (v.download.state === "downloading")
      status = t("vc.status.downloading", { pct: num(v.download.total ? Math.floor((v.download.done / v.download.total) * 100) : 0) });
    else if (v.download.state === "failed" && !v.models_ready) status = v.download.error || t("vc.status.error");
    else status = t(`vc.status.${v.listener?.status ?? "starting"}`);
  }
  const cpu = v?.listener?.cpu_one_core_pct;
  return (
    <section className={easy ? "card ez-set-card vc-card" : "card setting vc-card"} id="voice-clip">
      <div>
        <h2>{t("vc.title")}</h2>
        <p className={easy ? "muted" : undefined} style={easy ? { margin: 0 } : undefined}>
          {t("vc.desc")}
        </p>
      </div>
      <div className="vc-body">
        {!v ? (
          <div className="skeleton" style={{ height: 40 }} />
        ) : (
          <>
            <div className="toggle-line">
              <span>
                <b>{t("vc.on")}</b>
                <span className={`muted ez-hint${v.listener?.status === "no_mic" || v.listener?.status === "error" ? " warn-text" : ""}`} aria-live="polite">
                  {status}
                </span>
              </span>
              <Toggle checked={v.enabled} onChange={(on) => put({ enabled: on })} label={t("vc.on")} disabled={remote || !v.supported} />
            </div>
            {remote && <p className="field-hint">{t("vc.remote")}</p>}
            <p className="vc-privacy">
              <Icon name="lock" size={15} /> <span>{t("vc.privacy")}</span>
            </p>
            <label className="field" htmlFor={micId}>
              <span className="field-label">{t("vc.mic")}</span>
              <select id={micId} className="input" value={v.device} onChange={(e) => put({ device: e.target.value })} disabled={remote}>
                <option value="">{t("vc.mic_first")}</option>
                {(devices ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
                {v.device && !(devices ?? []).some((d) => d.id === v.device) && <option value={v.device}>{v.device}</option>}
              </select>
              {devices && devices.length === 0 && <span className="field-hint warn-text">{t("vc.no_mics")}</span>}
            </label>
            <div className="field">
              <label className="field-label" htmlFor={phrId}>
                {t("vc.phrases")}
              </label>
              <form
                className="lan-pin-row"
                onSubmit={(e) => {
                  e.preventDefault();
                  savePhrases();
                }}
              >
                <input
                  id={phrId}
                  className="input"
                  dir="auto"
                  value={phr ?? v.phrases.join(", ")}
                  placeholder="clip it, klip al, zrób klipa"
                  onChange={(e) => setPhr(e.target.value)}
                />
                {phr != null && phr !== v.phrases.join(", ") && (
                  <button className="btn btn-sm" type="submit">
                    {t("common.save")}
                  </button>
                )}
              </form>
              <span className="field-hint">{t("vc.phrases_hint")}</span>
            </div>
            <div className="field">
              <span className="field-label">{t("vc.sens")}</span>
              <Segmented<Sens>
                label={t("vc.sens")}
                value={v.sensitivity}
                onChange={(s) => put({ sensitivity: s })}
                options={(["low", "normal", "high"] as Sens[]).map((s) => ({ value: s, label: t(`vc.sens.${s}`) }))}
              />
              <span className="field-hint">{t("vc.sens_hint")}</span>
            </div>
            <div className="toggle-line">
              <span>{t("vc.sound")}</span>
              <Toggle checked={v.sound} onChange={(on) => put({ sound: on })} label={t("vc.sound")} />
            </div>
            <p className="field-hint" style={{ margin: 0 }}>
              {cpu != null && v.enabled ? t("vc.cpu", { pct: num(cpu, 1) }) : t("vc.light")}
            </p>
          </>
        )}
      </div>
    </section>
  );
}
