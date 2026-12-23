import { StoryBox } from "./StoryBox";
// 1.2.109 watch and change the long video: the finished file plays (exactly what goes up), every cut can be looked
// at in the recording and brought back, any part can be taken out, the texts and the cover can be changed. A change
// makes only the changed pieces again, in the background; until then the sheet says so (never an old cut as the new one).
import { useEffect, useMemo, useRef, useState } from "react";
import { fullApi, urls, type FullDraft } from "../api";
import { fmtTime } from "../format";
import { useI18n } from "../i18n";
import { CUT_KINDS, isOut, longApi, toOut, toSource, type CutKind, type LongView } from "../long";
import { shareChanged } from "../share";
import { useToast } from "../toast";
import { Icon } from "./Icons";
import { Strip, useLongStatus, useSpell } from "./LongVideo";
import { localInput } from "./PublishTools";
import { Modal, ProgressBar, Toggle } from "./ui";

type Run = (p: Promise<LongView>) => Promise<boolean>;

export function LongSheet({ pid, view: v, setView, onClose }: { pid: string; view: LongView; setView: (v: LongView) => void; onClose: () => void }) {
  const { t, num } = useI18n();
  const toast = useToast();
  const spell = useSpell();
  const status = useLongStatus(v);
  const video = useRef<HTMLVideoElement>(null);
  const plan = v.mode === "edited" ? v.plan : undefined;
  const out = isOut(v);
  const [busy, setBusy] = useState(false);
  const [cut, setCut] = useState<number | null>(null); // the cut being looked at (its start), in the recording itself
  const [from, setFrom] = useState<number | null>(null); // "take out from here" (recording time)
  const [at, setAt] = useState(0); // the playhead, recording time
  const looking = cut === null ? null : plan?.cuts.find((c) => c.a === cut) ?? null;
  const src = looking || v.mode === "raw" ? urls.source(pid) : v.file?.url ?? null;

  const run: Run = async (p) => {
    setBusy(true);
    try {
      setView(await p);
      return true;
    } catch (e) {
      const err = e as { message?: string; hint?: string };
      toast({ kind: "err", text: err.message ?? String(e), hint: err.hint });
      return false;
    } finally {
      setBusy(false);
    }
  };

  // a cut is looked at in the recording: two seconds before it, through it, one second after
  const want = useRef<number | null>(null);
  const seek = (sec: number) => {
    const el = video.current;
    if (!el) return;
    el.currentTime = Math.max(0, sec);
    el.play().catch(() => {});
  };
  const look = (a: number) => {
    setCut(a);
    if (looking) seek(a - 2);
    else want.current = Math.max(0, a - 2);
  };
  const onMeta = () => {
    if (want.current === null) return;
    seek(want.current);
    want.current = null;
  };
  const onTime = () => {
    const el = video.current;
    if (!el) return;
    if (looking && el.currentTime > looking.b + 1 && !el.paused) el.pause();
    setAt(looking || !plan ? el.currentTime : toSource(plan, el.currentTime));
  };
  const goOut = (sec: number) => {
    if (!looking) return seek(sec);
    want.current = sec;
    setCut(null);
  };
  const pickAt = (sec: number) => {
    if (!plan) return;
    const c = plan.cuts.find((x) => sec >= x.a && sec < x.b);
    if (c) return look(c.a);
    const o = toOut(plan, sec);
    if (o !== null) goOut(o);
  };

  const restore = async (c: { a: number; b: number }) => {
    if (await run(longApi.edit(pid, { do: "restore", a: c.a, b: c.b }))) setCut(null);
  };
  const takeOut = async () => {
    if (from === null) return setFrom(at);
    const [a, b] = [Math.min(from, at), Math.max(from, at)];
    if (b - a < 0.5) return toast({ kind: "info", text: t("long.range_short") });
    if (await run(longApi.edit(pid, { do: "cut", a, b }))) setFrom(null);
  };

  const sums = useMemo(() => {
    const m = new Map<CutKind, number>();
    for (const c of plan?.cuts ?? []) m.set(c.kind, (m.get(c.kind) ?? 0) + c.b - c.a);
    return CUT_KINDS.filter((k) => (m.get(k) ?? 0) >= 0.5).map((k) => [k, m.get(k)!] as const);
  }, [plan]);
  const pct = (x: number) => `${(100 * x) / Math.max(1, v.source_duration)}%`;

  const saver = useRef<() => Promise<void>>(async () => {});
  const close = () => {
    saver.current().finally(() => {
      shareChanged();
      onClose();
    });
  };

  return (
    <Modal title={t("long.title")} onClose={close} wide>
      <div className="lvs" data-testid="long-sheet">
        <div className="lvs-media">
          {src ? (
            <video
              key={src}
              ref={video}
              src={src}
              controls
              playsInline
              preload="metadata"
              poster={looking ? undefined : v.texts?.cover ?? undefined}
              aria-label={looking ? t(`long.k_${looking.kind}`) : t("long.title")}
              data-testid="lvs-video"
              data-what={looking ? "cut" : "final"}
              onLoadedMetadata={onMeta}
              onTimeUpdate={onTime}
            />
          ) : (
            <div className="lvs-wait">
              <img src={v.texts?.cover ?? urls.thumb(pid)} alt="" />
              <span>{status.text}</span>
              {status.progress !== undefined && <ProgressBar value={status.progress} label={status.text} />}
            </div>
          )}
        </div>

        {plan && (
          <section className="lvs-sec" aria-labelledby="lvs-cuts-h">
            <h3 className="lvs-h" id="lvs-cuts-h">
              {t("long.kept_cut", { to: spell(plan.duration), from: spell(v.source_duration) })}
            </h3>
            <Strip plan={plan} total={v.source_duration} onPick={pickAt}>
              {from !== null && <span className="lv-range" style={{ left: pct(Math.min(from, at)), width: pct(Math.abs(at - from)) }} />}
              <span className="lv-head" style={{ left: pct(at) }} />
            </Strip>
            <ul className="lv-legend">
              <li>
                <span className="lv-dot lv-kept" aria-hidden="true" /> {t("long.k_kept")} <span className="mono">{fmtTime(plan.duration)}</span>
              </li>
              {sums.map(([k, s]) => (
                <li key={k}>
                  <span className={`lv-dot lv-${k}`} aria-hidden="true" /> {t(`long.k_${k}`)} <span className="mono">{fmtTime(s)}</span>
                </li>
              ))}
            </ul>

            {looking ? (
              <div className="lvs-tools" data-testid="lvs-look">
                <span>
                  {t(`long.k_${looking.kind}`)}{" "}
                  <span className="mono" dir="ltr">
                    {fmtTime(looking.a)}–{fmtTime(looking.b)}
                  </span>
                </span>
                <span className="lvs-gap" />
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setCut(null)}>
                  {t("long.back")}
                </button>
                {!out && (
                  <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => restore(looking)} data-testid="lvs-restore">
                    <Icon name="refresh" size={14} /> {t("long.restore")}
                  </button>
                )}
              </div>
            ) : (
              !out && (
                <div className="lvs-tools">
                  <button type="button" className="btn btn-sm" disabled={busy || !src} onClick={takeOut} data-testid="lvs-take">
                    <Icon name="scissors" size={14} /> {from === null ? t("long.take_from") : t("long.take_to")}
                  </button>
                  {from !== null && (
                    <button type="button" className="btn btn-sm btn-ghost" onClick={() => setFrom(null)}>
                      {t("common.cancel")}
                    </button>
                  )}
                  <span className="lvs-gap" />
                  {plan.edits > 0 && (
                    <>
                      <button type="button" className="btn btn-sm btn-ghost" disabled={busy} data-testid="lvs-undo" onClick={() => run(longApi.edit(pid, { do: "undo" }))}>
                        {t("share.undo")}
                      </button>
                      <button type="button" className="btn btn-sm btn-ghost" disabled={busy} onClick={() => run(longApi.edit(pid, { do: "reset" }))}>
                        {t("long.reset")}
                      </button>
                    </>
                  )}
                </div>
              )
            )}

            <details className="lvs-list">
              <summary>{t("long.cut_list", { n: num(plan.cuts.length) })}</summary>
              <ul>
                {plan.cuts.map((c) => (
                  <li key={c.a}>
                    <button type="button" className="lvs-row" aria-pressed={cut === c.a} onClick={() => look(c.a)}>
                      <span className={`lv-dot lv-${c.kind}`} aria-hidden="true" />
                      <span className="mono" dir="ltr">
                        {fmtTime(c.a)}–{fmtTime(c.b)}
                      </span>
                      <span>{t(`long.k_${c.kind}`)}</span>
                    </button>
                    {!out && (
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        disabled={busy}
                        aria-label={`${t("long.restore")} ${fmtTime(c.a)}–${fmtTime(c.b)}`}
                        onClick={() => restore(c)}
                      >
                        <Icon name="refresh" size={14} />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </details>

            {plan.can_open && (
              <div className="toggle-line lv-switch">
                <span>
                  <b>{t("long.cold_open")}</b>
                  <span className="muted ez-hint">{t("long.cold_open_hint")}</span>
                </span>
                <Toggle
                  checked={plan.cold_open}
                  disabled={busy || out}
                  label={t("long.cold_open")}
                  onChange={(on) => run(longApi.edit(pid, { cold_open: on }))}
                />
              </div>
            )}
          </section>
        )}

        {!!v.chapters?.length && plan && (
          <section className="lvs-sec" aria-labelledby="lvs-chap-h">
            <h3 className="lvs-h" id="lvs-chap-h">
              {t("long.chapters")}
            </h3>
            {!out && <p className="muted ez-hint">{t("long.ch_hint")}</p>}
            <ol className="lvs-chapters">
              {v.chapters.map((c) => (
                <li key={c.t}>
                  <button
                    type="button"
                    className="lvs-row lvs-at"
                    onClick={() => goOut(c.t)}
                    disabled={!v.file}
                    aria-label={`${fmtTime(c.t)} ${c.label}`}
                  >
                    <span className="mono">{fmtTime(c.t)}</span> {out && <span dir="auto">{c.label}</span>}
                  </button>
                  {!out && (
                    <ChapterName
                      at={fmtTime(c.t)}
                      name={c.label}
                      disabled={v.job?.stage === "long_chapters"}
                      onSave={(label) => run(longApi.chapter(pid, c.t, label))}
                    />
                  )}
                </li>
              ))}
            </ol>
            {!out && (
              <button
                type="button"
                className="btn btn-sm lvs-rewrite"
                disabled={busy || !!v.job}
                onClick={() => run(longApi.rewriteChapters(pid))}
                data-testid="lvs-rewrite"
              >
                <Icon name="refresh" size={14} /> {v.job?.stage === "long_chapters" ? t("long.ch_writing") : t("long.ch_rewrite")}
              </button>
            )}
          </section>
        )}

        {v.texts && !out && <Texts pid={pid} v={v} saver={saver} setView={setView} frame={src && !looking ? () => video.current?.currentTime ?? 0 : null} run={run} busy={busy} />}
      </div>
    </Modal>
  );
}

/** A chapter's name: saved when you leave the field or press Enter, an empty one keeps the old name. */
function ChapterName({ at, name, disabled, onSave }: { at: string; name: string; disabled: boolean; onSave: (name: string) => Promise<boolean> }) {
  const { t } = useI18n();
  const [text, setText] = useState(name);
  useEffect(() => setText(name), [name]);
  const save = async () => {
    const next = text.trim().replace(/\s+/g, " ");
    if (!next || next === name) return setText(name);
    if (!(await onSave(next))) setText(name);
  };
  return (
    <input
      className="input"
      dir="auto"
      maxLength={60}
      value={text}
      disabled={disabled}
      aria-label={t("long.ch_name", { time: at })}
      data-testid="lvs-chapter"
      onChange={(e) => setText(e.target.value)}
      onBlur={save}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
      }}
    />
  );
}

/** Title, description, when it goes public, the cover. Saved when you leave a field or close the sheet. */
function Texts({
  pid,
  v,
  saver,
  setView,
  frame,
  run,
  busy,
}: {
  pid: string;
  v: LongView;
  saver: { current: () => Promise<void> };
  setView: (v: LongView) => void;
  frame: (() => number) | null;
  run: Run;
  busy: boolean;
}) {
  const { t, num } = useI18n();
  const toast = useToast();
  const x = v.texts!;
  const was = useMemo(
    () => ({ title: x.title, description: x.description, when: v.upload.publish_at ? localInput(new Date(v.upload.publish_at)) : "" }),
    [x.title, x.description, v.upload.publish_at],
  );
  const [d, setD] = useState(was);
  const [words, setWords] = useState(x.cover_text);
  useEffect(() => setD(was), [was]);
  useEffect(() => setWords(x.cover_text), [x.cover_text]);

  const save = async (next = d) => {
    const ch: Partial<FullDraft> = {};
    if (next.title.trim() && next.title !== was.title) ch.title = next.title;
    if (next.description !== was.description) ch.description = next.description;
    if (next.when && next.when !== was.when) ch.publish_at = new Date(next.when).toISOString();
    if (!Object.keys(ch).length) return;
    try {
      await fullApi.save(pid, ch);
      setView(await longApi.view(pid));
    } catch (e) {
      const err = e as { message?: string; hint?: string };
      toast({ kind: "err", text: err.message ?? String(e), hint: err.hint });
      setD(was);
    }
  };
  saver.current = () => save();

  return (
    <section className="lvs-sec" aria-labelledby="lvs-texts-h">
      <h3 className="lvs-h" id="lvs-texts-h">
        {t("long.texts")}
      </h3>
      <StoryBox pid={pid} />
      <label className="field">
        <span className="field-label">
          {t("full.f_title")} <span className="muted mono">{num(d.title.length)}/100</span>
        </span>
        <input
          className="input"
          dir="auto"
          maxLength={100}
          value={d.title}
          data-testid="lvs-title"
          onChange={(e) => setD({ ...d, title: e.target.value })}
          onBlur={() => save()}
        />
      </label>
      {x.titles.length > 1 && (
        <div className="full-alts">
          {x.titles.slice(0, 4).map((s) => (
            <button
              key={s}
              type="button"
              className="full-alt"
              aria-pressed={s === d.title}
              dir="auto"
              onClick={() => {
                setD({ ...d, title: s });
                save({ ...d, title: s });
              }}
            >
              {s}
            </button>
          ))}
        </div>
      )}
      <label className="field">
        <span className="field-label">{t("full.f_description")}</span>
        <textarea className="textarea" dir="auto" rows={8} value={d.description} onChange={(e) => setD({ ...d, description: e.target.value })} onBlur={() => save()} />
      </label>
      <label className="field lvs-when">
        <span className="field-label">{t("long.public_at")}</span>
        <input className="input" type="datetime-local" value={d.when} onChange={(e) => setD({ ...d, when: e.target.value })} onBlur={() => save()} />
      </label>
      <div className="lvs-cover">
        {x.cover && <img src={x.cover} alt={t("full.thumb_alt")} data-testid="lvs-cover" />}
        <div>
          <label className="field">
            <span className="field-label">{t("long.cover_text")}</span>
            <input
              className="input"
              dir="auto"
              maxLength={60}
              value={words}
              onChange={(e) => setWords(e.target.value)}
              onBlur={() => words !== x.cover_text && run(longApi.cover(pid, { text: words }))}
            />
          </label>
          <button type="button" className="btn btn-sm" disabled={busy || !frame} onClick={() => frame && run(longApi.cover(pid, { t: frame() }))}>
            <Icon name="image" size={14} /> {t("long.use_frame")}
          </button>
        </div>
      </div>
    </section>
  );
}
