// 1.2.79 issues #34 / #21: "Where your videos are saved" (Settings, Easy and Pro). Backend:
// web/storage_api.py moves the old folder's videos to the new one (or puts them all back on a
// failure), then ClipShift restarts on the new folder.
import "../sharesheet.css";
import { useCallback, useEffect, useState } from "react";
import { ApiError, req } from "../api";
import { useI18n } from "../i18n";
import { useMeta } from "../meta";
import { gb } from "../share";
import { useToast } from "../toast";
import { Icon } from "./Icons";

interface StorageView {
  folder: string;
  default: string;
  custom: boolean;
  free: number | null;
  projects: number;
  drives: { root: string; free: number; total: number; suggest: string }[];
  move: { state: "idle" | "moving" | "done" | "failed"; done: number; total: number; error: string | null; folder: string | null };
}
interface Check {
  path: string;
  need: number;
  free: number | null;
  projects: number;
  items: number;
  same_drive: boolean;
}

export function StorageCard({ easy = false }: { easy?: boolean }) {
  const { t, num } = useI18n();
  const toast = useToast();
  const meta = useMeta();
  const [v, setV] = useState<StorageView | null>(null);
  const [open, setOpen] = useState(false);
  const [folder, setFolder] = useState("");
  const [check, setCheck] = useState<Check | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => req<StorageView>("GET", "/api/storage").then(setV).catch(() => {}), []);
  useEffect(() => {
    load();
  }, [load]);
  const moving = v?.move.state === "moving";
  useEffect(() => {
    if (!moving) return;
    const iv = window.setInterval(load, 1000);
    return () => window.clearInterval(iv);
  }, [moving, load]);
  // done: restart on the new folder (the supervisor starts it again)
  useEffect(() => {
    if (v?.move.state !== "done") return;
    toast({ kind: "ok", text: t("st.done") });
    req<{ restarting: boolean }>("POST", "/api/update/restart")
      .then((r) => {
        if (r.restarting) window.setTimeout(() => window.location.reload(), 6000);
        else toast({ kind: "info", text: t("st.restart_yourself") });
      })
      .catch(() => {});
  }, [v?.move.state]); // eslint-disable-line react-hooks/exhaustive-deps

  const doCheck = (f: string) => {
    setFolder(f);
    setErr(null);
    setCheck(null);
    if (!f.trim()) return;
    req<Check>("POST", "/api/storage/check", { folder: f })
      .then(setCheck)
      .catch((e) => setErr(e instanceof ApiError ? [e.message, e.hint].filter(Boolean).join(" ") : String(e)));
  };
  const move = () => {
    if (!check) return;
    setBusy(true);
    req<StorageView>("POST", "/api/storage/move", { folder: check.path })
      .then((r) => {
        setV(r);
        setOpen(false);
      })
      .catch((e) => setErr(e instanceof ApiError ? [e.message, e.hint].filter(Boolean).join(" ") : String(e)))
      .finally(() => setBusy(false));
  };

  const head = (
    <div>
      <h2>{t("st.title")}</h2>
      <p className={easy ? "muted" : undefined} style={easy ? { margin: 0 } : undefined}>
        {t("st.lede")}
      </p>
    </div>
  );
  return (
    <section className={easy ? "card ez-set-card st-card" : "card setting st-card"} id="storage">
      {head}
      <div className="st-body">
        {!v ? (
          <div className="skeleton" style={{ height: 40 }} />
        ) : (
          <>
            <p className="st-folder">
              <Icon name="file" size={15} /> <span className="mono st-path" dir="ltr">{v.folder}</span>
            </p>
            {v.free != null && <p className="field-hint" style={{ margin: 0 }}>{t("st.free", { free: gb(v.free, num) })}</p>}
            {moving && (
              <p className="st-moving" aria-live="polite">
                <span className="spinner spinner-xs" /> {t("st.moving", { done: num(v.move.done), n: num(v.move.total) })}
              </p>
            )}
            {v.move.state === "failed" && v.move.error && (
              <p className="shs-warn" role="alert">
                <Icon name="alert" size={15} /> <span>{v.move.error}</span>
              </p>
            )}
            {meta && !meta.is_local ? (
              <p className="field-hint">{t("st.remote")}</p>
            ) : !open ? (
              <button type="button" className="btn" onClick={() => setOpen(true)} disabled={moving}>
                {t("st.change")}
              </button>
            ) : (
              <div className="st-change">
                {v.drives.length > 0 && (
                  <div className="st-drives" role="group" aria-label={t("st.drives")}>
                    {v.drives.map((d) => (
                      <button key={d.root} type="button" className="btn btn-sm" onClick={() => doCheck(d.suggest)}>
                        {d.root} · {t("st.free", { free: gb(d.free, num) })}
                      </button>
                    ))}
                  </div>
                )}
                <label className="field">
                  <span className="field-label">{t("st.new_folder")}</span>
                  <input
                    className="input mono"
                    dir="ltr"
                    value={folder}
                    placeholder="D:\ClipShift"
                    onChange={(e) => {
                      setFolder(e.target.value);
                      setCheck(null);
                      setErr(null);
                    }}
                    onBlur={(e) => doCheck(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && doCheck((e.target as HTMLInputElement).value)}
                  />
                </label>
                {err && (
                  <p className="shs-warn" role="alert">
                    <Icon name="alert" size={15} /> <span>{err}</span>
                  </p>
                )}
                {check && (
                  <p className="field-hint">
                    {check.items ? t("st.move_note", { n: check.projects, size: gb(check.need, num) }) : t("st.empty_note")}
                  </p>
                )}
                <p className="field-hint">{t("st.models_note")}</p>
                <div className="st-btns">
                  <button type="button" className="btn btn-ghost" onClick={() => (setOpen(false), setErr(null), setCheck(null))}>
                    {t("common.cancel")}
                  </button>
                  <button type="button" className="btn btn-primary" onClick={move} disabled={!check || busy}>
                    {busy ? <span className="spinner" /> : null} {t("st.move")}
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
