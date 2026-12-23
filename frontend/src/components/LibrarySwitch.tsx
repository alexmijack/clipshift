// polish-1 (1.2.81): the Library has two views, the clips and the upload history (the history used to
// be its own place in the top bar).
import { useI18n } from "../i18n";
import { href, useRoute } from "../router";
import { Icon } from "./Icons";

export function LibrarySwitch() {
  const { t } = useI18n();
  const route = useRoute();
  const onHistory = route.name === "history";
  return (
    <nav className="lib-switch" aria-label={t("easy.nav_library")}>
      <a href={href.publish()} aria-current={!onHistory ? "page" : undefined}>
        <Icon name="film" size={15} /> {t("nav.lib_clips")}
      </a>
      <a href={href.history} aria-current={onHistory ? "page" : undefined}>
        <Icon name="list" size={15} /> {t("history.title")}
      </a>
    </nav>
  );
}
