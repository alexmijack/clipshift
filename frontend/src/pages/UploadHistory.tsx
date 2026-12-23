// 1.2.68 Upload history: every clip shared from ClipShift (and the ones you marked "I posted
// it"), newest first: date, game, clip, platform, link. Searchable. Kept after a project is
// deleted or its files are freed. 1.2.75: an "Uploads" tab with the stats (UploadStats.tsx).
import { EmptyScreen } from "../components/Welcome";
import { useCallback, useEffect, useState } from "react";
import { ApiError, api, type StuckUpload } from "../api";
import { href } from "../router";
import { useToast } from "../toast";
import { useI18n } from "../i18n";
import { TARGET_NAME, type Target } from "../multipost";
import { shareApi, type HistoryRow } from "../share";
import { Icon } from "../components/Icons";
import { PlatformIcon } from "../components/PlatformIcons";
import { UploadStats } from "../components/UploadStats";
import { LibrarySwitch } from "../components/LibrarySwitch";
import "../clipedit.css";

const ORDER: Target[] = ["youtube", "tiktok", "reels", "facebook"];

type Tab = "list" | "stats";

export default function UploadHistory() {
  const { t } = useI18n();
  const [tab, choose] = useState<Tab>("list");
  return (
    <main className="page history-page">
      <h1 className="display">{t("easy.library_title")}</h1>
      <LibrarySwitch />
      <div className="share-tabs history-tabs" role="tablist" aria-label={t("history.title")}>
        {(["list", "stats"] as Tab[]).map((x) => (
          <button
            key={x}
            type="button"
            role="tab"
            id={`history-tab-${x}`}
            aria-selected={tab === x}
            aria-controls={`history-panel-${x}`}
            tabIndex={tab === x ? 0 : -1}
            onClick={() => choose(x)}
            onKeyDown={(e) => {
              if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                const next = x === "list" ? "stats" : "list";
                choose(next);
                document.getElementById(`history-tab-${next}`)?.focus();
              }
            }}
          >
            <Icon name={x === "list" ? "list" : "chart"} size={14} /> {t(x === "list" ? "history.tab_list" : "history.tab_stats")}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`history-panel-${tab}`} aria-labelledby={`history-tab-${tab}`}>
        {tab === "list" && <StuckUploads />}
        {tab === "list" ? <HistoryList /> : <UploadStats />}
      </div>
    </main>
  );
}

/** 1.2.82: uploads that really stopped (never sent, the clip still there): the reason in plain words and
 *  ONE fix. Nothing shows when there are none (the old home badge counted clips long out on YouTube). */
function StuckUploads() {
  const { t } = useI18n();
  const toast = useToast();
  const [items, setItems] = useState<StuckUpload[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => {
    api
      .stuckUploads()
      .then((r) => setItems(r.items))
      .catch(() => setItems([]));
  }, []);
  useEffect(load, [load]);
  if (!items.length) return null;
  const fix = async (it: StuckUpload) => {
    if (it.fix === "open") {
      window.location.hash = href.projectFromLibrary(it.project_id).replace(/^#/, "");
      return;
    }
    if (it.fix === "reconnect") {
      window.location.hash = `${href.settings.replace(/^#/, "")}`;
      return;
    }
    setBusy(it.key);
    try {
      await api.retryPublish(it.project_id, it.clip_id);
      toast({ kind: "ok", text: t("stuck.retrying") });
      load();
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(null);
    }
  };
  return (
    <section className="card stuck-card" aria-labelledby="stuck-h" data-testid="stuck-uploads">
      <h2 id="stuck-h" className="stuck-title">
        <Icon name="alert" size={18} /> {t("stuck.title")}
      </h2>
      <p className="muted stuck-lede">{t("stuck.lede")}</p>
      <ul className="stuck-list">
        {items.map((it) => (
          <li key={it.key} className="stuck-row">
            <div className="stuck-text">
              <b dir="auto">{it.title}</b>
              <span className="muted" dir="auto">
                {it.project_title}
              </span>
              <span className="stuck-why" dir="auto">
                {it.reason}
                {it.hint && <span className="muted"> {it.hint}</span>}
              </span>
            </div>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => fix(it)} disabled={busy === it.key}>
              {busy === it.key ? <span className="spinner" /> : <Icon name={it.fix === "open" ? "film" : it.fix === "reconnect" ? "link" : "refresh"} />}{" "}
              {t(`stuck.fix_${it.fix}`)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function HistoryList() {
  const { t, lang, num } = useI18n();
  const [q, setQ] = useState("");
  const [platform, setPlatform] = useState<Target | "">("");
  const [rows, setRows] = useState<HistoryRow[] | null>(null);
  const [total, setTotal] = useState(0);
  const [all, setAll] = useState(0);
  useEffect(() => {
    const id = window.setTimeout(() => {
      shareApi
        .history(q, platform || undefined)
        .then((r) => {
          setRows(r.rows);
          setTotal(r.total);
          setAll(r.all);
        })
        .catch(() => setRows([]));
    }, 200);
    return () => window.clearTimeout(id);
  }, [q, platform]);
  const fmt = (iso: string) =>
    new Date(iso).toLocaleString(`${lang}-u-nu-latn`, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  return (
    <>
      <p className="muted" style={{ marginTop: 0, maxWidth: "70ch" }}>
        {t("history.lede")}
      </p>
      <div className="history-tools">
        <label className="field" style={{ flex: 1, minWidth: 200 }}>
          <span className="visually-hidden">{t("history.search")}</span>
          <input
            className="input"
            type="search"
            dir="auto"
            placeholder={t("history.search")}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <div className="share-tabs" role="group" aria-label={t("history.platform")}>
          <button type="button" aria-pressed={platform === ""} onClick={() => setPlatform("")}>
            {t("share.filter_all")}
          </button>
          {ORDER.map((p) => (
            <button key={p} type="button" aria-pressed={platform === p} onClick={() => setPlatform(p)}>
              <PlatformIcon p={p} size={14} /> {TARGET_NAME[p]}
            </button>
          ))}
        </div>
      </div>
      {rows === null ? (
        <div className="empty">
          <span className="spinner" />
        </div>
      ) : rows.length === 0 && !all ? (
        <EmptyScreen title={t("easy.lib_empty_live")} body={t("empty.live_do")} label={t("empty.go_library")} to={href.library} />
      ) : rows.length === 0 ? (
        <div className="empty">
          <Icon name="clock" size={28} />
          <p style={{ margin: 0 }}>{t("history.none_found")}</p>
        </div>
      ) : (
        <>
          <p className="muted mono" aria-live="polite">
            {t("history.count", { n: num(total) })}
          </p>
          <div className="history-table-wrap">
            <table className="history-table">
              <thead>
                <tr>
                  <th scope="col">{t("history.col_date")}</th>
                  <th scope="col">{t("history.col_game")}</th>
                  <th scope="col">{t("history.col_clip")}</th>
                  <th scope="col">{t("history.col_platform")}</th>
                  <th scope="col">{t("history.col_link")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.key}>
                    <td className="mono" data-label={t("history.col_date")}>{fmt(r.at)}</td>
                    <td dir="auto" data-label={t("history.col_game")}>{r.game ?? "–"}</td>
                    <td dir="auto" data-label={t("history.col_clip")}>
                      <div className="history-clip">{r.title}</div>
                      <div className="muted history-stream" dir="auto">
                        {r.project_title}
                      </div>
                    </td>
                    <td data-label={t("history.col_platform")}>
                      <span className="history-plat">
                        <PlatformIcon p={r.platform} size={15} /> {TARGET_NAME[r.platform]}
                        {r.manual && <span className="chip chip-outline">{t("history.by_hand")}</span>}
                        {r.private && <span className="chip chip-outline">{t("history.private")}</span>}
                        {r.yt_kind === "short" && (
                          <span className="chip chip-outline" title={t("history.short_tip")}>
                            <Icon name="check" size={12} /> Short
                          </span>
                        )}
                        {r.yt_kind === "video" && !r.wide && (
                          <span className="chip chip-outline" title={t("history.not_short_tip")}>
                            <Icon name="film" size={12} /> {t("history.not_short")}
                          </span>
                        )}
                      </span>
                    </td>
                    <td data-label={t("history.col_link")}>
                      {r.url ? (
                        <a href={r.url} target="_blank" rel="noreferrer">
                          <Icon name="link" size={12} /> {t("history.open_post")}
                        </a>
                      ) : (
                        <span className="muted">–</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
