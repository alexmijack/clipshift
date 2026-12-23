// 1.2.89: the clip's 3 title options (the best-scored AI titles, safe titles fill up). One tap makes
// an option the clip's title: the card, the share preview and every share use it. "Write again" asks
// for 3 new ones. Typing your own title is always possible (then no option is marked).
// 1.2.104: "Change titles" (also on the board card and in Quick pick): never an option shown before,
// "New description too" writes a new description in the same go.
import { useEffect, useState } from "react";
import { ApiError, api, easyApi } from "../api";
import { useI18n } from "../i18n";
import type { TitleChoice } from "../multipost";
import { shareChanged } from "../share";
import { useToast } from "../toast";
import { Icon } from "./Icons";

/** 1.2.104 "Change titles": 3 new options (never one shown before), optionally a new description too.
 * Follows the job; onChanged runs when the new ones are there. */
export function useChangeTitles(pid: string, cid: string, onChanged: () => void) {
  const { t } = useI18n();
  const toast = useToast();
  const [job, setJob] = useState<string | null>(null);
  useEffect(() => {
    if (!job) return;
    let stop = false;
    const iv = window.setInterval(() => {
      api
        .job(job)
        .then((j) => {
          if (stop) return;
          if (j.status === "done" || j.status === "error" || j.status === "cancelled") {
            setJob(null);
            if (j.status !== "done") toast({ kind: "err", text: j.error?.message || t("topt.again_failed") });
            onChanged();
            shareChanged();
          }
        })
        .catch(() => {});
    }, 1500);
    return () => {
      stop = true;
      window.clearInterval(iv);
    };
  }, [job]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async (description = false) => {
    if (job) return;
    try {
      const r = await easyApi.titlesAgain(pid, cid, description);
      if (r.job) setJob(r.job.id);
      else if (r.ai.message) toast({ kind: "info", text: r.ai.message, hint: r.ai.hint });
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    }
  };
  return { busy: !!job, start };
}

/** The small "Change titles" button (board card, Quick pick). */
export function ChangeTitlesButton({ pid, cid, onChanged, label, testid }: { pid: string; cid: string; onChanged: () => void; label?: boolean; testid?: string }) {
  const { t } = useI18n();
  const ch = useChangeTitles(pid, cid, onChanged);
  return (
    <button
      type="button"
      className={`btn btn-sm btn-ghost${label ? "" : " icon-btn"} topt-change`}
      onClick={() => ch.start(false)}
      disabled={ch.busy}
      aria-label={label ? undefined : t("topt.again")}
      title={t("topt.again")}
      aria-busy={ch.busy}
      data-testid={testid ?? "title-change"}
    >
      {ch.busy ? <span className="spinner" /> : <Icon name="sparkles" size={13} />}
      {label && <span>{ch.busy ? t("topt.writing") : t("topt.again")}</span>}
    </button>
  );
}

export function TitleOptions({
  pid,
  cid,
  choice,
  onChanged,
  compact,
}: {
  pid: string;
  cid: string;
  choice: TitleChoice | undefined;
  onChanged: () => void;
  compact?: boolean;
}) {
  const { t, num } = useI18n();
  const toast = useToast();
  const [busy, setBusy] = useState<number | null>(null);
  const [pick, setPick] = useState<number | null>(choice?.pick ?? null);
  const ch = useChangeTitles(pid, cid, onChanged);
  const [withDesc, setWithDesc] = useState(false);
  const job = ch.busy;
  const opts = choice?.options ?? [];

  useEffect(() => setPick(choice?.pick ?? null), [choice?.pick, opts.map((o) => o.text).join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  if (opts.length < 2) return null;

  const choose = async (i: number) => {
    if (i === pick || busy !== null) return;
    setBusy(i);
    try {
      const r = await easyApi.pickTitle(pid, cid, i);
      setPick(r.title_choice.pick ?? i);
      onChanged();
      shareChanged();
    } catch (e) {
      if (e instanceof ApiError) toast({ kind: "err", text: e.message, hint: e.hint });
    } finally {
      setBusy(null);
    }
  };
  const again = () => ch.start(withDesc);

  return (
    <div className={`topt${compact ? " is-compact" : ""}`} data-testid="title-options">
      <div className="topt-head">
        <span className="topt-label" id={`topt-${cid}`}>
          {t("topt.label")}
        </span>
        <button type="button" className="btn btn-sm btn-ghost topt-again" onClick={again} disabled={!!job} data-testid="title-again">
          {job ? <span className="spinner" /> : <Icon name="sparkles" size={13} />} {job ? t("topt.writing") : t("topt.again")}
        </button>
      </div>
      <div className="topt-list" role="radiogroup" aria-labelledby={`topt-${cid}`}>
        {opts.map((o, i) => (
          <button
            key={`${i}-${o.text}`}
            type="button"
            role="radio"
            aria-checked={pick === i}
            className={`topt-opt${pick === i ? " is-on" : ""}`}
            onClick={() => choose(i)}
            disabled={!!job}
            dir="auto"
            data-testid={`title-option-${i}`}
          >
            <span className="topt-n mono" aria-hidden="true">
              {pick === i ? <Icon name="check" size={12} /> : num(i + 1)}
            </span>
            <span className="topt-text">{o.text}</span>
            {busy === i && <span className="spinner" />}
          </button>
        ))}
      </div>
      <label className="topt-desc">
        <input type="checkbox" checked={withDesc} onChange={(e) => setWithDesc(e.target.checked)} disabled={job} data-testid="title-again-desc" />{" "}
        {t("topt.with_desc")}
      </label>
      {pick === null && <p className="field-hint topt-own">{t("topt.own")}</p>}
    </div>
  );
}
