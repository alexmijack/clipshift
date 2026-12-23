// 1.2.78 Settings > Caption words: names and slang the captions must get right, per game
// (backend/sharkyclips/vocab.py). Your list goes to Whisper as hints and fixes close misspellings;
// the game's built-in names are shown (not editable); the fixes you made with one tap can be removed.
import { useEffect, useId, useState } from "react";
import { ApiError, vocabApi, type VocabView } from "../api";
import { useI18n } from "../i18n";
import { useToast } from "../toast";
import { Icon } from "./Icons";

const toList = (text: string) =>
  text
    .split(/[\n,]/)
    .map((x) => x.trim())
    .filter(Boolean);

export function CaptionWordsCard({ easy = false }: { easy?: boolean }) {
  const { t } = useI18n();
  const toast = useToast();
  const gameId = useId();
  const listId = useId();
  const [game, setGame] = useState("all");
  const [view, setView] = useState<VocabView | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    vocabApi
      .get(game)
      .then((v) => {
        setView(v);
        setText((v.lists[game] ?? []).join("\n"));
      })
      .catch(() => {});
  }, [game]);

  const fail = (e: unknown) => toast({ kind: "err", text: e instanceof ApiError ? e.message : String(e), hint: e instanceof ApiError ? e.hint ?? undefined : undefined });
  const save = async () => {
    setBusy(true);
    try {
      const v = await vocabApi.save(game, toList(text));
      setView(v);
      setText((v.lists[game] ?? []).join("\n"));
      toast({ kind: "ok", text: t("common.saved") });
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const forget = async (wrong: string) => {
    if (!view) return;
    const rest = { ...view.corrections };
    delete rest[wrong];
    try {
      setView(await vocabApi.saveCorrections(rest, game));
    } catch (e) {
      fail(e);
    }
  };

  const changed = view != null && toList(text).join("\n") !== (view.lists[game] ?? []).join("\n");
  const names = view?.builtin.names ?? [];
  const learned = Object.entries(view?.corrections ?? {});
  const body = (
    <div style={{ display: "grid", gap: 10, alignContent: "start" }}>
      <label htmlFor={gameId} className="field-label">
        {t("vocab.game")}
      </label>
      <select id={gameId} className="select" value={game} onChange={(e) => setGame(e.target.value)}>
        <option value="all">{t("vocab.all_games")}</option>
        {view?.games.map((g) => (
          <option key={g.id} value={g.id}>
            {g.name}
          </option>
        ))}
      </select>
      <label htmlFor={listId} className="field-label">
        {game === "all" ? t("vocab.mine_all") : t("vocab.mine_game")}
      </label>
      <textarea
        id={listId}
        className="input"
        rows={5}
        dir="auto"
        placeholder={t("vocab.placeholder")}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div>
        <button type="button" className="btn btn-primary btn-sm" onClick={save} disabled={busy || !changed}>
          {busy && <span className="spinner" style={{ borderTopColor: "currentColor" }} />}
          {t("common.save")}
        </button>
      </div>
      {names.length > 0 && (
        <p className="muted small" dir="auto">
          {t("vocab.builtin", { n: names.length })} {names.slice(0, 12).join(", ")}
          {names.length > 12 ? " …" : ""}
        </p>
      )}
      {learned.length > 0 && (
        <div className="vocab-learned">
          <span className="field-label">{t("vocab.learned")}</span>
          <ul>
            {learned.slice(-30).map(([wrong, right]) => (
              <li key={wrong} dir="auto">
                <span className="mono">{wrong}</span> → <b>{right}</b>
                <button type="button" className="btn btn-ghost btn-sm icon-only" onClick={() => void forget(wrong)} aria-label={t("vocab.forget", { w: wrong })}>
                  <Icon name="x" size={12} />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );

  if (easy)
    return (
      <section className="card ez-set-card" aria-labelledby="ez-set-vocab" id="caption-words">
        <h2 id="ez-set-vocab">{t("vocab.title")}</h2>
        <p className="muted ez-hint">{t("vocab.desc")}</p>
        {body}
      </section>
    );
  return (
    <section className="card setting" id="caption-words">
      <div>
        <h2>{t("vocab.title")}</h2>
        <p>{t("vocab.desc")}</p>
      </div>
      {body}
    </section>
  );
}
