// 1.2.107: the laughter model downloads in the background (backend: highlights/signals/laughter.py).
// The analysis never waits for it; this line shows how far the download is. Nothing once it is there.
import { useEffect, useState } from "react";
import { req } from "../api";
import { fmtBytes } from "../format";
import { useI18n } from "../i18n";
import { Icon } from "./Icons";

interface LaughModel {
  state: "idle" | "downloading" | "waiting" | "failed" | "ready";
  done: number;
  total: number;
}

export function LaughModelNote() {
  const { t } = useI18n();
  const [m, setM] = useState<LaughModel | null>(null);
  const ready = m?.state === "ready";
  const active = m?.state === "downloading" || m?.state === "waiting";
  useEffect(() => {
    if (ready) return;
    let off = false;
    const load = () =>
      req<LaughModel>("GET", "/api/laugh-model")
        .then((r) => !off && setM(r))
        .catch(() => {});
    if (!m) load();
    const iv = window.setInterval(load, active ? 2000 : 8000);
    return () => {
      off = true;
      window.clearInterval(iv);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, active]);
  if (!m || (!active && m.state !== "failed")) return null;
  const pct = m.total ? Math.min(100, Math.floor((m.done / m.total) * 100)) : 0;
  return (
    <div className="laugh-model" data-state={m.state}>
      <Icon name="download" size={14} />
      <div>
        <span>{t(`laugh.${m.state}`, { done: fmtBytes(m.done), total: fmtBytes(m.total) })}</span>
        {active && (
          <span className="ez-step-bar" role="progressbar" aria-label={t("laugh.label")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
            <span style={{ inlineSize: `${pct}%` }} />
          </span>
        )}
      </div>
    </div>
  );
}
