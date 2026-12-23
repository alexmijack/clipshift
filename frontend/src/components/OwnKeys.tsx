// 1.2.119 Settings > Accounts: "Share to Instagram and TikTok for free, with one click". The user opens a free account
// at Zernio, connects the platforms there and pastes the key here; ClipShift then shares there by itself. Made for
// somebody who has never heard of a "key": one picture, one sentence and one big button per step, nothing in small letters.
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../api";
import { useI18n } from "../i18n";
import { useMeta } from "../meta";
import { plainError } from "../plainerror";
import { TARGET_NAME, type Social } from "../multipost";
import { servicesApi, whyText, type ServiceName, type ServiceView } from "../services";
import "../ownkeys.css";
import { accountsChanged } from "./Accounts";
import { Icon } from "./Icons";
import { PlatformIcon } from "./PlatformIcons";

type Art = "account" | "phone" | "connect" | "key" | "paste";

/** Small drawings of what the page looks like (no logos, no screenshots of other companies' pages). */
function Picture({ kind }: { kind: Art }) {
  const frame = <path className="ok-line" d="M6 12a4 4 0 0 1 4-4h100a4 4 0 0 1 4 4v56a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4zM6 20h108M12 14h.01M18 14h.01M24 14h.01" />;
  const art: Record<Art, ReactNode> = {
    account: (
      <>
        {frame}
        <circle className="ok-fill" cx="60" cy="36" r="8" />
        <path className="ok-line" d="M40 50h40" />
        <rect className="ok-main" x="42" y="56" width="36" height="10" rx="5" />
      </>
    ),
    phone: (
      <>
        <rect className="ok-line" x="38" y="4" width="44" height="72" rx="7" />
        <path className="ok-line" d="M68 12h8M68 16h8M68 20h8M46 34h28M46 42h20" />
        <circle className="ok-fill" cx="52" cy="18" r="6" />
        <rect className="ok-main" x="44" y="52" width="32" height="12" rx="6" />
        <path className="ok-tick" d="m55 58 3.5 3.5 6-7" />
      </>
    ),
    connect: (
      <>
        {frame}
        <circle className="ok-fill" cx="24" cy="36" r="7" />
        <path className="ok-line" d="M38 36h26" />
        <rect className="ok-main" x="76" y="30" width="30" height="12" rx="6" />
        <circle className="ok-fill" cx="24" cy="57" r="7" />
        <path className="ok-line" d="M38 57h26" />
        <rect className="ok-main" x="76" y="51" width="30" height="12" rx="6" />
      </>
    ),
    key: (
      <>
        {frame}
        <circle className="ok-line ok-thick" cx="34" cy="46" r="9" />
        <path className="ok-line ok-thick" d="M43 46h38M72 46v8M80 46v10" />
        <rect className="ok-main" x="86" y="26" width="20" height="10" rx="5" />
      </>
    ),
    paste: (
      <>
        <rect className="ok-line" x="10" y="22" width="100" height="20" rx="5" />
        <path className="ok-dots" d="M20 32h.01M29 32h.01M38 32h.01M47 32h.01M56 32h.01M65 32h.01M74 32h.01" />
        <rect className="ok-main" x="34" y="52" width="52" height="14" rx="7" />
        <path className="ok-tick" d="m55 59 3.5 3.5 6-7" />
      </>
    ),
  };
  return (
    <svg className="ok-pic" viewBox="0 0 120 80" aria-hidden="true">
      {art[kind]}
    </svg>
  );
}

function Step({ n, art, title, text, link, children }: { n: number; art: Art; title: string; text: string; link?: { href: string; label: string }; children?: ReactNode }) {
  const { num } = useI18n();
  return (
    <li className="ok-step">
      <Picture kind={art} />
      <div className="ok-step-text">
        <h4>
          <span className="ok-num" aria-hidden="true">
            {num(n)}
          </span>
          {title}
        </h4>
        <p>{text}</p>
        {children}
        {link && (
          <a className="btn ok-btn" href={link.href} target="_blank" rel="noreferrer">
            <Icon name="link" size={18} /> {link.label}
          </a>
        )}
      </div>
    </li>
  );
}

function KeyForm({ s, onDone }: { s: ServiceView; onDone: (v: ServiceView) => void }) {
  const { t } = useI18n();
  const id = useId();
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const go = async (value: string) => {
    if (!value.trim()) {
      setWhy(t("svc.why_empty"));
      return field.current?.focus();
    }
    setBusy(true);
    setWhy(null);
    try {
      const v = await servicesApi.check(s.service, value);
      setKey("");
      onDone(v);
    } catch (e) {
      setWhy(e instanceof ApiError && !e.code && e.message ? plainError(e.message).message : whyText(t, e instanceof ApiError ? (e.code === "bad_key" ? "wrong_key" : e.code) : "down", s.name));
      field.current?.focus();
    } finally {
      setBusy(false);
    }
  };
  return (
    <form
      className="ok-form"
      onSubmit={(e) => {
        e.preventDefault();
        go(key);
      }}
    >
      <label htmlFor={id}>{t("svc.key")}</label>
      <div className="ok-field">
        <input
          id={id}
          ref={field}
          className="input"
          type="password"
          autoComplete="off"
          spellCheck={false}
          dir="ltr"
          value={key}
          maxLength={4000}
          aria-invalid={!!why}
          aria-describedby={why ? `${id}-why` : undefined}
          onChange={(e) => setKey(e.target.value)}
          data-testid={`own-key-${s.service}`}
        />
        {!!navigator.clipboard?.readText && (
          <button
            type="button"
            className="btn ok-btn"
            onClick={() =>
              navigator.clipboard
                .readText()
                .then((x) => setKey(x.trim()))
                .catch(() => field.current?.focus())
            }
          >
            <Icon name="copy" size={18} /> {t("svc.paste")}
          </button>
        )}
      </div>
      {why && (
        <p className="ok-why" role="alert" id={`${id}-why`} data-testid={`own-why-${s.service}`}>
          <Icon name="alert" size={20} /> {why}
        </p>
      )}
      <span className="sr-only" role="status">
        {busy ? t("svc.trying") : ""}
      </span>
      <button type="submit" className="btn btn-primary ok-btn ok-main-btn" disabled={busy} data-testid={`own-try-${s.service}`}>
        {busy ? <span className="spinner" aria-hidden="true" /> : <Icon name="check" size={20} />} {t(busy ? "svc.trying" : "svc.try")}
      </button>
    </form>
  );
}

/** A key is there: which accounts it reaches, and what to do about one it doesn't. */
function Connected({ s, onDone, fresh }: { s: ServiceView; onDone: (v: ServiceView) => void; fresh: boolean }) {
  const { t, num } = useI18n();
  const state = useRef<HTMLParagraphElement>(null);
  // the key field just went away: the result is read out and the focus stays here
  useEffect(() => {
    if (fresh) state.current?.focus();
  }, [fresh]);
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState<string | null>(null);
  const ps = Object.entries(s.platforms) as [Social, NonNullable<ServiceView["platforms"][Social]>][];
  const any = ps.some(([, x]) => x.connected);
  const act = (ask: () => Promise<ServiceView>) => {
    setBusy(true);
    setWhy(null);
    ask()
      .then(onDone)
      .catch((e) => setWhy(e instanceof ApiError && !e.code && e.message ? plainError(e.message).message : whyText(t, e instanceof ApiError ? e.code : "down", s.name)))
      .finally(() => setBusy(false));
  };
  return (
    <div className="ok-connected" data-testid={`own-ok-${s.service}`}>
      {s.problem ? (
        <p className="ok-why" role="status" ref={state} tabIndex={-1}>
          <Icon name="alert" size={20} /> {whyText(t, s.problem, s.name)}
        </p>
      ) : (
        <p className="ok-state" role="status" ref={state} tabIndex={-1}>
          <Icon name={any ? "check" : "alert"} size={22} /> <b>{t(any ? "svc.ok" : "svc.none")}</b>
        </p>
      )}
      <ul>
        {ps.map(([p, x]) => (
          <li key={p} data-testid={`own-${p}`} data-on={x.connected}>
            <PlatformIcon p={p} size={28} />
            <div>
              <b>{x.connected ? TARGET_NAME[p] : t("svc.missing", { name: TARGET_NAME[p] })}</b>
              {x.connected ? <bdi>{p === "facebook" ? x.account : `@${(x.account ?? "").replace(/^@/, "")}`}</bdi>  : x.why && x.why !== "no_account" ? (
                <span>{whyText(t, x.why, s.name, p)}</span>
              ) : (
                p === "reels" && <span>{`${t("svc.s2_t")}. ${t("svc.s2_d")}`}</span> // the usual reason: Zernio can't add a personal account
              )}
              {x.choices.length > 1 && (
                <label className="ok-pick">
                  {t("svc.pick", { name: TARGET_NAME[p] })}
                  <select className="select" value={x.id ?? ""} onChange={(e) => act(() => servicesApi.pick(s.service, p, e.target.value))}>
                    {x.choices.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            {!x.connected && (
              <a className="btn ok-btn" href={s.links.connect} target="_blank" rel="noreferrer">
                {t("svc.s3_b")}
              </a>
            )}
          </li>
        ))}
      </ul>
      {s.left && <p>{t("svc.left", { n: num(s.left.left) })}</p>}
      {why && (
        <p className="ok-why" role="alert">
          <Icon name="alert" size={20} /> {why}
        </p>
      )}
      <div className="ok-btns">
        <button type="button" className="btn ok-btn" disabled={busy} onClick={() => act(() => servicesApi.check(s.service))} data-testid={`own-again-${s.service}`}>
          {busy ? <span className="spinner" aria-hidden="true" /> : <Icon name="refresh" size={18} />} {t(busy ? "svc.trying" : "svc.again")}
        </button>
        <button type="button" className="btn btn-ghost ok-btn" disabled={busy} onClick={() => window.confirm(t("svc.off_q", { service: s.name })) && act(() => servicesApi.forget(s.service))}>
          {t("svc.off")}
        </button>
      </div>
    </div>
  );
}

function Foot({ s }: { s: ServiceView }) {
  const { t } = useI18n();
  return (
    <p className="ok-foot">
      <span>
        {t("svc.path")}{" "}
        <a href={s.links.privacy} target="_blank" rel="noreferrer">
          {t("svc.privacy", { service: s.name })}
        </a>
      </span>
    </p>
  );
}

function ZernioSteps({ s, onDone }: { s: ServiceView; onDone: (v: ServiceView) => void }) {
  const { t } = useI18n();
  return (
    <ol className="ok-steps">
      <Step n={1} art="account" title={t("svc.s1_t")} text={t("svc.s1_d")} link={{ href: s.links.signup, label: t("svc.s1_b") }} />
      <Step n={2} art="phone" title={t("svc.s2_t")} text={t("svc.s2_d")}>
        <details className="ok-how">
          <summary>
            {t("svc.s2_how")} <Icon name="chevron-down" size={18} />
          </summary>
          <ol>
            {["s2_1", "s2_2", "s2_3", "s2_4"].map((k) => (
              <li key={k}>{t(`svc.${k}`)}</li>
            ))}
          </ol>
        </details>
      </Step>
      <Step n={3} art="connect" title={t("svc.s3_t")} text={t("svc.s3_d")} link={{ href: s.links.connect, label: t("svc.s3_b") }} />
      <Step n={4} art="key" title={t("svc.s4_t")} text={t("svc.s4_d")} link={{ href: s.links.keys, label: t("svc.s4_b") }} />
      <Step n={5} art="paste" title={t("svc.s5_t")} text={t("svc.s5_d")}>
        <KeyForm s={s} onDone={onDone} />
      </Step>
    </ol>
  );
}

function UploadPostSteps({ s, onDone }: { s: ServiceView; onDone: (v: ServiceView) => void }) {
  const { t } = useI18n();
  return (
    <ol className="ok-steps">
      <Step n={1} art="account" title={t("svc.fb_s1_t")} text={t("svc.fb_s1_d")} link={{ href: s.links.signup, label: `${s.name}` }} />
      <Step n={2} art="connect" title={t("svc.fb_s2_t")} text={t("svc.fb_s2_d")} link={{ href: s.links.connect, label: t("svc.s3_b") }} />
      <Step n={3} art="key" title={t("svc.s4_t")} text={t("svc.fb_s4_d")} link={{ href: s.links.keys, label: t("svc.s4_b") }} />
      <Step n={4} art="paste" title={t("svc.s5_t")} text={t("svc.s5_d")}>
        <KeyForm s={s} onDone={onDone} />
      </Step>
    </ol>
  );
}

/** `only`: the dialog of one platform (it is open then, and shows that platform's service alone). */
export function OwnKeys({ only }: { only?: Social }) {
  const { t } = useI18n();
  const meta = useMeta();
  const [v, setV] = useState<Record<ServiceName, ServiceView> | null>(null);
  const [open, setOpen] = useState(!!only);
  const load = useCallback(() => void servicesApi.list().then(setV, () => {}), []);
  useEffect(load, [load]);
  const [fresh, setFresh] = useState<ServiceName | null>(null);
  const done = (x: ServiceView) => {
    setFresh(x.has_key && !v?.[x.service].has_key ? x.service : null);
    setV((cur) => cur && { ...cur, [x.service]: x });
    accountsChanged();
  };
  if (!v || meta?.is_local === false) return null;
  const { zernio: z, uploadpost: u } = v;
  const fb = (
    <>
      {u.has_key && <Connected s={u} onDone={done} fresh={fresh === "uploadpost"} />}
      {(!u.has_key || u.problem === "bad_key") && <UploadPostSteps s={u} onDone={done} />}
      <Foot s={u} />
    </>
  );
  if (only === "facebook")
    return (
      <section className="ok-card" aria-labelledby="ok-fb" data-testid="own-keys">
        <h3 id="ok-fb">{t("svc.fb_title")}</h3>
        <p>{t("svc.fb_lede")}</p>
        {fb}
      </section>
    );
  return (
    <section className="ok-card" aria-labelledby="ok-title" data-testid="own-keys">
      <h3 id="ok-title">
        <PlatformIcon p="reels" size={26} /> <PlatformIcon p="tiktok" size={26} /> <span>{t("svc.title")}</span>
      </h3>
      <p>{t("svc.lede")}</p>
      {z.has_key && <Connected s={z} onDone={done} fresh={fresh === "zernio"} />}
      {(!z.has_key || z.problem === "bad_key") && (
        <>
          <button type="button" className={`btn ok-btn ok-main-btn${open ? "" : " btn-primary"}`} aria-expanded={open} aria-controls="ok-steps" onClick={() => setOpen((x) => !x)} data-testid="own-open">
            {t(open ? "svc.close" : "svc.how")}
          </button>
          <div id="ok-steps">{open && <ZernioSteps s={z} onDone={done} />}</div>
        </>
      )}
      <Foot s={z} />
      {!only && (
        <details className="ok-more" open={u.has_key || undefined} data-testid="own-more">
          <summary>
            <PlatformIcon p="facebook" size={24} /> {t("svc.fb_title")} <Icon name="chevron-down" size={18} />
          </summary>
          <p>{t("svc.fb_lede")}</p>
          {fb}
        </details>
      )}
    </section>
  );
}

/** The one line TikTok asks for, right where the user shares (never posted without it being shown). */
export function TikTokLine({ className = "" }: { className?: string }) {
  const { t } = useI18n();
  const [a, b] = t("svc.tt_line").split("{music}");
  return (
    <p className={`ok-tiktok ${className}`} data-testid="tiktok-line">
      <PlatformIcon p="tiktok" size={16} />{" "}
      <span>
        {a}
        <a href="https://www.tiktok.com/legal/page/global/music-usage-confirmation/en" target="_blank" rel="noreferrer">
          {t("svc.tt_music")}
        </a>
        {b}
      </span>
    </p>
  );
}
