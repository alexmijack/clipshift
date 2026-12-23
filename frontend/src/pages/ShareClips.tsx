// 1.2.66 "Share clips" board, 1.2.68 "share now" (the same board in Easy and Pro mode), 1.2.79 the calm
// share sheet (components/ShareSheet.tsx): every clip in one big grid -> pick -> Share opens ONE screen
// (preview, title, platform tiles, one button, 10 s Undo) for one clip or many. Everything goes now,
// up to what YouTube really allows today; for more, a choice: by hand now, or tomorrow / a day you
// pick. Every card can also be uploaded by hand. Already-shared warning, video language and
// "Free up space" live on the same screen.
import { EmptyScreen } from "../components/Welcome";
import { plainError } from "../plainerror";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, easyApi, urls } from "../api";
import { fmtTime } from "../format";
import { useI18n } from "../i18n";
import { TARGET_NAME, type Target } from "../multipost";
import { href } from "../router";
import { gb, shareApi, shareChanged, whenText, type Batch, type ShareBoard, type ShareCard, type ShareKind } from "../share";
import { useToast } from "../toast";
import { useMeta } from "../meta";
import { Icon } from "../components/Icons";
import { TikTokLine } from "../components/OwnKeys";
import { PlatformIcon } from "../components/PlatformIcons";
import { Modal, ProgressBar } from "../components/ui";
import { ShareSheet } from "../components/ShareSheet";
import { ClipEditor } from "../components/ClipEditor";
import "../clipedit.css";
import { ManualUpload } from "../components/ManualUpload";
import { assistApi, assistKey, type AssistAction } from "../assist";
import { AlreadyShared } from "../components/SharedBefore";
import { ClipEditSheet } from "../components/ClipEditSheet";
import { BleepSwitch } from "../components/BleepSwitch";
import SwipeDeck from "../components/SwipeDeck";
import { ChangeTitlesButton } from "../components/TitleOptions";
import LiveClip from "../components/LiveClip";
import { ScoreBadge } from "../components/ScoreWhy";
import { deckApi } from "../share";
import { viewTransition } from "../vt";
import { LongCard, useShareLong } from "../components/LongVideo";
import { useLong } from "../long";

type Filter = "all" | "not_shared" | "shared";
const ORDER: Target[] = ["youtube", "reels", "facebook", "tiktok"];
const UNDO_MS = 8000;

/** Cards that count as "shared" for the filter and the dimming: out on at least one platform. */
const isShared = (c: ShareCard) => c.status.shared.length > 0;
/** 1.2.102: a clip that can be ticked (not out anywhere, nothing planned or on its way) */
const tickable = (c: ShareCard) => c.status.kind === "not_shared";

export default function ShareClips({ id }: { id: string }) {
  const { t } = useI18n();
  return (
    <main className="page share-page">
      <a className="crumbs" href={href.project(id)}>
        <Icon name="chevron-left" className="icon flip-rtl" />
        <span>{t("share.back_project")}</span>
      </a>
      <ShareBoardView id={id} />
    </main>
  );
}

/** The board itself: the Share page (Pro) and the Easy project page both show this.
 * 1.2.102: the best clips come ticked (server: share.mark_checked), you untick what you don't want, Share
 * sends the ticked ones (nothing ticked: Share is off). A tick is stored at once (deck.json, the same
 * place as Quick pick's picks), so it survives a reload. The card shows only preview, score, title,
 * tick box and Edit; everything else about a clip is in the Edit sheet. */
export function ShareBoardView({
  id,
  easy = false,
  onMissing,
}: {
  id: string;
  easy?: boolean;
  onMissing?: () => void;
  /** 1.2.90 (gone in 1.2.102: Quick pick is in the board's "More" menu) */
  offer?: boolean;
}) {
  const { t, num } = useI18n();
  const toast = useToast();
  const [board, setBoard] = useState<ShareBoard | null>(null);
  const [missing, setMissing] = useState(false);
  const [filter, setFilter] = useState<Filter>("all");
  // 1.2.102: a tick waiting for the server (shown at once; the board takes over once it knows about it)
  const [over, setOver] = useState<Record<string, boolean>>({});
  // 1.2.112: answers can arrive out of order (a slow PC). Every board request and every stored tick gets the next
  // number: an answer older than the one shown is thrown away, and a tick stays until an answer asked for AFTER it
  // was stored is here. Before, a late answer undid the ticks and the next click on "Select none" selected all.
  const seq = useRef(0);
  const shownSeq = useRef(0);
  const storedSeq = useRef<Record<string, number>>({}); // cid -> number of its last tick (Infinity: not stored yet)
  const [sheet, setSheet] = useState<string[] | null>(null);
  const [every, setEvery] = useState(false); // 1.2.116: the sheet was opened by "Share everywhere"
  const [card, setCard] = useState<string | null>(null); // the Edit sheet
  const [manual, setManual] = useState<{ cid: string; title: string; platform: Target } | null>(null);
  const [freeOpen, setFreeOpen] = useState(false);
  // 1.2.82: the trim timeline: a clip id, or "" = make a new clip from the full video
  const [editing, setEditing] = useState<string | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [swiping, setSwiping] = useState(false);
  const [pending, setPending] = useState<Record<string, number>>({}); // cid -> undo timer
  const pendingRef = useRef(pending);
  pendingRef.current = pending;

  // 1.2.109: the long video has its own card and tick, and goes with the same Share button
  const { view: long, setView: setLong } = useLong(id);
  const shareLong = useShareLong(id, setLong);

  const load = useCallback(() => {
    const my = ++seq.current;
    shareApi
      .board(id)
      .then((b) => {
        if (my < shownSeq.current) return; // a newer answer is already shown
        shownSeq.current = my;
        setBoard(b);
        setOver((o) => {
          const left = Object.fromEntries(Object.entries(o).filter(([cid]) => (storedSeq.current[cid] ?? 0) > my));
          return Object.keys(left).length === Object.keys(o).length ? o : left;
        });
      })
      .catch((e) => {
        if (e instanceof ApiError && e.status === 404) {
          setMissing(true);
          onMissing?.();
        }
      });
  }, [id, onMissing]);
  useEffect(() => load(), [load]);
  useEffect(() => {
    window.addEventListener("sc-share-changed", load);
    return () => window.removeEventListener("sc-share-changed", load);
  }, [load]);

  const moving =
    !!board &&
    (board.batch?.state === "running" ||
      board.clips.some((c) => c.status.kind === "working" || c.status.waits.length > 0));
  useEffect(() => {
    const iv = window.setInterval(() => document.visibilityState === "visible" && load(), moving ? 2000 : 15000);
    return () => window.clearInterval(iv);
  }, [load, moving]);

  // unschedule waits UNDO_MS with Undo; leaving the page sends it at once
  const commitUnschedule = useCallback(
    (cids: string[]) => {
      shareApi
        .unschedule(id, cids)
        .then((r) => {
          if (r.errors.length) toast({ kind: "err", text: r.errors[0].message });
          shareChanged();
          load();
        })
        .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
    },
    [id, load, toast],
  );
  useEffect(
    () => () => {
      const left = Object.keys(pendingRef.current);
      for (const tm of Object.values(pendingRef.current)) window.clearTimeout(tm);
      if (left.length) shareApi.unschedule(id, left).then(shareChanged).catch(() => {});
    },
    [id],
  );
  const unschedule = (cids: string[]) => {
    const tm = window.setTimeout(() => {
      setPending((p) => {
        const n = { ...p };
        for (const c of cids) delete n[c];
        return n;
      });
      commitUnschedule(cids);
    }, UNDO_MS);
    setPending((p) => ({ ...p, ...Object.fromEntries(cids.map((c) => [c, tm])) }));
    toast({
      kind: "info",
      text: t("share.unscheduled", { n: cids.length }),
      hint: t("share.undo_hint"),
      ms: UNDO_MS,
      action: {
        label: t("share.undo"),
        run: () => {
          window.clearTimeout(tm);
          setPending((p) => {
            const n = { ...p };
            for (const c of cids) delete n[c];
            return n;
          });
        },
      },
    });
  };

  const retry = (cids: string[]) =>
    shareApi
      .retry(id, cids)
      .then((r) => {
        if (r.errors.length) toast({ kind: "err", text: r.errors[0].message, hint: r.errors[0].hint });
        else toast({ kind: "ok", text: t("share.retrying", { n: cids.length }) });
        load();
      })
      .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));

  const clips = useMemo(() => board?.clips ?? [], [board]);
  const counts = useMemo(
    () => ({
      all: clips.length,
      not_shared: clips.filter((c) => !isShared(c)).length,
      shared: clips.filter(isShared).length,
    }),
    [clips],
  );
  // 1.2.102: on the simple screen the clips you can still pick come first, the ones already out after them
  const shown = clips
    .filter((c) => (filter === "all" ? true : filter === "shared" ? isShared(c) : !isShared(c)))
    .map((c, i) => ({ c, i }))
    .sort((a, b) => (easy ? Number(!tickable(a.c)) - Number(!tickable(b.c)) : 0) || a.i - b.i)
    .map((x) => x.c);
  useEffect(() => {
    if (filter !== "all" && counts.shared === 0) setFilter("all"); // the filter shows only once something is out
  }, [filter, counts.shared]);
  // the ticks: the server's (high score / your tick / Quick pick), a click shows at once
  const isOn = (c: ShareCard) => tickable(c) && (over[c.id] ?? !!c.checked);
  const sel = clips.filter(isOn).map((c) => c.id);
  const longOn = !!long?.possible && long.mode !== "off" && long.connected && long.picked && !long.upload.share;
  const nShare = sel.length + (longOn ? 1 : 0);
  const open = clips.filter(tickable);
  // 1.2.90 Quick pick: the clips not shared anywhere yet
  const deckCount = open.length;
  const openDeck = () => {
    setPlaying(null);
    setSwiping(true);
  };
  // one tick request after the other: "Select all" then at once "Select none" must reach the server in that order
  const tickQueue = useRef<Promise<unknown>>(Promise.resolve());
  const tickNo = useRef(0);
  const lastTick = useRef<Record<string, number>>({});
  const setTicks = (cids: string[], on: boolean) => {
    if (!cids.length) return;
    setOver((o) => ({ ...o, ...Object.fromEntries(cids.map((c) => [c, on])) }));
    const mine = ++tickNo.current;
    for (const c of cids) {
      lastTick.current[c] = mine;
      storedSeq.current[c] = Infinity;
    }
    // a newer click on the same clip keeps waiting for its own answer
    const settle = () => {
      const at = ++seq.current;
      const done = cids.filter((c) => lastTick.current[c] === mine);
      for (const c of done) storedSeq.current[c] = at;
      return done;
    };
    tickQueue.current = tickQueue.current
      .then(() => deckApi.check(id, cids, on))
      .then(() => {
        settle();
        load();
      })
      .catch((e) => {
        const done = settle();
        setOver((o) => Object.fromEntries(Object.entries(o).filter(([c]) => !done.includes(c))));
        toast({ kind: "err", text: e.message, hint: e.hint });
      });
  };
  const toggle = (c: ShareCard) => setTicks([c.id], !isOn(c));
  // 1.2.122 "Bleeps on / off" for the ticked clips: each one's own choice, only the changed ones are made again
  const bleepMany = (on: boolean) => {
    easyApi
      .bleepMany(id, sel, on)
      .then((r) => {
        toast({
          kind: "info",
          text: r.changed.length ? t("bleep.bulk_done", { n: num(r.changed.length) }) : t("bleep.bulk_none"),
          hint: r.shared.length ? t("bleep.shared_note") : !on && r.changed.length ? t("bleep.off_note") : undefined,
        });
        shareChanged();
        load();
      })
      .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
  };
  const allOn = open.length > 0 && open.every(isOn);

  // keyboard: Esc clears the selection, Ctrl+A picks every clip shown
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (sheet || manual || swiping || card || editing !== null || document.querySelector('[aria-modal="true"]')) return;
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable || el.tagName === "SELECT")) {
        if (!(el.tagName === "INPUT" && (el as HTMLInputElement).type === "checkbox")) return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
        e.preventDefault();
        setTicks(shown.filter((c) => tickable(c) && !isOn(c)).map((c) => c.id), true);
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

  if (missing) {
    return (
      <div className="empty">
        <h1 className="display">{t("project.not_found")}</h1>
        <a className="btn" href={href.library}>
          {t("nav.library")}
        </a>
      </div>
    );
  }
  if (!board) {
    return (
      <div className="empty">
        <span className="spinner" />
      </div>
    );
  }

  const batch = board.batch && !board.batch.dismissed ? board.batch : null;
  const firstUsable = ORDER.find((p) => board.platforms[p].usable) ?? "youtube";
  // 1.2.112: the card's picture grows into the player of the Edit sheet, and back into the card
  const media = (cid: string) => document.querySelector(`.sh-card[data-clip="${CSS.escape(cid)}"] .sh-media`);
  const player = () => document.querySelector(".ces-media > :first-child");
  const openCard = (cid: string) => viewTransition("open", () => (setPlaying(null), setCard(cid)), { from: media(cid), to: player });
  const closeCard = () => viewTransition("close", () => setCard(null), card ? { from: player(), to: () => media(card) } : undefined);
  const editCard = card ? clips.find((c) => c.id === card) ?? null : null;
  const canCut = board.kind !== "slideshow";

  return (
    <div className={`share-board${easy ? " is-easy" : ""}`}>
      <div className="share-head">
        <div style={{ minWidth: 0 }}>
          <h1 className="display" dir="auto">
            {easy ? board.title : t("share.title")}
          </h1>
          <p className="muted share-lede" data-testid="share-picked" aria-live="polite">
            {open.length === 0
              ? t("ss.board_lede")
              : sel.length
                ? t("pick.n_of_m", { n: num(sel.length), m: num(open.length) })
                : longOn
                  ? t("long.only")
                  : t("pick.none")}
          </p>
        </div>
        {/* 1.2.116: one press, every platform, no question; the button next to it opens the share screen first */}
        <button type="button" className="btn btn-primary btn-lg share-everywhere" onClick={() => (setEvery(true), setSheet(sel))} disabled={!sel.length} data-testid="share-everywhere">
          <Icon name="upload" /> {t("ev.btn")}
        </button>
        <button
          type="button"
          className="btn btn-lg share-go"
          onClick={() => (setEvery(false), sel.length ? setSheet(sel) : shareLong())}
          disabled={!nShare}
          data-testid="share-go"
        >
          {nShare ? t("share.share_selected", { n: num(nShare) }) : t("share.share")}
        </button>
      </div>

      {board.platforms.tiktok.service && sel.length > 0 && <TikTokLine className="share-tiktok" />}
      {board.history?.before && <AlreadyShared h={board.history.before} />}
      {batch && <BatchPanel pid={id} batch={batch} clips={clips} onChanged={load} onUnschedule={unschedule} />}

      <div className="share-toolbar">
        {open.length > 0 && (
          <button
            type="button"
            className="btn btn-ghost"
            data-testid="share-select-all"
            data-all={allOn ? "1" : "0"}
            onClick={() => setTicks(open.filter((c) => isOn(c) === allOn).map((c) => c.id), !allOn)}
          >
            <Icon name={allOn ? "x" : "check"} /> {allOn ? t("pick.none_btn") : t("share.select_all")}
          </button>
        )}
        {counts.shared > 0 && (
          <div className="share-tabs" role="group" aria-label={t("share.filter")}>
            {(["all", "not_shared", "shared"] as Filter[]).map((f) => (
              <button key={f} type="button" aria-pressed={filter === f} onClick={() => viewTransition("tab", () => setFilter(f))} data-testid={`share-filter-${f}`}>
                {t(`share.filter_${f}`)} <span className="share-count mono">{num(counts[f])}</span>
              </button>
            ))}
          </div>
        )}
        <span className="share-toolbar-gap" />
        <BoardMenu
          onQuickPick={deckCount > 0 ? openDeck : null}
          onNewClip={canCut ? () => setEditing("") : null}
          quickN={deckCount}
          onBleeps={canCut && sel.length > 0 ? bleepMany : null}
        />
      </div>

      {!clips.length ? (
        <EmptyScreen title={t("share.no_clips")} body={t("empty.no_clips_do")} label={t("easy.new_video")} to={href.library} />
      ) : shown.length === 0 ? (
        <div className="empty share-empty">
          <Icon name="film" size={28} />
          <p style={{ margin: 0 }}>{t("share.none_here")}</p>
        </div>
      ) : (
        <ul className="share-grid" aria-label={t("share.title")}>
          {shown.map((c) => (
            <Tile
              key={c.id}
              pid={id}
              c={c}
              selected={isOn(c)}
              onSelect={tickable(c) ? () => toggle(c) : null}
              playing={playing === c.id}
              onPlay={(on) => setPlaying((p) => (on ? c.id : p === c.id ? null : p))}
              pending={c.id in pending}
              onEdit={() => openCard(c.id)}
              onRetry={() => retry([c.id])}
              onUnschedule={() => unschedule([c.id])}
              onScoreChanged={load}
              bleepOk={canCut}
            />
          ))}
        </ul>
      )}

      {/* under the clips: its height changes while it is made, and nothing above it may move (ticks, Select all) */}
      {long && <LongCard pid={id} view={long} setView={setLong} />}

      <FreeSpacePanel board={board} onOpen={() => setFreeOpen(true)} />

      {sheet && (
        <ShareSheet
          pid={id}
          clipIds={sheet}
          everywhere={every}
          long={longOn && sheet.length === sel.length && sheet.every((c) => sel.includes(c)) ? long : null}
          onClose={() => {
            setSheet(null);
            load();
          }}
          onChanged={load}
        />
      )}
      {manual && (
        <ManualUpload
          pid={id}
          cid={manual.cid}
          title={manual.title}
          platform={manual.platform}
          onClose={() => {
            setManual(null);
            load();
          }}
        />
      )}
      {swiping && (
        <SwipeDeck
          pid={id}
          onClose={() => {
            setSwiping(false);
            load();
          }}
          onShare={(cids) => {
            setSwiping(false);
            setSheet(cids);
          }}
        />
      )}
      {editCard && (
        <ClipEditSheet
          pid={id}
          card={editCard}
          onClose={closeCard}
          onTrim={board.has_source && canCut ? () => (setCard(null), setEditing(editCard.id)) : null}
          onShare={editCard.video.kind !== "none" && editCard.status.kind !== "working" ? () => (setCard(null), setSheet([editCard.id])) : null}
          onManual={editCard.video.kind !== "none" ? () => (setCard(null), setManual({ cid: editCard.id, title: editCard.title, platform: firstUsable })) : null}
          onChanged={load}
        />
      )}
      {freeOpen && <FreeSpaceDialog pid={id} onClose={() => setFreeOpen(false)} onDone={load} />}
      {editing !== null && <ClipEditor pid={id} cid={editing || null} onClose={() => setEditing(null)} onDone={load} onShare={(cid) => setSheet([cid])} />}
    </div>
  );
}

// ---------------------------------------------------------------- free up space

function FreeSpacePanel({ board, onOpen }: { board: ShareBoard; onOpen: () => void }) {
  const { t, num } = useI18n();
  const s = board.space;
  if (s.bytes <= 0 && !s.freed_at) return null;
  if (s.bytes <= 0)
    return (
      <p className="muted share-freed">
        <Icon name="check" size={14} /> {t("space.freed_note", { size: gb(s.freed_bytes ?? 0, num) })}
      </p>
    );
  return (
    <section className={`share-space${s.all_shared ? " is-ready" : ""}`} aria-label={t("space.title")}>
      <div style={{ flex: 1, minWidth: 0 }}>
        <h2 className="share-space-title">{s.all_shared ? t("space.all_shared") : t("space.title")}</h2>
        <p className="muted" style={{ margin: 0 }}>
          {t("space.body", { size: gb(s.bytes, num) })}
        </p>
      </div>
      <button type="button" className={`btn${s.all_shared ? " btn-primary" : ""}`} onClick={onOpen}>
        <Icon name="trash" /> {t("space.button", { size: gb(s.bytes, num) })}
      </button>
    </section>
  );
}

function FreeSpaceDialog({ pid, onClose, onDone }: { pid: string; onClose: () => void; onDone: () => void }) {
  const { t, num } = useI18n();
  const toast = useToast();
  const meta = useMeta();
  const [s, setS] = useState<ShareBoard["space"] | null>(null);
  const [orig, setOrig] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    shareApi.space(pid).then(setS).catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }));
  }, [pid, toast]);
  const total = s ? s.bytes + (orig && s.original ? s.original.bytes : 0) : 0;
  const go = () => {
    setBusy(true);
    shareApi
      .freeSpace(pid, orig)
      .then((r) => {
        toast({ kind: "ok", text: t("space.done", { size: gb(r.freed, num) }) });
        onDone();
        onClose();
      })
      .catch((e) => toast({ kind: "err", text: e.message, hint: e.hint }))
      .finally(() => setBusy(false));
  };
  return (
    <Modal
      title={t("space.confirm_title")}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            {t("common.cancel")}
          </button>
          <span style={{ flex: 1 }} />
          <button type="button" className="btn btn-danger" onClick={go} disabled={!s || busy || s.waiting.length > 0 || total <= 0}>
            {busy ? <span className="spinner" /> : <Icon name="trash" />} {t("space.confirm", { size: gb(total, num) })}
          </button>
        </>
      }
    >
      {!s ? (
        <span className="spinner" />
      ) : (
        <>
          <p style={{ marginTop: 0 }}>{t("space.confirm_body", { size: gb(total, num) })}</p>
          <ul className="space-list">
            {s.source_bytes > 0 && <li>{t("space.part_source", { size: gb(s.source_bytes, num) })}</li>}
            {s.render_bytes > 0 && <li>{t("space.part_render", { size: gb(s.render_bytes, num) })}</li>}
          </ul>
          {s.original && meta?.is_local && (
            <label className="share-consent">
              <input type="checkbox" checked={orig} onChange={(e) => setOrig(e.target.checked)} />
              <span>
                {t("space.original", { size: gb(s.original.bytes, num) })}
                <span className="field-hint mono" style={{ display: "block", wordBreak: "break-all" }}>
                  {s.original.path}
                </span>
              </span>
            </label>
          )}
          <p className="field-hint">{t("space.keeps")}</p>
          {!s.all_shared && <p className="field-hint warn-text">{t("space.not_all", { n: num(s.clips - s.shared) })}</p>}
          {s.waiting.length > 0 && (
            <div className="notice notice-warn" role="alert">
              <Icon name="alert" />
              <div>{t("space.waiting", { n: num(s.waiting.length) })}</div>
            </div>
          )}
        </>
      )}
    </Modal>
  );
}

// ---------------------------------------------------------------- one card

const KIND_ICON: Record<ShareKind, string> = {
  not_shared: "upload",
  scheduled: "calendar",
  working: "refresh",
  shared: "check",
  failed: "alert",
};

function Tile({
  pid,
  c,
  selected,
  onSelect,
  playing,
  onPlay,
  pending,
  onEdit,
  onRetry,
  onUnschedule,
  onScoreChanged,
  bleepOk,
}: {
  pid: string;
  c: ShareCard;
  selected: boolean;
  /** null: the clip can't be ticked (out already, planned, on its way) */
  onSelect: (() => void) | null;
  playing: boolean;
  onPlay: (on: boolean) => void;
  pending: boolean;
  onEdit: () => void;
  onRetry: () => void;
  onUnschedule: () => void;
  onScoreChanged: () => void;
  /** 1.2.122: "Bleep swears" on the card (never on a video from photos) */
  bleepOk?: boolean;
}) {
  const { t, lang, num } = useI18n();
  const vid = useRef<HTMLVideoElement>(null);
  const hover = useRef<number | null>(null);
  const [sound, setSound] = useState(false);
  const s = c.status;
  const kind: ShareKind = pending ? "not_shared" : s.kind;
  const shared = isShared(c);
  const hasVideo = c.video.kind !== "none";
  // 1.2.93: a clip without a video plays as the live preview (LiveClip), never the raw wide video
  const live = c.video.kind === "source";
  const src = c.video.kind === "clip" ? urls.clip(pid, c.id, c.video.stamp) : "";
  const titleId = `sh-t-${c.id}`;
  // 1.2.70: "Did you post it? Yes / No" right on the card
  const onAssist = (id: string, a: AssistAction) => assistApi.act(id, a).then(() => shareChanged()).catch(() => {});

  useEffect(() => {
    const v = vid.current;
    if (!v) return;
    if (playing) {
      v.muted = !sound;
      v.play().catch(() => {});
    } else {
      v.pause();
    }
  }, [playing, sound, c.start, c.end, c.video.kind]);

  const enter = () => {
    if (!hasVideo || window.matchMedia("(hover: none)").matches) return;
    hover.current = window.setTimeout(() => onPlay(true), 350);
  };
  const leave = () => {
    if (hover.current) window.clearTimeout(hover.current);
    if (!sound) onPlay(false);
  };

  let label: string;
  if (kind === "shared") label = t("share.kind_shared");
  else if (kind === "scheduled")
    label = s.next_at
      ? t("share.kind_scheduled_at", { when: whenText(s.next_at, lang) })
      : s.planned.some((x) => x.by_hand)
        ? t("share.kind_by_hand")
        : t("share.kind_scheduled");
  else if (kind === "working") label = t("share.kind_working");
  else if (kind === "failed") label = t("share.kind_failed");
  else label = t("share.kind_not_shared");

  return (
    <li
      className={`sh-card kind-${kind}${selected ? " is-selected" : ""}${shared ? " is-shared" : ""}${onSelect && !selected ? " is-unticked" : ""}`}
      aria-labelledby={titleId}
      data-clip={c.id}
    >
      <div className="sh-media" onMouseEnter={enter} onMouseLeave={leave}>
        {playing && live ? (
          <LiveClip pid={pid} cid={c.id} start={c.start} end={c.end} playing muted={!sound} title={c.title} testid="sh-live" />
        ) : playing && hasVideo ? (
          <video
            ref={vid}
            src={src}
            className="sh-video"
            playsInline
            loop
            muted={!sound}
            preload="metadata"
            aria-label={c.title}
          />
        ) : hasVideo ? (
          // 1.2.82: the real first frame of the video that will be shared (not the wide game picture)
          <img className="sh-thumb" src={urls.clipPoster(pid, c.id, c.video.kind === "clip" ? c.video.stamp : `${c.start}-${c.end}`)} alt="" loading="lazy" decoding="async" />
        ) : (
          <div className="sh-thumb sh-nofile">
            <Icon name="film" size={26} />
            <span>{t("space.files_freed")}</span>
          </div>
        )}
        {onSelect && (
          <label className="sh-check">
            <input type="checkbox" checked={selected} onChange={onSelect} aria-label={t("share.select_clip", { title: c.title })} data-testid="sh-tick" />
            <span aria-hidden="true" />
          </label>
        )}
        {/* 1.2.85: made by hand: "Manual" (no score until "Score it"); 1.2.94: the badge opens "Why this score?" */}
        <ScoreBadge
          pid={pid}
          cid={c.id}
          score={c.viral_score}
          manual={c.manual}
          scored={c.scored}
          className={c.manual && !c.scored ? "sh-score sh-manual mono" : "sh-score mono"}
          testid={c.manual && !c.scored ? "sh-manual-badge" : "sh-score"}
          onChanged={onScoreChanged}
        />
        {hasVideo && (
          <button
            type="button"
            className="sh-play"
            onClick={() => {
              if (playing && sound) {
                setSound(false);
                onPlay(false);
              } else {
                setSound(true);
                onPlay(true);
              }
            }}
            aria-label={playing && sound ? t("share.pause") : t("share.play", { title: c.title })}
            aria-pressed={playing && sound}
          >
            <Icon name={playing && sound ? "pause" : "play"} size={22} />
          </button>
        )}
        <span className="sh-dur mono">{fmtTime(c.duration)}</span>
      </div>

      <div className="sh-body">
        <h2 className={`sh-title${c.title ? "" : " is-untitled"}`} id={titleId} dir="auto" title={c.title}>
          {c.title || t("mc.untitled", { from: fmtTime(c.start), to: fmtTime(c.end) })}
        </h2>
        {/* 1.2.102: "Not shared yet" said nothing new (the tick box says it); only a real state shows */}
        {kind !== "not_shared" && (
          <div className={`sh-badge badge-${kind}`}>
            <Icon name={KIND_ICON[kind]} size={13} />
            <span>{label}</span>
            {kind === "working" && s.progress != null && <span className="mono">{num(Math.round(s.progress * 100))}%</span>}
          </div>
        )}
        {(s.shared.length > 0 || s.planned.length > 0 || s.failed.length > 0 || s.busy.length > 0) && !pending && (
          <ul className="sh-plats" aria-label={t("share.where_now")}>
            {ORDER.map((p) => {
              const out = s.shared.find((x) => x.platform === p);
              const plan = s.planned.find((x) => x.platform === p);
              const bad = s.failed.find((x) => x.platform === p);
              const busyP = s.busy.includes(p);
              if (!out && !plan && !bad && !busyP) return null;
              const what = out
                ? t("share.p_out")
                : bad
                  ? t("share.p_failed")
                  : busyP
                    ? t("share.p_busy")
                    : plan?.at
                      ? whenText(plan.at, lang)
                      : t("share.p_by_hand");
              return (
                <li key={p} className={out ? "is-out" : bad ? "is-bad" : ""}>
                  <PlatformIcon p={p} size={15} />
                  {out?.url ? (
                    <a href={out.url} target="_blank" rel="noreferrer" title={t("share.open_post", { name: TARGET_NAME[p] })}>
                      {TARGET_NAME[p]} <Icon name="link" size={11} />
                    </a>
                  ) : (
                    <span>{TARGET_NAME[p]}</span>
                  )}
                  <span className="muted">{what}</span>
                </li>
              );
            })}
          </ul>
        )}
        {s.private.map((x) => (
          <div key={`pv-${x.platform}`} className="sh-private" role="note">
            <Icon name="lock" size={13} />
            <span>{t("share.private_note")}</span>
            {x.studio_url && (
              <a className="btn btn-sm" href={x.studio_url} target="_blank" rel="noreferrer">
                {t("notice.open_studio")}
              </a>
            )}
          </div>
        ))}
        {!pending &&
          s.waits.map((w) => (
            <p key={`w-${w.platform}`} className="sh-wait" dir="auto">
              <Icon name="clock" size={13} /> <b>{TARGET_NAME[w.platform]}:</b> {w.code === "queued" ? t("share.wait_queued") : w.message}
              {w.hint && <span className="muted"> {w.hint}</span>}
            </p>
          ))}
        {!pending &&
          (s.assist ?? []).map((a) => (
            <div key={`a-${a.platform}`} className={`sh-assist${a.state === "ready" ? " is-ready" : ""}`} dir="auto">
              <Icon name={a.state === "ready" ? "check" : a.state === "confirm" ? "bell" : a.state === "fallback" ? "copy" : "upload"} size={13} />{" "}
              <span>
                <b>{TARGET_NAME[a.platform]}:</b>{" "}
                {a.state === "fallback" && a.message
                  ? a.message
                  : t(assistKey(a, a.platform), { p: TARGET_NAME[a.platform], s: 0, pct: 0, browser: a.browser_name ?? "" })}
              </span>
              {a.state === "confirm" && (
                <span className="sh-assist-btns">
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => onAssist(a.id, "posted")}>
                    {t("assist.yes")}
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => onAssist(a.id, "not_posted")}>
                    {t("assist.no")}
                  </button>
                </span>
              )}
            </div>
          ))}
        {kind === "failed" &&
          s.failed.map((f) => (
            <p key={`f-${f.platform}`} className="sh-error" dir="auto">
              <b>{TARGET_NAME[f.platform]}:</b> {f.message}
              {f.hint && <span className="muted"> {f.hint}</span>}
            </p>
          ))}
        {kind === "working" && <ProgressBar value={s.progress} label={label} />}
        {bleepOk && hasVideo && (
          <BleepSwitch pid={pid} cid={c.id} on={c.bleep !== false} shared={shared} disabled={pending || kind === "working"} compact title={c.title} onChanged={onScoreChanged} />
        )}
        <div className="sh-actions">
          {kind === "failed" && (
            <button type="button" className="btn btn-primary" onClick={onRetry}>
              <Icon name="refresh" /> {t("share.retry")}
            </button>
          )}
          {kind === "scheduled" && (
            <button type="button" className="btn" onClick={onUnschedule}>
              <Icon name="x" /> {t("share.unschedule")}
            </button>
          )}
          {kind === "working" && (
            <button type="button" className="btn" onClick={onUnschedule} aria-describedby={titleId}>
              <Icon name="stop" /> {t("share.stop")}
            </button>
          )}
          {/* 1.2.102: one Edit (title options, slow-motion replay, score, lengthen / shorten, share this one) */}
          <button type="button" className="btn sh-edit-btn" onClick={onEdit} aria-describedby={titleId} data-testid="sh-edit-open">
            <Icon name="wand" /> {t("ces.edit")}
          </button>
          {/* 1.2.104: "Change titles" right on the card (3 new options, never one shown before) */}
          {(c.title_choice?.options.length ?? 0) >= 2 && !pending && (kind === "not_shared" || kind === "failed") && (
            <ChangeTitlesButton pid={pid} cid={c.id} onChanged={onScoreChanged} testid="sh-title-change" />
          )}
        </div>
      </div>
    </li>
  );
}

// ---------------------------------------------------------------- the board's "More" menu (1.2.102)

/** Quick pick and "Make a clip yourself": there when you want them, off the main screen. */
function BoardMenu({
  onQuickPick,
  onNewClip,
  quickN,
  onBleeps,
}: {
  onQuickPick: (() => void) | null;
  onNewClip: (() => void) | null;
  quickN: number;
  /** 1.2.122 "Bleeps on / off" for the ticked clips */
  onBleeps: ((on: boolean) => void) | null;
}) {
  const { t, num } = useI18n();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      setOpen(false);
      box.current?.querySelector<HTMLButtonElement>(".sh-more-btn")?.focus();
    };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", esc);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", esc);
    };
  }, [open]);
  if (!onQuickPick && !onNewClip && !onBleeps) return null;
  const pick = (fn: () => void) => () => {
    setOpen(false);
    fn();
  };
  return (
    <div className="sh-more share-more" ref={box}>
      <button type="button" className="btn sh-more-btn" aria-expanded={open} onClick={() => setOpen((v) => !v)} data-testid="share-more">
        <Icon name="more" /> {t("pick.more")}
      </button>
      {open && (
        <div className="sh-more-pop">
          {onQuickPick && (
            <button type="button" data-testid="swipe-open" onClick={pick(onQuickPick)} title={t("swipe.open_title")}>
              <Icon name="layers" size={15} /> {t("swipe.open")} <span className="share-pick-n mono">{num(quickN)}</span>
            </button>
          )}
          {onNewClip && (
            <button type="button" data-testid="ce-new" onClick={pick(onNewClip)}>
              <Icon name="scissors" size={15} /> {t("ce.new_btn")}
            </button>
          )}
          {onBleeps && (
            <>
              <button type="button" data-testid="bleep-bulk-on" onClick={pick(() => onBleeps(true))}>
                <Icon name="volume-x" size={15} /> {t("bleep.bulk_on")}
              </button>
              <button type="button" data-testid="bleep-bulk-off" onClick={pick(() => onBleeps(false))}>
                <Icon name="volume" size={15} /> {t("bleep.bulk_off")}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- the batch progress panel

function BatchPanel({
  pid,
  batch,
  clips,
  onChanged,
  onUnschedule,
}: {
  pid: string;
  batch: Batch;
  clips: ShareCard[];
  onChanged: () => void;
  onUnschedule: (cids: string[]) => void;
}) {
  const { t, lang, num } = useI18n();
  const [open, setOpen] = useState(true);
  const by = new Map(clips.map((c) => [c.id, c]));
  const rows = batch.rows;
  const done = rows.filter((r) => r.state === "done" || r.state === "failed").length;
  const running = batch.state === "running" || batch.state === "waiting";
  const cancelable = rows.filter((r) => {
    const k = by.get(r.clip_id)?.status.kind;
    return k === "scheduled" || k === "working";
  });
  return (
    <section className={`share-batch${running ? " is-running" : ""}`} aria-label={t("share.batch_title")}>
      <div className="share-batch-head">
        <div style={{ minWidth: 0, flex: 1 }}>
          <h2 className="share-batch-title">
            {running ? t("share.batch_running") : batch.state === "stopped" ? t("share.batch_stopped") : t("share.batch_done")}
          </h2>
          <span className="muted mono">{t("share.batch_count", { done: num(done), n: num(rows.length) })}</span>
        </div>
        {cancelable.length > 0 && (
          <button type="button" className="btn" onClick={() => onUnschedule(cancelable.map((r) => r.clip_id))}>
            <Icon name="x" /> {t("share.batch_cancel")}
          </button>
        )}
        <button type="button" className="btn btn-ghost" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          <Icon name={open ? "chevron-up" : "chevron-down"} /> {open ? t("share.hide") : t("share.show")}
        </button>
        {!running && (
          <button
            type="button"
            className="btn btn-ghost icon-btn"
            aria-label={t("common.close")}
            onClick={() => shareApi.dismiss(pid).then(onChanged).catch(() => {})}
          >
            <Icon name="x" />
          </button>
        )}
      </div>
      <ProgressBar value={rows.length ? done / rows.length : null} label={t("share.batch_title")} />
      {open && (
        <ol className="share-batch-rows">
          {rows.map((r) => {
            const card = by.get(r.clip_id);
            const posts = card?.posts;
            return (
              <li key={r.clip_id} className={`br-${r.state}`}>
                <span className="br-state" aria-hidden="true">
                  {r.state === "done" ? (
                    <Icon name="check" size={14} />
                  ) : r.state === "failed" ? (
                    <Icon name="alert" size={14} />
                  ) : r.state === "starting" ? (
                    <span className="spinner" style={{ width: 12, height: 12 }} />
                  ) : (
                    <Icon name="clock" size={14} />
                  )}
                </span>
                <span className="br-title" dir="auto">
                  {r.title}
                </span>
                <span className="br-plats">
                  {r.platforms.map((p) => {
                    const st = posts?.[p];
                    const status = st?.status ?? "idle";
                    const txt =
                      status === "published"
                        ? t("share.p_out")
                        : status === "failed"
                          ? t("share.p_failed")
                          : ["preparing", "uploading", "processing"].includes(status)
                            ? t("share.p_busy")
                            : status === "ready"
                              ? t("share.p_by_hand")
                              : st?.publish_at
                                ? whenText(st.publish_at, lang)
                                : r.state === "queued"
                                  ? t("share.p_waiting")
                                  : r.when === "now"
                                    ? t("share.now")
                                    : whenText(r.when, lang);
                    return (
                      <span key={p} className={`br-plat st-${status}`}>
                        <PlatformIcon p={p} size={14} />
                        <span className="visually-hidden">{TARGET_NAME[p]}: </span>
                        {txt}
                      </span>
                    );
                  })}
                </span>
                {r.state === "failed" && plainError(r?.error?.message, r?.error?.hint).message && (
                  <span className="br-error" dir="auto">
                    {plainError(r?.error?.message, r?.error?.hint).message}
                  </span>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
