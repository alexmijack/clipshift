// 1.2.96 Disk space (backend: web/disk_api.py): what ClipShift keeps on the PC, an optional
// "use at most X GB", a calm warning, and a cleanup list that only runs what YOU tick and confirm.
// Source videos / made clips go to the trash (restorable); only "Empty the trash" deletes for good.
import "../sharesheet.css";
import { useCallback, useEffect, useId, useState } from "react";
import { ApiError, req } from "../api";
import { useI18n } from "../i18n";
import { gb } from "../share";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import { Modal, Toggle } from "./ui";

type Warn = "near_limit" | "over_limit" | "low_free";
interface Status {
  used: number;
  limit_gb: number;
  free: number | null;
  low_free_gb: number;
  warn: Warn[];
}
interface Overview extends Status {
  sizes: { projects: number; sources: number; made: number; models: number; trash: number };
}
interface Item {
  id: string;
  kind: "source" | "files" | "trash";
  title?: string;
  bytes: number;
  checked: boolean;
  clips?: number;
  shared?: number;
  unshared?: number;
  count?: number;
  keep_days?: number;
}
interface CleanResult {
  done: string[];
  failed: { id: string; error: string }[];
  trashed: number;
  freed: number;
  status: Status;
}

const PARTS = ["projects", "sources", "made", "models", "trash"] as const;

function warnText(t: ReturnType<typeof useI18n>["t"], s: Status): string {
  return s.warn.map((w) => t(`dk.warn.${w}`, { gb: String(w === "low_free" ? s.low_free_gb : s.limit_gb) })).join(" ");
}

export function DiskCleanup({ onClose, onDone }: { onClose: () => void; onDone?: () => void }) {
  const { t, num } = useI18n();
  const toast = useToast();
  const [items, setItems] = useState<Item[] | null>(null);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const load = useCallback(
    () =>
      req<{ items: Item[] }>("GET", "/api/disk/suggestions")
        .then((r) => {
          setItems(r.items);
          setTicked(new Set(r.items.filter((i) => i.checked).map((i) => i.id)));
        })
        .catch(() => setItems([])),
    [],
  );
  useEffect(() => {
    load();
  }, [load]);
  const chosen = (items ?? []).filter((i) => ticked.has(i.id));
  const total = chosen.reduce((a, i) => a + i.bytes, 0);
  const keepDays = (items ?? []).find((i) => i.kind === "trash")?.keep_days ?? 30;
  const toggle = (id: string, on: boolean) =>
    setTicked((s) => {
      const n = new Set(s);
      if (on) n.add(id);
      else n.delete(id);
      return n;
    });
  const go = async () => {
    setBusy(true);
    try {
      const r = await req<CleanResult>("POST", "/api/disk/clean", { confirm: true, ids: chosen.map((i) => i.id) });
      if (r.trashed) toast({ kind: "ok", text: t("dk.done", { size: gb(r.trashed, num) }), hint: t("dk.empty_next") });
      if (r.freed) toast({ kind: "ok", text: t("dk.done_freed", { size: gb(r.freed, num) }) });
      if (r.failed.length) toast({ kind: "err", text: r.failed.map((f) => f.error).join(" ") });
      onDone?.();
      onClose();
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
      load();
    } finally {
      setBusy(false);
    }
  };
  const label = (i: Item) =>
    i.kind === "trash" ? t("dk.step.trash", { n: num(i.count ?? 0) }) : t(`dk.step.${i.kind}`);
  return (
    <Modal
      wide
      title={t("dk.clean_title")}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button className="btn btn-primary" onClick={go} disabled={busy || chosen.length === 0}>
            {busy ? <span className="spinner" /> : null} {t("dk.go", { size: gb(total, num) })}
          </button>
        </>
      }
    >
      <p style={{ marginTop: 0 }}>{t("dk.clean_lede", { days: num(keepDays) })}</p>
      {items == null ? (
        <div className="skeleton" style={{ height: 80 }} />
      ) : items.length === 0 ? (
        <p className="muted">{t("dk.nothing")}</p>
      ) : (
        <ul className="dk-list">
          {items.map((i) => (
            <li key={i.id} className={i.unshared ? "dk-row dk-row-warn" : "dk-row"}>
              <label className="dk-check">
                <input type="checkbox" checked={ticked.has(i.id)} onChange={(e) => toggle(i.id, e.target.checked)} />
                <span className="dk-what">
                  <b>{i.kind === "trash" ? t("dk.trash") : i.title}</b>
                  <span className="muted">{label(i)}</span>
                  {!!i.unshared && (
                    <span className="dk-warn">
                      <Icon name="alert" size={13} /> {t("dk.unshared", { n: num(i.unshared) })}
                    </span>
                  )}
                  {i.kind === "trash" && ticked.has(i.id) && (
                    <span className="dk-warn">
                      <Icon name="alert" size={13} /> {t("dk.trash_warn")}
                    </span>
                  )}
                </span>
                <span className="dk-size mono">{gb(i.bytes, num)}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
      <p className="field-hint" style={{ marginBottom: 0 }}>
        {t("dk.history_kept")}
      </p>
    </Modal>
  );
}

export function DiskCard({ easy = false }: { easy?: boolean }) {
  const { t, num } = useI18n();
  const toast = useToast();
  const [v, setV] = useState<Overview | null>(null);
  const [limit, setLimit] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const lid = useId();
  const load = useCallback(() => req<Overview>("GET", "/api/disk/overview").then(setV).catch(() => {}), []);
  useEffect(() => {
    load();
  }, [load]);
  const saveLimit = async (gbv: number) => {
    try {
      setV(await req<Overview>("PUT", "/api/disk/limit", { gb: gbv }));
      setLimit(null);
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    }
  };
  const max = v ? Math.max(1, ...PARTS.map((p) => v.sizes[p])) : 1;
  return (
    <section className={easy ? "card ez-set-card dk-card" : "card setting dk-card"} id="disk-space">
      <div>
        <h2>{t("dk.title")}</h2>
        <p className={easy ? "muted" : undefined} style={easy ? { margin: 0 } : undefined}>
          {t("dk.lede")}
        </p>
      </div>
      <div className="dk-body">
        {!v ? (
          <div className="skeleton" style={{ height: 80 }} />
        ) : (
          <>
            <p style={{ margin: 0 }}>
              <b>{t("dk.used", { size: gb(v.used, num) })}</b>
              {v.free != null && <span className="muted"> · {t("dk.free", { free: gb(v.free, num) })}</span>}
            </p>
            <ul className="dk-bars">
              {PARTS.map((p) => (
                <li key={p}>
                  <span>{t(`dk.${p}`)}</span>
                  <span className="dk-bar" aria-hidden="true">
                    <span style={{ width: `${Math.max(1, (v.sizes[p] / max) * 100)}%` }} />
                  </span>
                  <span className="mono dk-size">{gb(v.sizes[p], num)}</span>
                </li>
              ))}
            </ul>
            {v.warn.length > 0 && (
              <p className="dk-notice" role="status">
                <Icon name="alert" size={15} /> <span>{warnText(t, v)}</span>
              </p>
            )}
            <div className="toggle-line">
              <span>
                <b>{t("dk.limit_on")}</b>
                <span className="muted ez-hint">{t("dk.limit_hint")}</span>
              </span>
              <Toggle checked={v.limit_gb > 0} onChange={(on) => saveLimit(on ? Math.max(10, Math.ceil(v.used / 1024 ** 3 / 10) * 10 + 20) : 0)} label={t("dk.limit_on")} />
            </div>
            {v.limit_gb > 0 && (
              <form
                className="lan-pin-row"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (limit != null) saveLimit(Number(limit.replace(",", ".")) || 0);
                }}
              >
                <label htmlFor={lid}>{t("dk.limit")}</label>
                <input id={lid} className="input mono" inputMode="decimal" style={{ maxWidth: 100 }} value={limit ?? String(v.limit_gb)} onChange={(e) => setLimit(e.target.value)} />
                <span>GB</span>
                {limit != null && limit !== String(v.limit_gb) && (
                  <button className="btn btn-sm" type="submit">
                    {t("common.save")}
                  </button>
                )}
              </form>
            )}
            <button type="button" className="btn" onClick={() => setOpen(true)}>
              <Icon name="trash" size={15} /> {t("dk.review")}
            </button>
          </>
        )}
      </div>
      {open && <DiskCleanup onClose={() => setOpen(false)} onDone={load} />}
    </section>
  );
}

const DISMISS_KEY = "sharkyclips.disk_notice";

/** The calm warning on every screen: near / over the limit, or < 10 GB free. "Not now" hides it for a day. */
export function DiskNotice() {
  const { t } = useI18n();
  const [s, setS] = useState<Status | null>(null);
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState<string | null>(() => {
    try {
      return localStorage.getItem(DISMISS_KEY);
    } catch {
      return null;
    }
  });
  const load = useCallback(() => req<Status>("GET", "/api/disk/status").then(setS).catch(() => {}), []);
  useEffect(() => {
    load();
    const iv = window.setInterval(load, 10 * 60 * 1000);
    return () => window.clearInterval(iv);
  }, [load]);
  if (!s || s.warn.length === 0) return open ? <DiskCleanup onClose={() => setOpen(false)} onDone={load} /> : null;
  const key = `${new Date().toDateString()}|${s.warn.join(",")}`;
  if (hidden === key) return null;
  const dismiss = () => {
    try {
      localStorage.setItem(DISMISS_KEY, key);
    } catch {
      /* private mode */
    }
    setHidden(key);
  };
  return (
    <>
      <div className="dev-banner dk-banner" role="status">
        <Icon name="alert" size={15} />
        <span className="dev-banner-text">{warnText(t, s)}</span>
        <button type="button" className="btn btn-sm" onClick={() => setOpen(true)}>
          {t("dk.review")}
        </button>
        <button type="button" className="btn btn-sm btn-ghost" onClick={dismiss}>
          {t("dk.later")}
        </button>
      </div>
      {open && <DiskCleanup onClose={() => setOpen(false)} onDone={load} />}
    </>
  );
}
