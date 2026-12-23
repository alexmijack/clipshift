import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { easyApi, type EasySettings, type UiMode } from "./api";

// Easy mode (default) or Pro mode (every tool). Remembered on the server (config ui_mode) and in
// this browser for the first paint, so the right screen shows without a flash.
const KEY = "sc-ui-mode";
const BIG = "sc-big"; // 1.2.119 Easy mode: big letters and buttons, fewer things on each screen (config ui_big)

function stored(): UiMode {
  try {
    return localStorage.getItem(KEY) === "pro" ? "pro" : "easy";
  } catch {
    return "easy";
  }
}

interface Ctx {
  mode: UiMode;
  settings: EasySettings | null;
  setMode: (m: UiMode) => void;
  update: (s: Partial<Omit<EasySettings, "downloads">>) => Promise<void>;
}

const UiCtx = createContext<Ctx>({ mode: "easy", settings: null, setMode: () => {}, update: async () => {} });

export function UiModeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<UiMode>(stored);
  const [settings, setSettings] = useState<EasySettings | null>(null);

  const apply = useCallback((s: EasySettings) => {
    setSettings(s);
    setModeState(s.mode);
    try {
      localStorage.setItem(KEY, s.mode);
      localStorage.setItem(BIG, s.big ? "1" : "0");
    } catch {
      /* private mode */
    }
  }, []);

  useEffect(() => {
    easyApi.settings().then(apply).catch(() => {});
  }, [apply]);

  useEffect(() => {
    document.documentElement.dataset.ui = mode;
    if (!settings) return; // index.html set it from the last visit
    if (settings.big && mode === "easy") document.documentElement.dataset.big = "on";
    else delete document.documentElement.dataset.big;
  }, [mode, settings]);

  const update = useCallback(
    async (s: Partial<Omit<EasySettings, "downloads">>) => {
      if (s.mode) setModeState(s.mode);
      setSettings((cur) => (cur ? { ...cur, ...s } : cur));
      try {
        apply(await easyApi.saveSettings(s));
      } catch {
        /* offline: the local choice stays for this session */
      }
    },
    [apply],
  );

  const setMode = useCallback((m: UiMode) => void update({ mode: m }), [update]);
  return <UiCtx.Provider value={{ mode, settings, setMode, update }}>{children}</UiCtx.Provider>;
}

export const useUiMode = () => useContext(UiCtx);
