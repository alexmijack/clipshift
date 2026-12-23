import { useEffect } from "react";

// 1.2.112: the top bar gets slimmer once the page is scrolled (ui2.css, html[data-scrolled]). The bar keeps its room
// in the page and only slides 12 px up under the window's edge, so nothing on the page ever moves with it.
const AT = 12;

export function useScrolled(): void {
  useEffect(() => {
    let raf = 0;
    const set = () => {
      raf = 0;
      document.documentElement.toggleAttribute("data-scrolled", window.scrollY > AT);
    };
    const on = () => {
      if (!raf) raf = requestAnimationFrame(set);
    };
    set();
    window.addEventListener("scroll", on, { passive: true });
    return () => {
      window.removeEventListener("scroll", on);
      if (raf) cancelAnimationFrame(raf);
    };
  }, []);
}
