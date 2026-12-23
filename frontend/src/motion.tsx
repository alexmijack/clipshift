import { useEffect, useRef, useState } from "react";

// Animation level: the Settings choice (Full / Reduced / Off). The system's "reduce motion" setting
// always means Off (1.2.112; data-calm on <html> keeps only the small "working" mark turning slowly). The effective level sits on <html data-motion="..."> (index.html sets it before the
// first paint from localStorage), so CSS and JS read the same value.
export type MotionSetting = "full" | "reduced" | "off";
const KEY = "sc-motion";

function osReduced(): boolean {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

export function storedMotion(): MotionSetting {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "full" || v === "reduced" || v === "off") return v;
  } catch {
    /* private mode */
  }
  return "full";
}

export function effective(setting: MotionSetting = storedMotion()): MotionSetting {
  return osReduced() ? "off" : setting;
}

export function applyMotion(setting: MotionSetting) {
  try {
    localStorage.setItem(KEY, setting);
  } catch {
    /* ignore */
  }
  document.documentElement.setAttribute("data-motion", effective(setting));
  document.documentElement.toggleAttribute("data-calm", osReduced());
  window.dispatchEvent(new CustomEvent("sc-motion"));
}

// the system setting can change while the app is open: it counts at once, on every screen
window.matchMedia?.("(prefers-reduced-motion: reduce)").addEventListener?.("change", () => applyMotion(storedMotion()));

/** Current effective level; follows the setting and the OS preference. */
export function motion(): MotionSetting {
  const v = document.documentElement.getAttribute("data-motion");
  return v === "reduced" || v === "off" ? v : "full";
}

export function useMotion(): MotionSetting {
  const [m, setM] = useState(motion);
  useEffect(() => {
    const on = () => setM(motion());
    window.addEventListener("sc-motion", on);
    return () => window.removeEventListener("sc-motion", on);
  }, []);
  return m;
}

const easeOut = (x: number) => 1 - Math.pow(1 - x, 3);

/** 0 -> 1 over `ms` once `key` changes (Hype Map bars growing in). 1 right away without motion. */
export function useTween(key: unknown, ms = 700): number {
  const [v, setV] = useState(() => (motion() === "full" ? 0 : 1));
  useEffect(() => {
    if (motion() !== "full") {
      setV(1);
      return;
    }
    let raf = 0;
    const t0 = performance.now();
    setV(0);
    const step = (now: number) => {
      const x = Math.min(1, (now - t0) / ms);
      setV(x);
      if (x < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [key, ms]);
  return v;
}

/** A number that counts up to `target` (from 0 the first time, then from the old value). */
export function useCountUp(target: number | null | undefined, ms = 650): number | null {
  const [val, setVal] = useState<number | null>(() =>
    target == null ? null : motion() === "full" ? 0 : target,
  );
  const from = useRef(0);
  useEffect(() => {
    if (target == null) {
      setVal(null);
      return;
    }
    if (motion() !== "full") {
      setVal(target);
      from.current = target;
      return;
    }
    const start = from.current;
    const t0 = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const x = Math.min(1, (now - t0) / ms);
      const v = start + (target - start) * easeOut(x);
      setVal(x < 1 ? v : target);
      if (x < 1) raf = requestAnimationFrame(step);
      else from.current = target;
    };
    raf = requestAnimationFrame(step);
    return () => {
      cancelAnimationFrame(raf);
      from.current = target;
    };
  }, [target, ms]);
  return val;
}

export function CountUp({ value, format }: { value: number; format?: (n: number) => string }) {
  const v = useCountUp(value) ?? value;
  const n = Math.round(v);
  return <>{format ? format(n) : n}</>;
}
