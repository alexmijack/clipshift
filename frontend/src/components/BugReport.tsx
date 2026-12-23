// 1.2.95: "Report a bug" shows what ClipShift fills in by itself before the GitHub form opens:
// the last step, the video source and download ways tried, version, system, CPU / GPU and a short log
// tail, all masked on the server (feedback.bug_report: no tokens, e-mails, user names, channel links).
import { useEffect, useState } from "react";
import { api } from "../api";
import { feedbackUrl, setBugReportHost, type BugReport } from "../feedback";
import { useI18n } from "../i18n";
import { Icon } from "./Icons";
import { Modal } from "./ui";

export function BugReportHost() {
  const { t } = useI18n();
  const [open, setOpen] = useState<{ error: string | null } | null>(null);
  const [report, setReport] = useState<BugReport | null>(null);
  const [failed, setFailed] = useState(false);
  const [withLog, setWithLog] = useState(true);

  useEffect(() => {
    setBugReportHost((error) => {
      setOpen({ error });
      setReport(null);
      setFailed(false);
      api.feedbackReport().then(setReport).catch(() => setFailed(true));
    });
    return () => setBugReportHost(null);
  }, []);
  if (!open) return null;
  const close = () => setOpen(null);
  const send = () => {
    const r = report ? { ...report, log: withLog ? report.log : "" } : null;
    window.open(feedbackUrl("bug", open.error, r), "_blank", "noopener,noreferrer");
    close();
  };
  return (
    <Modal
      title={t("bugrep.title")}
      onClose={close}
      wide
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={close}>
            {t("common.cancel")}
          </button>
          <button type="button" className="btn btn-primary" onClick={send} disabled={!report && !failed} data-testid="bugrep-open">
            <Icon name="link" size={14} />
            {t("bugrep.open")}
          </button>
        </>
      }
    >
      <p className="muted">{t("bugrep.intro")}</p>
      {!report && !failed && <span className="spinner" aria-label={t("bugrep.loading")} />}
      {failed && <p className="muted small">{t("bugrep.failed")}</p>}
      {report && (
        <div className="bugrep" data-testid="bugrep-preview">
          {open.error && (
            <>
              <h3>{t("bugrep.error")}</h3>
              <pre dir="ltr" tabIndex={0}>{open.error}</pre>
            </>
          )}
          <h3>{t("bugrep.details")}</h3>
          <pre dir="ltr" tabIndex={0}>{report.details}</pre>
          <h3>{t("bugrep.hardware")}</h3>
          <pre dir="ltr" tabIndex={0}>{report.hardware}</pre>
          <label className="toggle-line bugrep-log-toggle">
            <input type="checkbox" checked={withLog} onChange={(e) => setWithLog(e.target.checked)} />
            <span>{t("bugrep.with_log")}</span>
          </label>
          {withLog && <pre dir="ltr" tabIndex={0} className="bugrep-log">{report.log || "-"}</pre>}
          <p className="muted small">{t("bugrep.masked")}</p>
        </div>
      )}
    </Modal>
  );
}
