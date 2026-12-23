// 1.2.42 Settings → Accounts → TikTok: automatic posts through TikTok Studio in ClipShift' own
// browser profile (you log in yourself once; only the browser profile is kept, never a password),
// plus the "Automatic / Semi-automatic" switch per platform and the publish-queue check.
// 1.2.117: the same box serves instagram.com (`kind="reels"`).
import { useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n";
import { accountsApi, isAuto, TARGET_NAME, type Account, type BrowserStatus, type PostMode } from "../multipost";
import { AssistSettings } from "./AssistBar";
import { useToast } from "../toast";
import { Icon } from "./Icons";

function BrowserPill({ b }: { b: BrowserStatus }) {
  const { t } = useI18n();
  const pill = b.pill === "not_connected" ? "signed_out" : b.pill;
  return (
    <span className={`acc-pill acc-pill-${pill}`}>
      <span className="acc-dot" aria-hidden="true" />
      {t(`tts.pill_${b.pill}`)}
    </span>
  );
}

/** The TikTok Studio / instagram.com login: "Log in" opens a visible window, the rest happens there.
 *  1.2.117: `kind` picks the platform ("tiktok" = TikTok Studio, "reels" = instagram.com). */
export function TikTokStudioBox({ a, onChange, kind = "tiktok" }: { a: Account; onChange: () => void; kind?: "tiktok" | "reels" }) {
  const { t } = useI18n();
  const toast = useToast();
  const ig = kind === "reels";
  const name = ig ? "Instagram" : "TikTok";
  const api = ig
    ? {
        status: () => accountsApi.ibStatus(),
        login: () => accountsApi.ibLogin(),
        cancel: () => accountsApi.ibCancel(),
        check: () => accountsApi.ibCheck(),
        logout: () => accountsApi.ibLogout(),
      }
    : {
        status: () => accountsApi.tbStatus(),
        login: () => accountsApi.tbLogin(),
        cancel: () => accountsApi.tbCancel(),
        check: () => accountsApi.tbCheck(),
        logout: () => accountsApi.tbLogout(),
      };
  const K = (s: string) => (ig ? `ibs.${s}` : `tts.${s}`);
  const [b, setB] = useState<BrowserStatus | null>(a.browser ?? null);
  const [busy, setBusy] = useState(false);
  const poll = useRef<number | null>(null);
  useEffect(() => setB(a.browser ?? null), [a.browser]);
  useEffect(() => () => {
    if (poll.current) window.clearInterval(poll.current);
  }, []);
  const LIVE = ["opening", "waiting", "checking"];
  const waiting = LIVE.includes(b?.login.state ?? "");
  const watch = () => {
    if (poll.current) window.clearInterval(poll.current);
    poll.current = window.setInterval(async () => {
      try {
        const s = await api.status();
        setB(s);
        if (!LIVE.includes(s.login.state)) {
          if (poll.current) window.clearInterval(poll.current);
          poll.current = null;
          if (s.login.state === "done") toast({ kind: "ok", text: t(K("login_ok"), { name: s.username ? `@${s.username}` : name }) });
          if (s.login.state === "error") toast({ kind: "err", text: s.login.error || t(K("login_failed")) });
          if (s.login.state === "not_logged_in") toast({ kind: "err", text: t(K("not_logged_in")) });
          onChange();
        }
      } catch {
        /* the server restarts: try again */
      }
    }, 2000);
  };
  useEffect(() => {
    if (waiting && !poll.current) watch(); // the page was reloaded while the login window is open
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waiting]);
  const run = async (fn: () => Promise<BrowserStatus>, ok?: string) => {
    setBusy(true);
    try {
      const s = await fn();
      setB(s);
      if (ok) toast({ kind: "ok", text: ok });
      onChange();
      return s;
    } catch (e: any) {
      toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };
  if (!b) return null;
  const logged = b.logged_in;
  return (
    <div className="tts-box" role="group" aria-labelledby={`tts-title-${kind}`}>
      <div className="tts-head">
        {/* 1.2.82: the heading says the mode you really use (it said "automatic posting" in Assisted mode) */}
        <b id={`tts-title-${kind}`}>{t(a.mode === "assist" ? K("title_assist") : a.mode === "semi" ? K("title_semi") : K("title"))}</b>
        <BrowserPill b={b} />
      </div>
      {logged && b.username && (
        <p className="tts-user" dir="auto">
          <Icon name="check" size={14} /> {t("tts.as", { name: `@${b.username}` })}
        </p>
      )}
      <p className="acc-note" role="note">
        <Icon name="lock" size={14} /> {t(K("privacy"))}
      </p>
      {!b.available && (
        <p className="acc-note acc-note-warn" role="note">
          <Icon name="alert" size={14} /> {t(K("no_playwright"))}
        </p>
      )}
      {b.blocked && (
        <p className="acc-note acc-note-warn" role="alert">
          <Icon name="alert" size={14} /> {t(K(`stop_${b.blocked.reason}`))} {t(K("stopped_hint"))}
        </p>
      )}
      {waiting && (
        <p className="acc-note" role="status">
          <Icon name="clock" size={14} /> {t(b.login.state === "checking" ? K("checking") : K("waiting"))}
        </p>
      )}
      <div className="acc-actions">
        {!waiting ? (
          <button
            className={`btn btn-sm${logged ? "" : " btn-primary"}`}
            disabled={busy || !b.available}
            onClick={async () => {
              const s = await run(() => api.login());
              if (s) watch();
            }}
          >
            <Icon name="link" /> {t(logged ? "tts.login_again" : K("login"))}
          </button>
        ) : (
          <button className="btn btn-sm btn-ghost" onClick={() => run(() => api.cancel())}>
            <Icon name="x" /> {t("tts.cancel")}
          </button>
        )}
        {(b.login_at || b.profile) && !waiting && (
          <button className="btn btn-sm btn-ghost" disabled={busy || b.busy} onClick={() => run(() => api.check(), t(K("check_ok")))}>
            <Icon name="check" /> {t("tts.check")}
          </button>
        )}
        {b.login_at && !waiting && (
          <button
            className="btn btn-sm btn-ghost btn-danger-text"
            disabled={busy}
            onClick={() => window.confirm(t(K("logout_q"))) && run(() => api.logout())}
          >
            <Icon name="power" /> {t("tts.logout")}
          </button>
        )}
      </div>
    </div>
  );
}

/** How a platform's posts go out (1.2.70): Assisted (ClipShift fills in the upload page in your
 *  browser, you click Post: TikTok's default) / By hand / Automatic (the API, or TikTok Studio /
 *  instagram.com in ClipShift' own browser: 1.2.42 / 1.2.117). */
export function AutoSwitch({ a, onChange }: { a: Account; onChange: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const p = a.platform as "tiktok" | "reels";
  // 1.2.117: reels can also go through the browser (instagram.com in ClipShift' own profile)
  const viaBrowser = p === "tiktok" ? a.via === "browser" || !a.connected : a.via === "browser";
  const igBrowser = p === "reels" && Boolean(a.browser?.logged_in); // an instagram.com login stands in for the Meta API
  const metaOff = p === "reels" && Boolean(a.meta_off) && !igBrowser; // 1.2.50: no automatic Instagram posting
  const canAuto = metaOff
    ? false
    : p === "tiktok"
      ? Boolean(a.browser?.logged_in) || (a.connected && a.via !== "browser")
      : igBrowser || a.connected;
  const mode: PostMode = a.mode ?? "semi";
  const assist = mode === "assist";
  const auto = isAuto(mode);
  const set = async (m: PostMode) => {
    try {
      await accountsApi.setMode(p, m);
    } catch (e: any) {
      toast({ kind: "err", text: e.message, hint: e.hint });
    }
    onChange();
  };
  const autoMode: PostMode =
    p === "tiktok" ? (viaBrowser || a.browser?.logged_in ? "browser" : "api") : a.via === "browser" || a.browser?.logged_in ? "browser" : "api";
  return (
    <div className="tts-switch">
      <div className="segmented block" role="radiogroup" aria-label={t("tts.mode_label", { name: TARGET_NAME[p] })}>
        <button type="button" role="radio" aria-checked={assist} onClick={() => set("assist")}>
          <Icon name="wand" size={14} /> {t("tts.assist")}
        </button>
        <button type="button" role="radio" aria-checked={!assist && !auto} onClick={() => set("semi")}>
          <Icon name="copy" size={14} /> {t("tts.semi")}
        </button>
        {!metaOff && (
          <button type="button" role="radio" aria-checked={auto} disabled={!canAuto && !auto} onClick={() => set(autoMode)}>
            <Icon name="zap" size={14} /> {t("tts.auto")}
          </button>
        )}
      </div>
      <p className="acc-note" role="note">
        {assist
          ? t("assist.mode_note", { name: TARGET_NAME[p] })
          : auto
            ? t(a.mode === "browser" ? (p === "reels" ? "ibs.auto_browser" : "tts.auto_browser") : "platform.mode_api", { name: TARGET_NAME[p] })
            : t("platform.mode_semi", { name: TARGET_NAME[p] })}
        {!assist && !auto && !metaOff && !canAuto && <> {t(p === "tiktok" ? "tts.auto_needs_login" : "ibs.auto_needs_login")}</>}
        {metaOff && !assist && <> {t("igm.auto_off")}</>}
      </p>
      {assist && <AssistSettings platform={p} />}
    </div>
  );
}
