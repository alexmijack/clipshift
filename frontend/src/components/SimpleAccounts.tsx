// 1.2.103 (phase 3) Settings > Accounts in the simple view: per platform only "Connected" /
// "Not connected" and one button. Connect once ("Connect" -> the platform's own page -> "Allow"),
// then Share posts everywhere by itself. No keys, no forms, no technical words; the full account
// tools stay in Settings > Advanced (the full-tools view).
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type YoutubeStatus } from "../api";
import { useI18n } from "../i18n";
import { useMeta } from "../meta";
import { accountsApi, TARGET_NAME, type SimpleAccount, type SimpleAccounts as Simple, type Social, type Target } from "../multipost";
import { useToast } from "../toast";
import { AccountPicture, accountsChanged } from "./Accounts";
import { OwnKeys } from "./OwnKeys";
import { PlatformIcon } from "./PlatformIcons";
import { ConnectYoutube, setTipSeen, useYoutubeConnect, WarningTip } from "./YoutubeConnect";
import { Icon } from "./Icons";

const ORDER: Target[] = ["youtube", "reels", "facebook", "tiktok"];

function Pill({ on }: { on: boolean }) {
  const { t } = useI18n();
  return (
    <span className={`acc-pill acc-pill-${on ? "ok" : "signed_out"}`}>
      <span className="acc-dot" aria-hidden="true" />
      {t(on ? "acc.pill_ok" : "acc.pill_not_connected")}
    </span>
  );
}

function YoutubeButton({ a, onDone }: { a: SimpleAccount; onDone: () => void }) {
  const { t } = useI18n();
  const meta = useMeta();
  const [yt, setYt] = useState<YoutubeStatus | null>(null);
  useEffect(() => {
    api.youtube().then(setYt).catch(() => {});
  }, [a.connected]);
  const c = useYoutubeConnect(yt, (s) => {
    setYt(s);
    accountsChanged();
    onDone();
  });
  if (a.connected || meta?.is_local === false) return null;
  // no Google sign-in in this build: the existing guided way in (rare; kept as it was)
  if (yt && !yt.ready) return <ConnectYoutube yt={yt} onStatus={(s) => (setYt(s), onDone())} />;
  return (
    <>
      {c.phase === "waiting" ? (
        <span className="sacc-wait" role="status">
          <span className="spinner" aria-hidden="true" /> {t("acc.simple_waiting")}
          <button type="button" className="link-btn" onClick={c.cancel}>
            {t("common.cancel")}
          </button>
        </span>
      ) : (
        <button type="button" className="btn btn-sm btn-primary" disabled={!yt} onClick={c.start}>
          {t(a.reconnect ? "acc.simple_reconnect" : "acc.simple_connect")}
        </button>
      )}
      {c.phase === "tip" && (
        <WarningTip
          onClose={c.closeTip}
          onGo={(remember) => {
            if (remember) setTipSeen();
            c.open();
          }}
        />
      )}
    </>
  );
}

function SocialButton({ a, onDone }: { a: SimpleAccount; onDone: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const [waiting, setWaiting] = useState(false);
  const p = a.platform as Social;
  // Meta's own "you can't use this app" page never comes back here: Cancel (or 10 minutes) ends the wait
  const giveUp = () => {
    setWaiting(false);
    accountsApi.officialGiveUp(p).catch(() => {}).finally(onDone);
  };
  useEffect(() => {
    if (!waiting) return;
    const iv = window.setInterval(async () => {
      const x = await accountsApi.simple().catch(() => null);
      if (x?.[p].connected) {
        setWaiting(false);
        toast({ kind: "ok", text: t("acc.simple_connected", { name: TARGET_NAME[p] }) });
        accountsChanged();
        onDone();
      } else if (x?.[p].note) {
        setWaiting(false); // Meta said no: the row says what happens instead
        onDone();
      }
    }, 2000);
    const stop = window.setTimeout(giveUp, 10 * 60 * 1000);
    return () => {
      window.clearInterval(iv);
      window.clearTimeout(stop);
    };
  }, [waiting]); // eslint-disable-line react-hooks/exhaustive-deps
  if (a.connected || !a.can_connect) return null;
  if (waiting)
    return (
      <span className="sacc-wait" role="status">
        <span className="spinner" aria-hidden="true" /> {t("acc.simple_waiting")}
        <button type="button" className="link-btn" onClick={giveUp}>
          {t("common.cancel")}
        </button>
      </span>
    );
  return (
    <button
      type="button"
      className="btn btn-sm btn-primary"
      onClick={async () => {
        try {
          const r = await accountsApi.officialConnect(p);
          if (!r.opened) window.open(r.url, "_blank", "noopener");
          setWaiting(true);
        } catch (e: any) {
          toast({ kind: "err", text: e.message, hint: e.hint });
        }
      }}
    >
      {t(a.reconnect ? "acc.simple_reconnect" : "acc.simple_connect")}
    </button>
  );
}

function Disconnect({ p, onDone }: { p: Target; onDone: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  return (
    <button
      type="button"
      className="btn btn-sm btn-ghost"
      onClick={async () => {
        if (!window.confirm(p === "youtube" ? t("acc.disconnect_yt_q") : t("acc.simple_disconnect_q", { name: TARGET_NAME[p] }))) return;
        try {
          if (p === "youtube") await api.youtubeDisconnect();
          else await accountsApi.disconnect(p);
          accountsChanged();
          onDone();
        } catch (e: any) {
          toast({ kind: "err", text: e.message, hint: e.hint });
        }
      }}
    >
      {t("acc.disconnect")}
    </button>
  );
}

export function SimpleAccounts() {
  const { t } = useI18n();
  const [a, setA] = useState<Simple | null>(null);
  const alive = useRef(true);
  const load = useCallback(() => {
    accountsApi
      .simple()
      .then((x) => alive.current && setA(x))
      .catch(() => {});
  }, []);
  useEffect(() => {
    alive.current = true;
    load();
    window.addEventListener("sc-accounts", load);
    return () => {
      alive.current = false;
      window.removeEventListener("sc-accounts", load);
    };
  }, [load]);
  
  const setActive = async (p: "tiktok" | "reels", conn: string) => {
    try {
      await accountsApi.setActive(p, conn);
      accountsChanged();
      load();
    } catch (e: any) {
      toast({ kind: "err", text: e.message, hint: e.hint });
    }
  };
  
  const toast = useToast();
  
  return (
    <div className="sacc">
      <p className="muted sacc-lede">{t("acc.simple_lede")}</p>
      <ul className="sacc-list">
        {ORDER.map((p) => {
          const x = a?.[p];
          const isMulti = (x?.connections?.length ?? 0) > 1;
          const activeConn = x?.connections?.find(c => c.id === x.active) || x;
          return (
            <li key={p} className="sacc-row">
              <PlatformIcon p={p} size={22} />
              <div className="sacc-text">
                <span className="sacc-name">{TARGET_NAME[p]}</span>
                {x?.connected && activeConn?.account && (
                  <span className="sacc-who" data-testid={`sacc-who-${p}`}>
                    <AccountPicture platform={p} name={activeConn.account} has={x.avatar} stamp={x.connected_at} small />
                    <bdi>{activeConn.account}</bdi>
                    {isMulti && (
                      <span className="sacc-multi-badge" title={t("acc.multiple_accounts", { n: x.connections?.length || 0 })}>
                        <Icon name="users" size={10} /> {x.connections?.length}
                      </span>
                    )}
                  </span>
                )}
                {x?.service && (
                  <span className="sacc-note" data-testid={`sacc-service-${p}`}>
                    <bdi>{x.service_account}</bdi> · {t("svc.via", { service: x.service })}
                  </span>
                )}
                {x && !x.connected && !x.service && p !== "youtube" && (
                  <span className="muted sacc-note" data-testid={`sacc-note-${p}`}>
                    {x.note?.message ? [x.note.message, x.note.hint].filter(Boolean).join(" ") : t(x.filled_page ? "acc.simple_filled" : "acc.simple_helped")}
                  </span>
                )}
              </div>
              {x ? <Pill on={x.connected || !!x.service} /> : <span className="sacc-pill-ph" aria-hidden="true" />}
              {x && (p === "youtube" ? <YoutubeButton a={x} onDone={load} /> : <SocialButton a={x} onDone={load} />)}
              {x?.connected && <Disconnect p={p} onDone={load} />}
              {isMulti && (p === "tiktok" || p === "reels") && x && (
                <div className="sacc-active-switch">
                  <select
                    value={x.active || ""}
                    onChange={(e) => setActive(p, e.target.value)}
                    className="input mono"
                    aria-label={t("acc.active_account")}
                  >
                    {x.connections?.map(conn => (
                      <option key={conn.id} value={conn.id}>
                        {conn.handle ? `@${conn.handle.replace(/^@/, "")}` : conn.label || conn.account || conn.id}
                        {conn.active && " " + t("acc.active")}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <OwnKeys />
    </div>
  );
}
