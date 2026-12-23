import { useEffect, useId, useRef, useState } from "react";
import { api, setPickedStory, type StoryView } from "../api";
import { useI18n } from "../i18n";
import { useToast } from "../toast";

const MAX = 200;

/** 1.2.123 "What happened in this match?" for a project (clip / long-video texts): optional, one line.
 *  Saved on Enter / leaving the field; the texts use it the next time they are written. Where it disagrees with
 *  the match data, one short line asks instead of guessing. */
export function StoryBox({ pid }: { pid: string }) {
  const { t } = useI18n();
  const toast = useToast();
  const id = useId();
  const [v, setV] = useState<StoryView | null>(null);
  const [text, setText] = useState("");
  const saved = useRef<string | null>(null); // what the server has: Enter then blur saves once
  useEffect(() => {
    let live = true;
    setV(null); // another project: nothing of the old one is shown or saved
    setText("");
    saved.current = null;
    api
      .story(pid)
      .then((x) => {
        if (!live) return;
        setV(x);
        setText(x.text);
        saved.current = x.text;
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [pid]);
  if (!v) return null;
  const save = async () => {
    const clean = text.replace(/\s+/g, " ").trim().slice(0, MAX);
    if (saved.current === null || clean === saved.current) return;
    saved.current = clean;
    try {
      const x = await api.saveStory(pid, clean);
      saved.current = x.text;
      setV(x);
      setText(x.text);
      toast({ kind: "ok", text: t("story.saved") });
    } catch (e: any) {
      saved.current = v.text;
      toast({ kind: "err", text: e?.message ?? String(e), hint: e?.hint });
    }
  };
  return (
    <div className="story-box" data-testid="story-box">
      <label className="field-label" htmlFor={`${id}-in`}>
        {t("story.label")} <span className="muted">{t("story.optional")}</span>
      </label>
      <input
        id={`${id}-in`}
        className="input"
        dir="auto"
        maxLength={MAX}
        value={text}
        placeholder={t("story.placeholder")}
        aria-describedby={`${id}-hint`}
        data-testid="story-input"
        onChange={(e) => setText(e.target.value)}
        onBlur={() => void save()}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            void save();
          }
        }}
      />
      <span className="field-hint" id={`${id}-hint`}>
        {t("story.hint")}
      </span>
      <div aria-live="polite">
        {v.conflicts.map((c) => (
          <p key={c.kind} className="story-ask" role="note" data-testid="story-ask">
            {t(`story.ask_${c.kind}`, { story: t(`story.w_${c.story}`), data: t(`story.w_${c.data}`) })}
          </p>
        ))}
      </div>
    </div>
  );
}

/** The same question on the add-video screen (no project yet: sent with the import). */
export function StoryPick({ disabled }: { disabled?: boolean }) {
  const { t } = useI18n();
  const id = useId();
  const [text, setText] = useState("");
  useEffect(() => () => setPickedStory(""), []); // leaving the screen: the next video starts empty
  return (
    <div className="story-box story-pick" data-testid="import-story">
      <label className="field-label" htmlFor={`${id}-in`}>
        {t("story.label")} <span className="muted">{t("story.optional")}</span>
      </label>
      <input
        id={`${id}-in`}
        className="input"
        dir="auto"
        maxLength={MAX}
        value={text}
        disabled={disabled}
        placeholder={t("story.placeholder")}
        onChange={(e) => {
          setText(e.target.value);
          setPickedStory(e.target.value);
        }}
      />
    </div>
  );
}
