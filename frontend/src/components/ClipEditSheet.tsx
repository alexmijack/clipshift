// 1.2.102 "Edit" on a clip card: everything about ONE clip in one calm sheet, so the card itself stays
// simple (preview, score, title, tick box, Edit). Inside: the live preview (what will be shared, drawn
// from the video, no render), the 3 title options, the slow-motion replay switch (this clip only, big
// moments only), "Why this score?", and the tools that were on the card or in its "..." menu: lengthen /
// shorten on the timeline, share only this clip, upload by hand.
import { useEffect, useState } from "react";
import { easyApi } from "../api";
import { fmtTime } from "../format";
import { useI18n } from "../i18n";
import { shareChanged, type ShareCard } from "../share";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import LiveClip, { useLiveView } from "./LiveClip";
import { ScoreBadge } from "./ScoreWhy";
import { QuestionEdit } from "./QuestionEdit";
import { BleepSwitch } from "./BleepSwitch";
import { StoryBox } from "./StoryBox";
import { TitleOptions } from "./TitleOptions";
import { Modal, Toggle } from "./ui";
import "../clipedit.css";

export function ClipEditSheet({
  pid,
  card,
  onClose,
  onTrim,
  onShare,
  onManual,
  onChanged,
}: {
  pid: string;
  card: ShareCard;
  onClose: () => void;
  /** lengthen / shorten on the timeline (null: no full video to cut from) */
  onTrim: (() => void) | null;
  onShare: (() => void) | null;
  onManual: (() => void) | null;
  onChanged: () => void;
}) {
  const { t } = useI18n();
  const toast = useToast();
  const [rev, setRev] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [sound, setSound] = useState(false);
  const [busy, setBusy] = useState(false);
  const [seek, setSeek] = useState<{ t: number; n: number } | null>(null);
  const { view } = useLiveView(pid, card.id, true, rev);
  const rp = view?.live.replay;
  const [wantSeek, setWantSeek] = useState<"replay" | "question" | null>(null);

  // switched on: jump to just before the replay / the question, so it shows at once
  useEffect(() => {
    const q = view?.live.question;
    const at = wantSeek === "replay" ? view?.replays?.[0]?.at : wantSeek === "question" && q?.text ? q.from : null;
    if (!view || at == null) return;
    setWantSeek(null);
    setSeek((s) => ({ t: Math.max(view.start, at - 1.5), n: (s?.n ?? 0) + 1 }));
    setPlaying(true);
  }, [wantSeek, view]);

  const setReplay = async (on: boolean) => {
    setBusy(true);
    try {
      await easyApi.edit(pid, card.id, { replay: on });
      setRev((r) => r + 1);
      if (on) setWantSeek("replay");
      shareChanged();
      onChanged();
    } catch (e) {
      const err = e as { message?: string; hint?: string };
      toast({ kind: "err", text: err.message ?? String(e), hint: err.hint });
    } finally {
      setBusy(false);
    }
  };

  const canEdit = card.status.kind === "not_shared" || card.status.kind === "failed";
  return (
    <Modal title={t("ces.title")} onClose={onClose} wide>
      <div className="ces" data-testid="clip-edit" data-clip={card.id}>
        <div className="ces-media">
          {card.video.kind === "none" ? (
            <div className="ces-nofile">
              <Icon name="film" size={26} />
              <span>{t("space.files_freed")}</span>
            </div>
          ) : (
            <LiveClip
              pid={pid}
              cid={card.id}
              start={card.start}
              end={card.end}
              playing={playing}
              muted={!sound}
              title={card.title}
              rev={rev}
              seek={seek}
              testid="ces-live"
            />
          )}
          {card.video.kind !== "none" && (
            <div className="ces-play">
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setPlaying((p) => !p)}
                aria-label={playing ? t("share.pause") : t("share.play", { title: card.title })}
              >
                <Icon name={playing ? "pause" : "play"} size={14} />
              </button>
              <button type="button" className="btn btn-sm" aria-pressed={sound} onClick={() => setSound((s) => !s)}>
                <Icon name={sound ? "volume" : "volume-x"} size={14} /> {sound ? t("ces.sound_on") : t("ces.sound_off")}
              </button>
              <span className="muted mono ces-dur">{fmtTime(card.duration)}</span>
            </div>
          )}
        </div>

        <div className="ces-side">
          <section className="ces-sec">
            <h3 className="ces-h">{t("ces.title_h")}</h3>
            <p className="ces-name" dir="auto">
              {card.title || t("mc.untitled", { from: fmtTime(card.start), to: fmtTime(card.end) })}
            </p>
            {canEdit && <TitleOptions pid={pid} cid={card.id} choice={card.title_choice} onChanged={onChanged} />}
            {canEdit && <StoryBox pid={pid} />}
          </section>

          <section className="ces-sec">
            <div className="toggle-line">
              <span>
                <b>{t("ces.replay")}</b>
                <span className="muted ez-hint" data-testid="ces-replay-hint">
                  {!rp
                    ? t("ces.replay_hint")
                    : !rp.possible
                      ? t("ces.replay_none")
                      : rp.no_room
                        ? t("ces.replay_no_room")
                        : t("ces.replay_hint")}
                </span>
              </span>
              <span data-testid="ces-replay">
                <Toggle
                  checked={!!rp?.on}
                  onChange={setReplay}
                  label={t("ces.replay")}
                  disabled={busy || !rp || (!rp.possible && !rp.on) || !canEdit}
                />
              </span>
            </div>
          </section>

          {card.video.kind !== "none" && (
            <section className="ces-sec">
              <BleepSwitch
                pid={pid}
                cid={card.id}
                on={card.bleep !== false}
                shared={card.status.shared.length > 0}
                disabled={card.status.kind === "working"}
                onChanged={() => {
                  setRev((r) => r + 1);
                  onChanged();
                }}
              />
            </section>
          )}

          <QuestionEdit
            pid={pid}
            cid={card.id}
            info={view?.live.question}
            disabled={!canEdit}
            onChanged={(show) => {
              setRev((r) => r + 1);
              if (show) setWantSeek("question");
              shareChanged();
              onChanged();
            }}
          />

          <section className="ces-sec ces-score-line">
            <ScoreBadge
              pid={pid}
              cid={card.id}
              score={card.viral_score}
              manual={card.manual}
              scored={card.scored}
              className="ces-score mono"
              testid="ces-score"
              onChanged={onChanged}
            />
            <span className="muted">{t("ces.score_hint")}</span>
          </section>

          <section className="ces-sec ces-tools" aria-label={t("ces.tools")}>
            {onTrim && (
              <button type="button" className="btn" data-testid="sh-edit" onClick={onTrim}>
                <Icon name="scissors" /> {t("ce.edit_btn")}
              </button>
            )}
            {onShare && (
              <button type="button" className="btn" data-testid="ces-share" onClick={onShare}>
                <Icon name="upload" /> {t("ces.share_this")}
              </button>
            )}
            {onManual && (
              <button type="button" className="btn btn-ghost" data-testid="sh-manual" onClick={onManual}>
                <Icon name="download" /> {t("share.manual")}
              </button>
            )}
          </section>
        </div>
      </div>
    </Modal>
  );
}
