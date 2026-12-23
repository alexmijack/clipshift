// polish-1 (1.2.81): the small "..." menu of the top bar. The bar itself shows only Create, Library,
// Settings, the Pro switch and the theme; the places used less often live here: Updates (with its
// "New" badge), Upload history, Photo slideshow, the UI language and, in Pro, Queue / Stats / Studio.
// A disclosure (button + list of links), not an ARIA menu: plain links and a select, Tab works.
import { useEffect, useId, useRef, useState } from "react";
import { useAppState } from "../appstate";
import { UI_LANGUAGES, useI18n } from "../i18n";
import { isActive, useJobs } from "../jobs";
import { chooseLanguage } from "../meta";
import { href, useRoute } from "../router";
import { Icon } from "./Icons";

type Item = { href: string; label: string; icon: string; active: boolean; badge?: string | number | null };

export function MoreMenu({ pro }: { pro?: boolean }) {
  const { t, lang, setLang, num } = useI18n();
  const route = useRoute();
  const { state } = useAppState();
  const { jobs } = useJobs();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const id = useId();
  const fresh = !!state?.updates_new && route.name !== "updates";
  const running = pro ? jobs.filter(isActive).length : 0;
  // the Easy home screen has its own big language switch: one language control per screen
  const showLang = pro || route.name !== "library";

  useEffect(() => setOpen(false), [route.name]);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      box.current?.querySelector<HTMLButtonElement>(".more-btn")?.focus();
    };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", esc);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", esc);
    };
  }, [open]);

  const items: Item[] = [
    { href: href.history, label: t("history.title"), icon: "list", active: route.name === "history" },
    ...(pro
      ? [
          { href: href.queue, label: t("nav.queue"), icon: "layers", active: route.name === "queue", badge: running ? num(running) : null },
          { href: href.stats, label: t("nav.stats"), icon: "chart", active: route.name === "stats" },
          { href: href.studio(), label: t("nav.studio"), icon: "wand", active: route.name === "studio" },
        ]
      : []),
    { href: href.slideshows, label: t("slideshow.home_title"), icon: "image", active: route.name === "slideshows" || route.name === "slideshow" },
    { href: href.updates, label: t("nav.updates"), icon: "bell", active: route.name === "updates", badge: fresh ? t("updates.badge") : null },
  ];

  return (
    <div className="more-menu" ref={box}>
      <button
        type="button"
        className="btn btn-ghost icon-btn more-btn"
        aria-expanded={open}
        aria-controls={id}
        aria-label={fresh ? `${t("nav.more")} ${t("updates.badge")}` : t("nav.more")}
        title={t("nav.more")}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon name="more" />
        {fresh && <span className="more-dot" aria-hidden="true" />}
      </button>
      {open && (
        <div className="more-pop" id={id}>
          <nav aria-label={t("nav.more")}>
            <ul>
              {items.map((it) => (
                <li key={it.href}>
                  <a href={it.href} aria-current={it.active ? "page" : undefined} onClick={() => setOpen(false)}>
                    <Icon name={it.icon} size={16} />
                    <span>{it.label}</span>
                    {it.badge != null && <span className="nav-new">{it.badge}</span>}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          {showLang && (
          <label className="more-lang">
            <span className="field-label">{t("lang.label")}</span>
            <select className="select" value={lang} onChange={(e) => chooseLanguage(e.target.value, setLang)}>
              {UI_LANGUAGES.map((l) => (
                <option key={l.code} value={l.code} lang={l.code}>
                  {l.name}
                </option>
              ))}
            </select>
          </label>
          )}
        </div>
      )}
    </div>
  );
}
