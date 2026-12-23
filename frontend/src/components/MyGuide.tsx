import { useEffect, useRef, useState } from "react";
import { api, type GuideSummary, type GuideView } from "../api";
import { useI18n } from "../i18n";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import { Toggle } from "./ui";

const MAX_BYTES = 250_000;

/** What the app read from the file: shown before saving and on the card. */
function GuideFacts({ s }: { s: GuideSummary }) {
  const { t } = useI18n();
  const r = s.rules;
  const cores = Object.entries(s.hashtag_cores);
  return (
    <ul className="guide-facts" data-testid="guide-facts">
      {s.channel_name && (
        <li>
          <b>{t("guide.f_channel")}</b> <span dir="auto">{s.channel_name}</span>{" "}
          {s.channel_tag && <span className="muted" dir="ltr">{s.channel_tag}</span>}
        </li>
      )}
      <li>
        <b>{t("guide.f_titles")}</b>{" "}
        {t("guide.f_titles_v", { n: r.long_titles, lo: r.long_len[0], hi: r.long_len[1], e: r.long_emojis })}
      </li>
      <li>
        <b>{t("guide.f_shorts")}</b> {t("guide.f_shorts_v", { n: r.short_titles, lo: r.short_emojis[0], hi: r.short_emojis[1] })}
      </li>
      <li>
        <b>{t("guide.f_tags")}</b>{" "}
        {t("guide.f_tags_v", { hlo: r.hashtags[0], hhi: r.hashtags[1], tlo: r.tags[0], thi: r.tags[1] })}
      </li>
      <li>
        <b>{t("guide.f_hook")}</b> {t("guide.f_hook_v", { lo: r.hook_words[0], hi: r.hook_words[1] })}
      </li>
      {s.labels.length > 0 && (
        <li>
          <b>{t("guide.f_labels")}</b> <span dir="auto">{s.labels.join(" · ")}</span>
        </li>
      )}
      {cores.length > 0 && (
        <li>
          <b>{t("guide.f_cores")}</b> <span dir="auto">{cores.map(([g, v]) => `${g}: ${v.length}`).join(" · ")}</span>
        </li>
      )}
      {s.people.length > 0 && (
        <li>
          <b>{t("guide.f_people")}</b> <span dir="auto">{s.people.join(", ")}</span>{" "}
          <span className="muted">{t("guide.f_people_hint")}</span>
        </li>
      )}
      {(s.socials.length > 0 || s.sign_off || s.shorts_comment || s.cta_text) && (
        <li>
          <b>{t("guide.f_verbatim")}</b>
          <pre className="guide-verbatim" dir="auto" tabIndex={0} aria-label={t("guide.f_verbatim")} data-testid="guide-verbatim">
            {[s.cta_text, s.sign_off, s.shorts_comment, ...s.socials].filter(Boolean).join("\n")}
          </pre>
        </li>
      )}
      <li>
        <b>{t("guide.f_examples")}</b>{" "}
        {t("guide.f_examples_v", { long: s.examples.long, short: s.examples.short, hooks: s.examples.hooks, q: s.examples.questions })}
        <span className="muted"> {t("guide.f_examples_hint")}</span>
      </li>
      {s.missing.length > 0 && (
        <li className="guide-missing">
          <Icon name="alert" size={14} /> {t("guide.f_missing", { n: s.missing.length })}
        </li>
      )}
    </ul>
  );
}

/** 1.2.123 Settings: "My style: On / Off" + "Upload a style file" (the creator's own guide, read as data). */
export function MyGuideCard({ easy }: { easy?: boolean }) {
  const { t } = useI18n();
  const toast = useToast();
  const [v, setV] = useState<GuideView | null>(null);
  const [draft, setDraft] = useState<{ text: string; name: string; summary: GuideSummary } | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    api.myGuide().then(setV).catch(() => {});
  }, []);
  const fail = (e: any) => toast({ kind: "err", text: e?.message ?? String(e), hint: e?.hint });
  const pick = async (f: File | undefined) => {
    if (!f) return;
    if (input.current) input.current.value = "";
    if (f.size > MAX_BYTES || !/\.(md|markdown|txt)$/i.test(f.name)) {
      toast({ kind: "err", text: t("guide.bad_file") });
      return;
    }
    setBusy(true);
    try {
      const text = await f.text();
      const r = await api.previewGuide(text, f.name);
      setDraft({ text, name: f.name, summary: r.summary });
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    if (!draft) return;
    setBusy(true);
    try {
      setV(await api.saveGuide(draft.text, draft.name));
      setDraft(null);
      toast({ kind: "ok", text: t("guide.saved") });
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const flip = async (on: boolean) => {
    setBusy(true);
    try {
      setV(await api.switchGuide(on));
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  if (!v) return null;
  const id = easy ? "ez-set-guide" : "set-guide";
  return (
    <section className={easy ? "card ez-set-card" : "card setting"} aria-labelledby={id} id="my-guide" data-testid="my-guide">
      <div>
        <h2 id={id}>{t("guide.title")}</h2>
        {!easy && <p>{t("guide.desc")}</p>}
      </div>
      <div className="guide-body">
        {easy && <p className="muted ez-hint">{t("guide.desc")}</p>}
        <div className="toggle-line">
          <span>
            <b>{t("guide.switch")}</b>
            <span className="muted ez-hint" id={`${id}-state`}>
              {!v.exists ? t("guide.none") : v.enabled ? t("guide.on_hint") : t("guide.off_hint")}
            </span>
          </span>
          <Toggle
            checked={v.enabled}
            onChange={flip}
            label={t("guide.switch")}
            disabled={!v.exists || busy}
            describedBy={`${id}-state`}
          />
        </div>
        {v.summary && !draft && (
          <p className="muted ez-hint" dir="auto">
            {t("guide.current", { name: v.summary.source_name || "—" })}
          </p>
        )}
        {!draft && (
          <div className="guide-actions">
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => input.current?.click()} data-testid="guide-upload">
              <Icon name="upload" size={14} /> {v.exists ? t("guide.replace") : t("guide.upload")}
            </button>
          </div>
        )}
        <input
          ref={input}
          type="file"
          accept=".md,.markdown,.txt,text/markdown,text/plain"
          hidden
          aria-hidden="true"
          tabIndex={-1}
          onChange={(e) => void pick(e.target.files?.[0])}
        />
        {draft && (
          <div className="guide-preview" role="region" aria-label={t("guide.preview")} data-testid="guide-preview">
            <b>{t("guide.preview")}</b>
            <GuideFacts s={draft.summary} />
            <div className="guide-actions">
              <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={save} data-testid="guide-save">
                {t("guide.save")}
              </button>
              <button type="button" className="btn btn-sm btn-ghost" disabled={busy} onClick={() => setDraft(null)}>
                {t("common.cancel")}
              </button>
            </div>
          </div>
        )}
        <p className="field-hint">{t("guide.private")}</p>
      </div>
    </section>
  );
}
