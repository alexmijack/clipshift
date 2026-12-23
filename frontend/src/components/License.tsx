// Pro license: what this PC runs on (Free / Pro) and the key activation form.
// Settings -> License, and Easy Settings -> License. The key itself is signed: the backend
// only accepts a valid key for the email entered below (POST /api/license/activate).
import { useEffect, useState } from "react";
import { req } from "../api";
import { useI18n } from "../i18n";
import { useToast } from "../toast";
import { Icon } from "./Icons";

export interface LicenseView {
  tier: "free" | "pro";
  features: Record<string, unknown>;
  owner: boolean;
  email: string | null;
  expires_at: number | null;
  source: string;
  license_id: string | null;
  plan: string | null;
}

/** Where the buyer pays for Pro (site checkout: Robokassa in Russia, Paddle worldwide). */
const BUY_URL = "https://138.249.18.83.sslip.io/checkout/";

function fmtDate(sec: number, lang: string): string {
  const d = new Date(sec * 1000);
  try {
    return d.toLocaleDateString(lang, { day: "numeric", month: "long", year: "numeric" });
  } catch {
    return d.toLocaleDateString();
  }
}

export function LicenseCard({ easy }: { easy?: boolean }) {
  const { t, lang } = useI18n();
  const toast = useToast();
  const [lic, setLic] = useState<LicenseView | null>(null);
  const [key, setKey] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    req<LicenseView>("GET", "/api/license")
      .then(setLic)
      .catch(() => {});
  }, []);

  const activate = async () => {
    if (!key.trim() || !email.trim()) {
      toast({ kind: "err", text: t("license.need_both") });
      return;
    }
    setBusy(true);
    try {
      const next = await req<LicenseView>("POST", "/api/license/activate", {
        license_key: key.trim(),
        email: email.trim(),
      });
      setLic(next);
      setKey("");
      toast({ kind: "ok", text: t("license.activated") });
    } catch (e: any) {
      toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };

  const deactivate = async () => {
    if (!window.confirm(t("license.deactivate_q"))) return;
    setBusy(true);
    try {
      const next = await req<LicenseView>("POST", "/api/license/deactivate", {});
      setLic(next);
      toast({ kind: "ok", text: t("license.deactivated") });
    } catch (e: any) {
      toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(false);
    }
  };

  if (!lic) return null;
  const pro = lic.tier === "pro";
  const cls = easy ? "card ez-set-card" : "card setting";
  return (
    <section className={cls} id="license" data-testid="license-card">
      <div>
        <h2>{t("license.title")}</h2>
        <p>{t(pro ? "license.pro_desc" : "license.free_desc")}</p>
      </div>
      <div style={{ display: "grid", gap: 12, alignContent: "start" }}>
        <div className="pub-row">
          <span className="field-label">{t("license.status")}</span>
          <span
            className={`chip ${pro ? "chip-gold" : "chip-outline"}`}
            data-testid="license-tier"
          >
            {pro ? "Pro" : "Free"}
          </span>
        </div>
        {pro ? (
          <>
            {lic.email && (
              <div className="field-hint">
                {t("license.email")}: <b dir="ltr">{lic.email}</b>
              </div>
            )}
            <div className="field-hint" data-testid="license-until">
              {lic.expires_at
                ? t("license.until", { date: fmtDate(lic.expires_at, lang) })
                : t("license.forever")}
            </div>
            {lic.owner ? (
              <div className="field-hint">{t("license.owner_note")}</div>
            ) : (
              <div>
                <button
                  type="button"
                  className="btn btn-sm"
                  data-testid="license-off"
                  disabled={busy}
                  onClick={deactivate}
                >
                  <Icon name="lock" size={14} /> {t("license.deactivate")}
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            <div>
              <label className="field-label" htmlFor="license-key">
                {t("license.key")}
              </label>
              <textarea
                id="license-key"
                className="input mono"
                dir="ltr"
                rows={2}
                placeholder="CS1..."
                value={key}
                onChange={(e) => setKey(e.target.value)}
                disabled={busy}
                data-testid="license-key"
              />
            </div>
            <div>
              <label className="field-label" htmlFor="license-email">
                {t("license.email_label")}
              </label>
              <input
                id="license-email"
                className="input"
                type="email"
                dir="ltr"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={busy}
                data-testid="license-email"
              />
            </div>
            <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-sm primary"
                data-testid="license-on"
                disabled={busy}
                onClick={activate}
              >
                <Icon name="check" size={14} /> {t("license.activate")}
              </button>
              <a
                className="btn btn-sm"
                href={BUY_URL}
                target="_blank"
                rel="noreferrer"
                data-testid="license-buy"
              >
                {t("license.buy")}
              </a>
            </div>
            <div className="field-hint">{t("license.buy_hint")}</div>
          </>
        )}
      </div>
    </section>
  );
}
