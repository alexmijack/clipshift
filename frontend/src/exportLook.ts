// The colours the renderer burns into the 9:16 video (captions, hook box, handle, letterbox).
// The live preview draws with these so it looks exactly like the export (preview = export): they
// never follow the app's theme. Defaults of backend/sharkyclips/captions.py / clips.py.
export const EXPORT = {
  caption: "#ffffff",
  highlight: "#D9B56A",
  outline: "#000000",
  canvas: "#05080f",
  fitDim: "rgba(0,0,0,0.25)",
  cleanBox: "rgba(0,0,0,0.69)",
  thinOutline: "rgba(0,0,0,0.6)",
  hookBox: "#ffffff",
  hookText: "#0E1A33",
  handle: "#ffffff",
  bleepRed: "#E83C3C", // BLEEP_RED: the bleep badge (1.2.93 live preview)
} as const;

// libass sizes a font by its whole cell (ascent + descent = Fontsize); a canvas font size is the em.
// Arial: em = Fontsize * 2048 / 2288 (measured: libass Arial Bold 86 -> 367 px for "KELIME30", the em at 77 px).
// The burned-in text is Arial BOLD (700): weight 800 makes Windows pick Arial Black, a wider face (1.2.93).
export const ASS_EM = 2048 / 2288;
export const ASS_WEIGHT = 700;
