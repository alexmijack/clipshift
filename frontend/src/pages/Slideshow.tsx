// Photo slideshow (1.2.72, rebuilt in 1.2.117 and 1.2.118), made for somebody with photos on a phone and no computer skills:
// 1 choose the photos, 2 watch the video, 3 share it everywhere. One big button with words on every screen, everything
// works with clicks alone, everything can be undone, and no message goes away before it was read.
import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { ApiError } from "../api";
import { Icon } from "../components/Icons";
import { SlideEdit } from "../components/SlideEdit";
import { ManyQuestion, PhoneDialog, TidyDialog, usePhone } from "../components/SlideDialogs";
import { ChoosePhotos, FromPhone, Guide, Notes, Steps, type Note } from "../components/SlideParts";
import { SlideShare } from "../components/SlideShare";
import { DeleteDialog, useUndoToast } from "../components/Trash";
import { ProgressBar } from "../components/ui";
import { useI18n } from "../i18n";
import { useJobs } from "../jobs";
import { go, href } from "../router";
import {
  askMixed,
  isPhoto,
  mayBePhotos,
  slideshowApi,
  slideUrls,
  sortDrop,
  startSlideshow,
  startWithPhone,
  takeFiles,
  takePhone,
  uploadPhoto,
  type SlideChange,
  type SlideshowRow,
  type SlideshowView,
} from "../slideshow";
import "../slideshow.css";

const MAX_PHOTOS = 100; // slideshow.MAX_PHOTOS

/** Dropping photos or a folder anywhere on these screens (an extra: every step works with clicks). */
function usePhotoDrop(onPhotos: (f: File[]) => void) {
  const [drag, setDrag] = useState(false);
  return {
    drag,
    on: {
      onDragOver: (e: DragEvent) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setDrag(true);
      },
      onDragLeave: (e: DragEvent) => !e.relatedTarget && setDrag(false),
      onDrop: (e: DragEvent) => {
        setDrag(false);
        if (!mayBePhotos(e.dataTransfer)) return; // a video: the app-wide guard takes it
        e.preventDefault();
        void sortDrop(e.dataTransfer).then((d) => (d.videos.length && d.photos.length ? askMixed(d) : onPhotos([...d.photos, ...d.other])));
      },
    },
  };
}

// ------------------------------------------------------------------ step 1: choose the photos

/** #/slideshow */
export function SlideshowList() {
  const { t, num } = useI18n();
  const [rows, setRows] = useState<SlideshowRow[]>([]);
  const [guide, setGuide] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState<Note[]>([]);
  const [deleting, setDeleting] = useState<string | null>(null);
  const undoDelete = useUndoToast();
  const load = useCallback(() => {
    slideshowApi
      .list()
      .then((r) => {
        setRows(r.rows);
        setGuide(r.guide);
      })
      .catch(() => {});
  }, []);
  useEffect(load, [load]);

  const start = async (files: File[]) => {
    if (busy) return;
    if (!files.some(isPhoto)) {
      setNotes([{ id: "none", kind: "warn", text: t("slideshow.no_photos_in") }]);
      return;
    }
    setBusy(true);
    try {
      go(href.slideshow(await startSlideshow(files)));
    } catch {
      setBusy(false);
      setNotes([{ id: "oops", kind: "warn", text: t("slideshow.try_again_text"), action: { label: t("slideshow.try_again"), run: () => void start(files) } }]);
    }
  };
  const phone = async () => {
    if (busy) return;
    setBusy(true);
    try {
      go(href.slideshow(await startWithPhone()));
    } catch {
      setBusy(false);
      setNotes([{ id: "oops", kind: "warn", text: t("slideshow.try_again_text"), action: { label: t("slideshow.try_again"), run: () => void phone() } }]);
    }
  };
  const { drag, on } = usePhotoDrop((f) => void start(f));
  const last = rows.find((r) => r.photos > 0 && !["shared", "working", "scheduled"].includes(r.share?.kind ?? ""));
  const others = rows.filter((r) => r.id !== last?.id);

  return (
    <main className="page sl-page" {...on}>
      <Steps at={1} />
      <div className="sl-hero">
        <h1>{t("slideshow.home_title")}</h1>
        <p>{t("slideshow.lede")}</p>
      </div>
      {guide && (
        <Guide
          onClose={(forever) => {
            setGuide(false);
            if (forever) slideshowApi.guide(true).catch(() => {});
          }}
        />
      )}
      <Notes notes={notes} close={() => setNotes([])} />
      <section className={`sl-choose${drag ? " drag" : ""}`}>
        <div className="sl-ways">
          <ChoosePhotos onFiles={start} label={t("slideshow.choose")} primary busy={busy} />
          <FromPhone onClick={() => void phone()} big />
        </div>
        <p>{t("slideshow.choose_hint", { max: num(MAX_PHOTOS) })}</p>
      </section>

      {last && (
        <section className="sl-go-on" aria-labelledby="sl-go-on-h">
          {last.first && <img src={slideUrls.thumb(last.id, last.first)} alt="" />}
          <div>
            <h2 id="sl-go-on-h">{t("slideshow.go_on")}</h2>
            <p dir="auto">{last.title}</p>
            <p>{t("slideshow.row_photos", { n: last.photos })}</p>
          </div>
          <a className="btn sl-btn" href={href.slideshow(last.id)} data-testid="sl-go-on">
            {t("slideshow.go_on_btn")}
          </a>
        </section>
      )}

      {others.length > 0 && (
        <details className="sl-more ss-recent">
          <summary>{t("slideshow.recent")}</summary>
          <ul className="sl-rows">
            {others.map((r) => (
              <li key={r.id}>
                <a href={href.slideshow(r.id)}>
                  {r.first ? <img src={slideUrls.thumb(r.id, r.first)} alt="" loading="lazy" /> : <Icon name="image" size={28} />}
                  <span>
                    <b dir="auto">{r.title}</b>
                    <span>
                      {t("slideshow.row_photos", { n: r.photos })}
                      {r.share?.kind === "shared" ? ` · ${t("slideshow.row_shared")}` : r.duration ? ` · ${t("slideshow.seconds", { s: num(Math.round(r.duration)) })}` : ""}
                    </span>
                  </span>
                </a>
                <button type="button" className="btn sl-btn" onClick={() => setDeleting(r.id)} aria-label={t("trash.delete_named", { title: r.title })}>
                  {t("slideshow.delete")}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
      {deleting && (
        <DeleteDialog
          projectId={deleting}
          clipIds={null}
          onClose={() => setDeleting(null)}
          onDeleted={(item) => {
            setDeleting(null);
            load();
            undoDelete(item, load);
          }}
        />
      )}
    </main>
  );
}

// ------------------------------------------------------------------ one slideshow: steps 2 and 3

/** #/slideshow/<id> */
export function SlideshowEditor({ id }: { id: string }) {
  const { t, num } = useI18n();
  const { jobs, finishedTick } = useJobs();
  const [v, setV] = useState<SlideshowView | null>(null);
  const [gone, setGone] = useState(false);
  const [adding, setAdding] = useState<{ done: number; total: number } | null>(null);
  const [notes, setNotes] = useState<Note[]>([]);
  const [mode, setMode] = useState<"edit" | "share" | null>(null);
  const asked = useRef(0);
  const note = useCallback((n: Note) => setNotes((x) => [...x.filter((y) => y.id !== n.id), n]), []);

  // answers may come back in another order: an older one never replaces a newer one
  // and questions go out one after the other, so two quick clicks arrive in their order
  const last = useRef<Promise<unknown>>(Promise.resolve());
  const show = useCallback((ask: () => Promise<SlideshowView>) => {
    const mine = ++asked.current;
    const run = last.current.then(ask);
    last.current = run.catch(() => {});
    return run.then((nv) => {
      if (mine === asked.current) setV(nv);
      return nv;
    });
  }, []);
  const oops = useCallback(
    (again?: () => void) =>
      note({ id: "oops", kind: "warn", text: t("slideshow.try_again_text"), action: again && { label: t("slideshow.try_again"), run: again } }),
    [note, t],
  );
  const load = useCallback(() => {
    show(() => slideshowApi.get(id)).catch((e) => (e instanceof ApiError && e.status === 404 ? setGone(true) : oops(load)));
  }, [id, show, oops]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(load, [load, finishedTick]);
  useEffect(() => {
    if (v && !mode) setMode(v.photos.length ? v.settings.step : "edit"); // where the user left it
  }, [v, mode]);

  const change = useCallback((body: SlideChange) => show(() => slideshowApi.update(id, body)).catch(() => oops()), [id, show, oops]);

  // ---------------------------------------------------------------- adding photos, four at a time
  const add = useCallback(
    async (files: File[], twice = false) => {
      const good = files.filter(isPhoto);
      const skipped = files.filter((f) => !isPhoto(f)).map((f) => f.name);
      setAdding({ done: 0, total: good.length || 1 });
      const now = await slideshowApi.get(id).catch(() => null);
      const max = now?.limits.max_photos ?? MAX_PHOTOS;
      const room = Math.max(0, max - (now?.photos.length ?? 0));
      const todo = good.slice(0, room);
      const out = good.slice(room);
      const same: File[] = [];
      const lost: File[] = [];
      const batch = `${Date.now()}`;
      const total = todo.length;
      let done = 0;
      let added = 0;
      let refresh = 0;
      setAdding({ done, total: total || 1 });
      const next = async (): Promise<void> => {
        const f = todo.shift();
        if (!f) return;
        try {
          await uploadPhoto(id, f, batch, twice);
          added++;
          if (!refresh)
            refresh = window.setTimeout(() => {
              refresh = 0;
              show(() => slideshowApi.get(id)).catch(() => {});
            }, 80);
        } catch (e) {
          const code = (e as ApiError).code;
          if (code === "photo_twice") same.push(f);
          else if (code === "photo_full") out.push(f);
          else if (code === "offline") lost.push(f);
          else skipped.push(f.name);
        }
        done++;
        setAdding({ done, total });
        return next();
      };
      await Promise.all([next(), next(), next(), next()]);
      window.clearTimeout(refresh);
      const nv = await show(() => slideshowApi.get(id)).catch(() => null);
      setAdding(null);
      const left = nv?.photos.length ?? added;
      if (skipped.length) {
        const what =
          skipped.length === 1
            ? t("slideshow.skipped_1", { name: skipped[0] })
            : t("slideshow.skipped_n", { count: num(skipped.length), names: skipped.slice(0, 5).join(", ") });
        note({ id: "skipped", kind: "warn", text: `${what} ${left ? t("slideshow.going_on", { n: left }) : t("slideshow.other_photos")}` });
      }
      if (out.length) note({ id: "full", kind: "info", text: t("slideshow.full", { max: num(max), count: num(out.length) }) });
      if (same.length)
        note({
          id: "twice",
          kind: "info",
          text: same.length === 1 ? t("slideshow.twice_1", { name: same[0].name }) : t("slideshow.twice_n", { count: num(same.length) }),
          action: { label: t("slideshow.twice_add"), run: () => void add(same, true) },
        });
      if (lost.length) oops(() => void add(lost, twice));
    },
    [id, show, note, oops, t, num],
  );
  const addRef = useRef(add);
  addRef.current = add;
  const phone = usePhone(
    id,
    () => void show(() => slideshowApi.get(id)).catch(() => {}),
    (s) => {
      load();
      const failed = s.failed ?? [];
      const bad = failed.filter((x) => x.code !== "photo_twice" && x.code !== "photo_full").map((x) => x.name);
      const full = failed.filter((x) => x.code === "photo_full").length;
      const got = s.received ?? 0;
      if (got) note({ id: "phone", kind: "info", text: t("slideshow.ph_got", { n: got }) });
      if (bad.length)
        note({
          id: "skipped",
          kind: "warn",
          text: bad.length === 1 ? t("slideshow.skipped_1", { name: bad[0] }) : t("slideshow.skipped_n", { count: num(bad.length), names: bad.slice(0, 5).join(", ") }),
        });
      if (full) note({ id: "full", kind: "info", text: t("slideshow.full", { max: num(MAX_PHOTOS), count: num(full) }) });
    },
  );
  const startPhone = phone.start;
  useEffect(() => {
    const files = takeFiles(id);
    if (files.length) void addRef.current(files);
    if (takePhone(id)) startPhone("photos");
  }, [id, startPhone]);
  const { drag, on } = usePhotoDrop((f) => void add(f));

  const back = useCallback((redo: boolean) => void show(() => (redo ? slideshowApi.redo(id) : slideshowApi.undo(id))).catch(() => oops()), [id, show, oops]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (!(e.ctrlKey || e.metaKey) || e.altKey || document.querySelector('[aria-modal="true"]')) return;
      if (el?.matches?.("input:not([type=range]):not([type=checkbox]), textarea")) return; // the letters of a text: the browser's own undo
      const k = e.key.toLowerCase();
      if (k !== "z" && k !== "y") return;
      e.preventDefault();
      back(k === "y" || e.shiftKey);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [back]);

  // one question at a time, and only when all photos are here
  const phoneBusy = phone.what === "photos" && (phone.shown || (!!phone.state?.open && !!phone.state.seen && !phone.state.finished && (phone.state.expected ?? 0) > 0));
  const all = !!v && v.photos.length > 0 && !adding && !phoneBusy;
  const tidy = all && mode === "edit" && v.tidy.ask;
  const [answering, setAnswering] = useState(false);
  const answer = (ask: () => Promise<SlideshowView>) => {
    setAnswering(true);
    return show(ask)
      .catch(() => void oops())
      .finally(() => setAnswering(false));
  };

  const pickBest = (how: "all" | "best") =>
    answer(() => slideshowApi.many(id, how)).then((nv) => {
      if (nv && how === "best")
        note({
          id: "best",
          kind: "info",
          text: t("slideshow.best_done", { n: num(v?.many.best ?? 20) }),
          action: { label: t("slideshow.bring_back_all"), run: () => void answer(() => slideshowApi.many(id, "all")) },
        });
    });

  const job = (kind: "slideshow_texts" | "slideshow_captions" | "slideshow_export") =>
    jobs
      .filter((j) => j.project_id === id && (j.params?.captions ? "slideshow_captions" : j.kind) === kind)
      .sort((a, b) => b.created - a.created)[0] ?? v?.jobs[kind];

  // it looks at the photos while the video is being watched, and again when the photos, the kind or the subject change
  const wanted = all && !tidy && !v.words.fresh ? JSON.stringify([v.photos.map((p) => p.id).sort(), v.kind.value, v.settings.subject]) : "";
  const tried = useRef("");
  const texts = job("slideshow_texts");
  const looking = texts?.status === "queued" || texts?.status === "running";
  const many = all && mode === "edit" && !tidy && v.many.ask && (v.kind.sure || (!looking && tried.current !== "")); // the advice needs to know what they show
  // "Write the words for us" found words for every step, or it says that it did not
  const caps = job("slideshow_captions");
  const capsAsked = useRef(false);
  const capsDone = caps?.status === "done" ? caps.id : "";
  useEffect(() => {
    if (!capsDone || !capsAsked.current) return;
    capsAsked.current = false;
    if (caps?.result?.written === 0) note({ id: "cap", kind: "info", text: t("slideshow.cap_none") });
  }, [capsDone]); // eslint-disable-line react-hooks/exhaustive-deps
  // 1.2.119: a lesson with many photos gets its best ones by itself; one tap brings all of them back
  const auto = all && mode === "edit" && !tidy && v.many.auto && (v.kind.sure || !!v.kind.own || (!looking && tried.current !== ""));
  const picking = useRef(false);
  useEffect(() => {
    if (!auto || picking.current) return;
    picking.current = true;
    void pickBest("best").finally(() => (picking.current = false));
  }, [auto]); // eslint-disable-line react-hooks/exhaustive-deps
  const stage = looking ? texts?.stage : "";
  useEffect(() => {
    if (stage === "slideshow_writing") load(); // what kind of video it is, is known now
  }, [stage, load]);
  useEffect(() => {
    if (!wanted || tried.current === wanted) return;
    const tm = window.setTimeout(() => {
      tried.current = wanted;
      slideshowApi.words(id).catch(() => {});
    }, 800);
    return () => window.clearTimeout(tm);
  }, [wanted, id]);

  const step = (s: "edit" | "share") => {
    setMode(s);
    setNotes([]);
    void change({ step: s });
    window.scrollTo({ top: 0 });
  };

  if (gone)
    return (
      <main className="page sl-page">
        <Notes notes={[{ id: "gone", kind: "warn", text: t("slideshow.gone") }]} close={() => go(href.slideshows)} />
      </main>
    );
  if (!v || !mode)
    return (
      <main className="page sl-page">
        <Notes notes={notes} close={() => setNotes([])} />
        <p className="sl-wait">
          <span className="spinner" /> {t("common.loading")}
        </p>
      </main>
    );

  return (
    <main className="page sl-page" {...on}>
      <Steps at={mode === "edit" ? 2 : 3} />
      <div className="sl-bar">
        <button type="button" className="btn sl-btn" onClick={() => (mode === "edit" ? go(href.slideshows) : step("edit"))} data-testid="sl-back">
          <Icon name="chevron-left" size={20} className="flip-rtl" /> {t("slideshow.back")}
        </button>
        <h1>{t(mode === "edit" ? "slideshow.edit_title" : "slideshow.share_title")}</h1>
        <div className="sl-undo">
          <button type="button" className="btn sl-btn" disabled={!v.undo} onClick={() => back(false)} data-testid="sl-undo">
            <Icon name="undo" size={22} /> {t("slideshow.undo")}
          </button>
          <button type="button" className="btn sl-btn" disabled={!v.redo} onClick={() => back(true)} data-testid="sl-redo">
            <Icon name="undo" size={22} className="sl-mirror" /> {t("slideshow.redo")}
          </button>
        </div>
      </div>
      <Notes notes={notes} close={(x) => setNotes((l) => l.filter((y) => y.id !== x))} />
      {adding && (
        <div className="sl-adding" role="status">
          <p>{t("slideshow.adding", { i: num(adding.done), total: num(adding.total) })}</p>
          <ProgressBar value={adding.done / adding.total} label={t("slideshow.adding", { i: num(adding.done), total: num(adding.total) })} />
        </div>
      )}
      {many && (
        <ManyQuestion
          v={v}
          busy={answering}
          answer={(how) => void pickBest(how)}
        />
      )}
      {mode === "edit" || !v.photos.length ? (
        <SlideEdit
          v={v}
          setV={setV}
          drag={drag}
          busy={!!adding}
          captions={caps}
          add={(f) => void add(f)}
          fromPhone={() => phone.start("photos")}
          writeCaptions={() => {
            capsAsked.current = true;
            void slideshowApi
              .captions(id)
              .catch((e) => note({ id: "cap", kind: "warn", text: t(e instanceof ApiError && e.code === "no_ai" ? "slideshow.cap_no_ai" : "slideshow.try_again_text") }));
          }}
          reload={load}
          change={change}
          remove={(p) =>
            show(() => slideshowApi.remove(id, p)).catch((e) => {
              oops();
              throw e;
            })
          }
          note={note}
          undo={() => back(false)}
          onNext={() => step("share")}
        />
      ) : (
        <SlideShare v={v} show={show} change={change} note={note} oops={oops} phone={phone} words={job("slideshow_texts")} video={job("slideshow_export")} />
      )}
      {tidy && (
        <TidyDialog
          v={v}
          busy={answering}
          answer={(yes) =>
            void answer(() => slideshowApi.tidy(id, yes)).then((nv) => {
              const out = nv ? v.photos.length - nv.photos.length : 0;
              if (out > 0) note({ id: "tidy", kind: "info", text: t("slideshow.tidied", { n: out }), action: { label: t("slideshow.bring_back_all"), run: () => back(false) } });
            })
          }
        />
      )}
      <PhoneDialog link={phone} />
    </main>
  );
}
