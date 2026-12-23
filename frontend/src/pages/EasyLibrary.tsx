import { EmptyScreen } from "../components/Welcome";
import { plainError } from "../plainerror";
import { LibrarySwitch } from "../components/LibrarySwitch";
import { useCallback, useEffect, useState } from "react";
import { easyApi, urls, type EasyLibRow } from "../api";
import { Icon } from "../components/Icons";
import { ChannelSource } from "../components/Channels";
import { PostBadges } from "../components/PublishAll";
import { WeeklyDigestCard } from "../components/EasyAuto";
import { fmtCompact, fmtTime } from "../format";
import { useI18n } from "../i18n";
import { useJobs } from "../jobs";
import { href } from "../router";
import { viewTransition } from "../vt";
import { Sep } from "../components/ui";

type Tab = "ready" | "planned" | "live";
// 1.2.82: no "Planned" tab (no planning: you share right away). A clip YouTube still holds for a
// time set before is not lost: it shows under "Live" once it is out, and in Upload history now.
const TABS: Tab[] = ["ready", "live"];

/** 1.2.106: out on TikTok alone: ClipShift reads no views there, so it doesn't promise any. */
const onlyTikTok = (r: EasyLibRow): boolean =>
  r.posts?.tiktok.status === "published" && r.posts.youtube.status !== "published" && r.posts.reels.status !== "published";

/** Easy mode Library: two simple tabs, big thumbnails, minimal text. */
export default function EasyLibrary() {
  const { t, lang } = useI18n();
  const { finishedTick } = useJobs();
  const [tab, setTab] = useState<Tab>("ready");
  const [data, setData] = useState<Record<Tab, EasyLibRow[]> | null>(null);

  const load = useCallback(() => {
    easyApi
      .library()
      .then((d) => setData(d.tabs))
      .catch(() => setData({ ready: [], planned: [], live: [] }));
  }, []);
  useEffect(load, [load, finishedTick]);

  const rows = data?.[tab] ?? [];
  const when = (iso: string | null) =>
    iso
      ? new Intl.DateTimeFormat(`${lang}-u-nu-latn`, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(iso))
      : "";

  return (
    <main className="page ez-page">
      <div className="ez-hero">
        <h1 className="display">{t("easy.library_title")}</h1>
      </div>
      <LibrarySwitch />
      <WeeklyDigestCard />
      <div className="ez-tabs" role="tablist" aria-label={t("easy.library_title")}>
        {TABS.map((k) => (
          <button
            key={k}
            role="tab"
            id={`ez-tab-${k}`}
            aria-selected={tab === k}
            aria-controls="ez-tabpanel"
            onClick={() => viewTransition("tab", () => setTab(k))}
          >
            {t(`easy.tab_${k}`)}
            {data && <span className="ez-tab-count mono">{data[k].length}</span>}
          </button>
        ))}
      </div>
      <section id="ez-tabpanel" role="tabpanel" aria-labelledby={`ez-tab-${tab}`}>
        {data === null ? (
          <div className="ez-lib-grid">
            {[0, 1, 2].map((i) => (
              <div key={i} className="skeleton" style={{ aspectRatio: "16 / 11", borderRadius: 14 }} />
            ))}
          </div>
        ) : rows.length === 0 ? (
          <EmptyScreen title={t(`easy.lib_empty_${tab}`)} body={t(`empty.${tab}_do`)} label={tab === "ready" ? t("easy.new_video") : t("empty.go_library")} to={href.library} />
        ) : (
          <ul className="ez-lib-grid">
            {rows.map((r) => (
              <li key={r.key} className="ez-lib-item">
                <a href={tab === "live" && r.url ? r.url : href.projectFromLibrary(r.project_id)} target={tab === "live" && r.url ? "_blank" : undefined} rel="noreferrer">
                  <span className="ez-lib-thumb">
                    <img src={urls.clipThumb(r.project_id, r.clip_id)} alt="" loading="lazy" />
                    <span className="ez-dur mono">{fmtTime(r.duration)}</span>
                  </span>
                  <b className="ez-lib-title" dir="auto">
                    {r.title}
                  </b>
                  <span className="ez-lib-meta">
                    {tab === "live" ? (
                      <>
                        {(r.views != null || !onlyTikTok(r)) && (
                          <>
                            <Icon name="eye" size={15} />{" "}
                            {r.views != null ? t("easy.views", { n: r.views, v: fmtCompact(r.views, lang) }) : t("easy.views_soon")}
                          </>
                        )}
                        {r.status === "locked" && <span className="muted"><Sep />{t("easy.live_private")}</span>}
                      </>
                    ) : tab === "planned" ? (
                      r.status === "failed" ? (
                        <span className="danger">
                          <Icon name="alert" size={15} /> {plainError(r?.error?.message, r?.error?.hint).message || t("common.error")}
                        </span>
                      ) : (
                        <>
                          <Icon name="calendar" size={15} /> {when(r.publish_at || r.date)}
                        </>
                      )
                    ) : (
                      <span className="muted" dir="auto">
                        {r.project_title}
                        {r.channel?.name ? <ChannelSource c={r.channel} /> : null}
                      </span>
                    )}
                  </span>
                </a>
                {r.posts && <PostBadges posts={r.posts} pid={r.project_id} cid={r.clip_id} onChanged={load} />}
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}
