// 1.2.78: a YouTube link that can't be downloaded never just fails: the error box offers the fix
// that matches the reason (backend/sharkyclips/ytdlp_tool.py): the bot check -> use the sign-in of
// your own browser, an outdated download tool -> update it in one click, and always "drop the file".
import { useEffect, useId, useState } from "react";
import { ApiError, importApi, type VodImport, type YoutubeImport } from "../api";
import { useI18n } from "../i18n";
import { useToast } from "../toast";
import { Icon } from "./Icons";

export const IMPORT_FIX_CODES = ["yt_bot_check", "yt_cookies_failed", "login_required", "yt_tool_outdated"];
/** 1.2.95 (#37): Kick / Twitch VODs that need a signed-in browser (subscribers only / no full copy) */
export const VOD_FIX_CODES = ["vod_subscriber_only", "vod_no_complete_copy"];

const BROWSER_NAMES: Record<string, string> = {
  firefox: "Firefox",
  chrome: "Google Chrome",
  edge: "Microsoft Edge",
  brave: "Brave",
  opera: "Opera",
  vivaldi: "Vivaldi",
  chromium: "Chromium",
};

export function browserName(b: string) {
  return BROWSER_NAMES[b] ?? b;
}

/** The browser picker (shared by the error box and Settings). */
export function BrowserSignIn({ value, onChange, id }: { value: string; onChange: (b: string) => void; id: string }) {
  const { t } = useI18n();
  return (
    <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t("ytfix.browser_off")}</option>
      {Object.keys(BROWSER_NAMES).map((b) => (
        <option key={b} value={b}>
          {browserName(b)}
          {b === "firefox" ? ` (${t("ytfix.works_best")})` : ""}
        </option>
      ))}
    </select>
  );
}

export function ImportFix({ code, onRetry, onPickFile }: { code: string | null; onRetry?: () => void; onPickFile?: () => void }) {
  if (code && VOD_FIX_CODES.includes(code)) return <VodFix code={code} onRetry={onRetry} onPickFile={onPickFile} />;
  return <YoutubeFix code={code} onRetry={onRetry} onPickFile={onPickFile} />;
}

function YoutubeFix({ code, onRetry, onPickFile }: { code: string | null; onRetry?: () => void; onPickFile?: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const sel = useId();
  const [cfg, setCfg] = useState<YoutubeImport | null>(null);
  const [browser, setBrowser] = useState("firefox");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!code || !IMPORT_FIX_CODES.includes(code)) return;
    importApi
      .youtube()
      .then((c) => {
        setCfg(c);
        if (c.browser) setBrowser(c.browser);
      })
      .catch(() => {});
  }, [code]);

  if (!code || !IMPORT_FIX_CODES.includes(code)) return null;
  const fail = (e: unknown) => toast({ kind: "err", text: e instanceof ApiError ? e.message : String(e), hint: e instanceof ApiError ? e.hint ?? undefined : undefined });

  const useBrowser = async () => {
    setBusy(true);
    try {
      setCfg(await importApi.saveYoutube({ browser }));
      toast({ kind: "ok", text: t("ytfix.browser_saved", { browser: browserName(browser) }) });
      onRetry?.();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const updateTool = async () => {
    setBusy(true);
    try {
      const r = await importApi.updateTool();
      toast({ kind: "ok", text: r.changed ? t("ytfix.tool_updated", { v: r.after ?? "" }) : t("ytfix.tool_current", { v: r.after ?? "" }) });
      onRetry?.();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const tool = code === "yt_tool_outdated";
  return (
    <div className="import-fix" data-code={code}>
      {tool ? (
        <div className="import-fix-row">
          <button type="button" className="btn btn-primary btn-sm" onClick={updateTool} disabled={busy}>
            {busy ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="refresh" size={14} />}
            {t("ytfix.update_tool")}
          </button>
          {cfg?.tool_version && <span className="muted small">{t("ytfix.tool_version", { v: cfg.tool_version })}</span>}
        </div>
      ) : (
        <div className="import-fix-row">
          <label htmlFor={sel} className="field-label">
            {t("ytfix.browser_label")}
          </label>
          <BrowserSignIn id={sel} value={browser} onChange={setBrowser} />
          <button type="button" className="btn btn-primary btn-sm" onClick={useBrowser} disabled={busy || !browser}>
            {busy ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="refresh" size={14} />}
            {t("ytfix.use_and_retry")}
          </button>
        </div>
      )}
      {!tool && <p className="muted small">{t("ytfix.browser_note")}</p>}
      {onPickFile && (
        <button type="button" className="btn btn-sm" onClick={onPickFile}>
          <Icon name="upload" size={14} />
          {t("ytfix.drop_file")}
        </button>
      )}
    </div>
  );
}

/** Settings > YouTube links: the browser sign-in, a cookies.txt, the download tool's version. */
export function YoutubeLinksCard() {
  const { t } = useI18n();
  const toast = useToast();
  const sel = useId();
  const fileId = useId();
  const [cfg, setCfg] = useState<YoutubeImport | null>(null);
  const [file, setFile] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    importApi
      .youtube()
      .then((c) => {
        setCfg(c);
        setFile(c.file);
      })
      .catch(() => {});
  }, []);
  const fail = (e: unknown) => toast({ kind: "err", text: e instanceof ApiError ? e.message : String(e), hint: e instanceof ApiError ? e.hint ?? undefined : undefined });
  const save = async (body: { browser?: string; file?: string }) => {
    try {
      const c = await importApi.saveYoutube(body);
      setCfg(c);
      setFile(c.file);
      toast({ kind: "ok", text: t("common.saved") });
    } catch (e) {
      fail(e);
    }
  };
  const updateTool = async () => {
    setBusy(true);
    try {
      const r = await importApi.updateTool();
      setCfg(r);
      toast({ kind: "ok", text: r.changed ? t("ytfix.tool_updated", { v: r.after ?? "" }) : t("ytfix.tool_current", { v: r.after ?? "" }) });
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card setting" id="youtube-links">
      <div>
        <h2>{t("ytfix.card_title")}</h2>
        <p>{t("ytfix.card_desc")}</p>
      </div>
      <div style={{ display: "grid", gap: 10, alignContent: "start" }}>
        <label htmlFor={sel} className="field-label">
          {t("ytfix.browser_label")}
        </label>
        {cfg && <BrowserSignIn id={sel} value={cfg.browser} onChange={(b) => void save({ browser: b })} />}
        <p className="muted small">{t("ytfix.browser_note")}</p>
        <label htmlFor={fileId} className="field-label">
          {t("ytfix.file_label")}
        </label>
        <div className="row" style={{ display: "flex", gap: 8 }}>
          <input
            id={fileId}
            className="input"
            dir="ltr"
            placeholder="C:\Users\...\cookies.txt"
            value={file}
            onChange={(e) => setFile(e.target.value)}
          />
          <button type="button" className="btn btn-sm" onClick={() => void save({ file })} disabled={!cfg || file === cfg.file}>
            {t("common.save")}
          </button>
        </div>
        <div className="import-fix-row">
          <button type="button" className="btn btn-sm" onClick={updateTool} disabled={busy}>
            {busy ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="refresh" size={14} />}
            {t("ytfix.update_tool")}
          </button>
          {cfg?.tool_version && <span className="muted small">{t("ytfix.tool_version", { v: cfg.tool_version })}</span>}
        </div>
      </div>
    </section>
  );
}

// ------------------------------------------------- 1.2.95 (#37, #45): Kick / Twitch browser sign-in

/** "Auto" (the default browser, then the others), "none" or one browser found on this PC. */
export function VodBrowserPick({ cfg, value, onChange, id }: { cfg: VodImport; value: string; onChange: (b: string) => void; id: string }) {
  const { t } = useI18n();
  return (
    <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="auto">{t("vodfix.auto")}</option>
      <option value="none">{t("vodfix.none")}</option>
      {cfg.browsers.map((b) => (
        <option key={b.key} value={b.key}>
          {b.name}
          {b.default ? ` (${t("vodfix.default")})` : ""}
          {b.readable === false ? ` - ${t("vodfix.unreadable")}` : ""}
        </option>
      ))}
    </select>
  );
}

function VodFix({ code, onRetry, onPickFile }: { code: string; onRetry?: () => void; onPickFile?: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const sel = useId();
  const [cfg, setCfg] = useState<VodImport | null>(null);
  const [browser, setBrowser] = useState("auto");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    importApi
      .vod(true)
      .then((c) => {
        setCfg(c);
        setBrowser(c.setting);
      })
      .catch(() => {});
  }, [code]);
  const retry = async () => {
    setBusy(true);
    try {
      setCfg(await importApi.saveVod(browser));
      onRetry?.();
    } catch (e) {
      toast({ kind: "err", text: e instanceof ApiError ? e.message : String(e), hint: e instanceof ApiError ? e.hint ?? undefined : undefined });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="import-fix" data-code={code}>
      {cfg && cfg.browsers.length > 0 && (
        <div className="import-fix-row">
          <label htmlFor={sel} className="field-label">
            {t("vodfix.browser_label")}
          </label>
          <VodBrowserPick id={sel} cfg={cfg} value={browser} onChange={setBrowser} />
          {onRetry && (
            <button type="button" className="btn btn-primary btn-sm" onClick={retry} disabled={busy}>
              {busy ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="refresh" size={14} />}
              {t("ytfix.use_and_retry")}
            </button>
          )}
        </div>
      )}
      <p className="muted small">{t("vodfix.note")}</p>
      {onPickFile && (
        <button type="button" className="btn btn-sm" onClick={onPickFile}>
          <Icon name="upload" size={14} />
          {t("ytfix.drop_file")}
        </button>
      )}
    </div>
  );
}

/** Settings > Kick and Twitch links: which browser's sign-in is used, and which ones can be read. */
export function VodLinksCard() {
  const { t } = useI18n();
  const toast = useToast();
  const sel = useId();
  const [cfg, setCfg] = useState<VodImport | null>(null);
  const [checking, setChecking] = useState(false);
  useEffect(() => {
    importApi.vod().then(setCfg).catch(() => {});
  }, []);
  const save = async (b: string) => {
    try {
      setCfg(await importApi.saveVod(b));
      toast({ kind: "ok", text: t("common.saved") });
    } catch (e) {
      toast({ kind: "err", text: e instanceof ApiError ? e.message : String(e), hint: e instanceof ApiError ? e.hint ?? undefined : undefined });
    }
  };
  const check = async () => {
    setChecking(true);
    try {
      setCfg(await importApi.vod(true));
    } catch {
      /* the list stays as it was */
    } finally {
      setChecking(false);
    }
  };
  return (
    <section className="card setting" id="vod-links">
      <div>
        <h2>{t("vodfix.card_title")}</h2>
        <p>{t("vodfix.card_desc")}</p>
      </div>
      <div style={{ display: "grid", gap: 10, alignContent: "start" }}>
        <label htmlFor={sel} className="field-label">
          {t("vodfix.browser_label")}
        </label>
        {cfg && <VodBrowserPick id={sel} cfg={cfg} value={cfg.setting} onChange={(b) => void save(b)} />}
        {cfg && cfg.browsers.length === 0 && <p className="muted small">{t("vodfix.no_browsers")}</p>}
        {cfg && cfg.browsers.some((b) => b.readable !== undefined) && (
          <ul className="vod-browsers">
            {cfg.browsers.map((b) => (
              <li key={b.key}>
                <Icon name={b.readable ? "check" : "alert"} size={14} />
                <span>
                  {b.name}: {b.readable ? t("vodfix.readable") : t("vodfix.unreadable")}
                </span>
              </li>
            ))}
          </ul>
        )}
        <div className="import-fix-row">
          <button type="button" className="btn btn-sm" onClick={check} disabled={checking || !cfg}>
            {checking ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="refresh" size={14} />}
            {t("vodfix.check")}
          </button>
        </div>
        <p className="muted small">{t("vodfix.note")}</p>
      </div>
    </section>
  );
}
