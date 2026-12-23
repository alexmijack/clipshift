// 1.2.109 "Question at the end" in the Edit sheet: off by default. Switched on, the local AI writes one short question
// about this clip (or you type your own); the live preview jumps to it. The video that goes out gets the same one.
import { useEffect, useState } from "react";
import { api, easyApi, type QuestionInfo } from "../api";
import { useI18n } from "../i18n";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import { Toggle } from "./ui";

export function QuestionEdit({
  pid,
  cid,
  info,
  disabled,
  onChanged,
}: {
  pid: string;
  cid: string;
  info: QuestionInfo | undefined;
  disabled: boolean;
  /** show: jump the preview to the question */
  onChanged: (show: boolean) => void;
}) {
  const { t } = useI18n();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<string | null>(null);
  const [words, setWords] = useState(info?.text ?? "");
  useEffect(() => setWords(info?.text ?? ""), [info?.text]);

  const fail = (e: unknown) => {
    const err = e as { message?: string; hint?: string };
    toast({ kind: "err", text: err.message ?? String(e), hint: err.hint });
  };
  useEffect(() => {
    if (!job) return;
    const iv = window.setInterval(() => {
      api
        .job(job)
        .then((j) => {
          if (j.status === "queued" || j.status === "running") return;
          setJob(null);
          const text = (j.result as { question?: string | null } | null)?.question;
          if (!text) toast({ kind: "info", text: t("cq.none"), hint: t("cq.own_hint") });
          onChanged(!!text);
        })
        .catch(() => {});
    }, 1200);
    return () => window.clearInterval(iv);
  }, [job]); // eslint-disable-line react-hooks/exhaustive-deps

  const write = async () => {
    const r = await easyApi.question(pid, cid);
    if (r.job) setJob(r.job.id);
    else if (r.ai.message) toast({ kind: "info", text: r.ai.message, hint: r.ai.hint });
  };
  const act = async (f: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await f();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const flip = (on: boolean) =>
    act(async () => {
      await easyApi.edit(pid, cid, { question: on });
      onChanged(on && !!info?.text);
      if (on && !info?.text && info?.ai) await write();
    });
  const save = () => {
    const text = words.trim();
    if (text === (info?.text ?? "")) return;
    act(async () => {
      await easyApi.edit(pid, cid, { question_text: text });
      onChanged(!!text);
    });
  };

  const on = !!info?.on;
  return (
    <section className="ces-sec" data-testid="ces-question">
      <div className="toggle-line">
        <span>
          <b>{t("cq.title")}</b>
          <span className="muted ez-hint">{info && info.from === null ? t("cq.short") : t("cq.hint")}</span>
        </span>
        <Toggle checked={on} onChange={flip} label={t("cq.title")} disabled={disabled || busy || !info || (info.from === null && !on)} />
      </div>
      {on && info?.from !== null && (
        <div className="cq-row">
          <input
            className="input"
            dir="auto"
            maxLength={80}
            value={words}
            placeholder={job ? t("cq.writing") : t("cq.own")}
            aria-label={t("cq.title")}
            disabled={disabled || !!job}
            data-testid="cq-text"
            onChange={(e) => setWords(e.target.value)}
            onBlur={save}
            onKeyDown={(e) => e.key === "Enter" && save()}
          />
          {info?.ai && (
            <button type="button" className="btn btn-sm" disabled={disabled || busy || !!job} onClick={() => act(write)} aria-busy={!!job} data-testid="cq-write">
              {job ? <span className="spinner" /> : <Icon name="sparkles" size={14} />} {info.text ? t("cq.again") : t("cq.write")}
            </button>
          )}
        </div>
      )}
    </section>
  );
}
