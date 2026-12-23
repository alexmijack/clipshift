// 1.2.80 core-flow fix (docs/core-flow-fix.md): a dropped video is never lost.
// - A file dropped anywhere in the app is handed to the create screen (never opened by the browser).
// - Import steps and failures in the page are written to the app log (POST /api/client-log).

type DropListener = (file: File) => void;

let stashed: File | null = null;
const listeners = new Set<DropListener>();

/** A video was dropped where no drop zone took it: give it to the create screen. */
export function handOverDrop(file: File) {
  const first = [...listeners].pop();
  if (first) first(file);
  else stashed = file;
}

/** The create screen takes a waiting drop (once) and listens for the next ones. */
export function onDroppedVideo(listener: DropListener): () => void {
  listeners.add(listener);
  const waiting = stashed;
  stashed = null;
  if (waiting) queueMicrotask(() => listener(waiting));
  return () => listeners.delete(listener);
}

export function hasFiles(e: DragEvent): boolean {
  return !!e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files");
}

/** One line in the app log. Never throws, never waits for the heavy-job prompt. */
export function clientLog(event: string, detail?: unknown, level: "info" | "error" = "info") {
  try {
    void fetch("/api/client-log", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event, detail, level }),
      keepalive: true,
    }).catch(() => {});
  } catch {
    /* logging never breaks the page */
  }
}

export const fileInfo = (f: File) => ({ name: f.name, mb: Math.round(f.size / 1024 ** 2), type: f.type || "?" });
