// 1.2.112 View Transitions: page -> page, list -> detail, card -> player, tab -> tab.
// The browser's own document.startViewTransition (Edge / Chrome / Safari; Firefox from 144) photographs the old view,
// the new one is drawn at once and the two are blended; two elements with the same name fly into each other.
// Never with less motion: a reduced / off animation level (Settings, or the system's "reduce motion"), an older
// browser or a hidden window draws the new view right away, as before.
import { flushSync } from "react-dom";
import { motion } from "./motion";

export type VtKind = "page" | "open" | "close" | "tab";
interface Vt {
  finished: Promise<void>;
  ready: Promise<void>;
  updateCallbackDone: Promise<void>;
  skipTransition(): void;
}
type Doc = Document & { startViewTransition?: (cb: () => void) => Vt };

/** The shared element of "card -> player" and "list -> detail". */
const HERO = "vt-hero";
let active: Vt | null = null;

export function canTransition(): boolean {
  return (
    motion() === "full" && typeof (document as Doc).startViewTransition === "function" && document.visibilityState === "visible"
  );
}

const setName = (el: Element | null | undefined, name: string) => {
  if (el instanceof HTMLElement) el.style.setProperty("view-transition-name", name);
};
const clearName = (el: Element | null | undefined) => {
  if (el instanceof HTMLElement) el.style.removeProperty("view-transition-name");
};

/**
 * Runs `update` (a React state change) inside a view transition. `from` / `to`: the element that flies (its place in
 * the old view, and how to find it in the new one); leave them out for a plain blend.
 */
export function viewTransition(kind: VtKind, update: () => void, hero?: { from?: Element | null; to?: () => Element | null }): void {
  if (!canTransition()) {
    update();
    return;
  }
  const root = document.documentElement;
  active?.skipTransition(); // a quick second click: the running blend ends at once, its update is already done
  root.setAttribute("data-vt", kind);
  setName(hero?.from, HERO);
  let landed: Element | null = null;
  const vt = (document as Doc).startViewTransition!(() => {
    clearName(hero?.from);
    flushSync(update);
    landed = hero?.to?.() ?? null;
    setName(landed, HERO);
  });
  active = vt;
  vt.ready.catch(() => {}); // skipped (window hidden, a newer one): the new view is there anyway
  vt.updateCallbackDone.catch(() => {});
  vt.finished
    .catch(() => {})
    .then(() => {
      clearName(hero?.from);
      clearName(landed);
      if (active !== vt) return;
      active = null;
      root.removeAttribute("data-vt");
    });
}

// ------------------------------------------------------------------ list -> detail

let opened: { id: string; title: string; at: number } | null = null;

/** The list item the user just clicked: its title flies into the project page, which shows it before its data is here. */
export function rememberOpened(id: string, title: string): void {
  opened = { id, title, at: performance.now() };
}

export function openedTitle(id: string): string | null {
  return opened && opened.id === id && performance.now() - opened.at < 5000 ? opened.title : null;
}

/** The clicked list item's title element, while a page change to it is starting. */
export function openedElement(id: string): Element | null {
  return openedTitle(id) ? document.querySelector(`[data-vt-item="${CSS.escape(id)}"] [data-vt-title]`) : null;
}
