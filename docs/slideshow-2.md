# Video from photos 2.0 (1.2.117): decisions

Made for somebody over 50 who can copy photos to the computer and nothing more. Three steps, no setting needed:
choose the photos, watch the video, share it everywhere. Replaces the editor of `docs/phase-d3.md`.

- **Screens** (`pages/Slideshow.tsx`, `SlideEdit`, `SlideShare`, `SlideParts`, `slideshow.css`): letters >= 16 px, headings >= 22 px,
  buttons >= 48 px, one main button per screen, everything else under "Other settings". No technical word. Messages stay until
  closed. `slideshow-check.mjs` measures all of this on every screen and drives it with clicks only.
- **Live preview = video.** `slideplay.ts` draws on a canvas with the same numbers as `slideframes.Painter` (`slideshow.timeline`,
  `moment`, `zoom`): change both sides together; the check compares 7 frames with the finished MP4.
- **Length**: one total for the whole video, 15 to 60 s by itself (it depends on the kind), never over `shortsfmt.clip_max_s()`.
- **Nobody is cut** (`photovision.py`): YuNet (faces) + NanoDet (people, animals, things), both shipped (4 MB, CPU). An upright photo fills
  the frame only when all faces fit, any other is shown whole over its blurred, darker copy. The zoom (<= 6 %) keeps every box inside.
- **Words** (`slidewords.py`): the local Ollama model looks at the photos when it can see; else a small free one is fetched once. Every
  title is read a second time by the model (`judge`). Plain titles from dates and file names are always there first.
- **The video is made when step 3 opens** (share lane), waits at most 5 s for the text at the start, then takes the plain one; the text a video was made with stays (`hook_kept`), so texts written later never make it again. Picture and sound are kept
  apart: another song only joins them again.
- **Music**: none since 1.2.118; people choose it in Instagram / TikTok while they share (licensed there, not here).
- **Never twice**: another slideshow of exactly the same photos that is already out counts as shared (`slideshow.twins`).

## 1.2.118: small businesses (a knitting teacher, a pool builder)

- **Photos from the phone** (`phonelink.py`): not the app's server opened to the network, but a second, tiny one that lives while the code is on the screen. It knows
  one project and two things (photos in, or this video out). A 128-bit secret in the address, the `Host` must match, the first phone that does something keeps
  the code, the page's CSP allows nothing from outside, it ends after 25 minutes. Plain http: phones refuse a self-made certificate, and the photos stay at home.
- **Five kinds** (`slidekinds.py`): suggested from the dates and file names at once, then from what the local model sees; one click wins for good.
- **Tidy** compares neighbours in time (picture hash + the pictures themselves), sharpness against the other photos of the set, and brightness. One question, one undo.
- **What matters in a photo**: the detectors know 80 things by name, not "knitting". `photovision.subject()` finds what stands out from the photo's edge by colour.
- **Steps written by the model**: asked photo by photo it wrote nonsense for nearly alike photos. Now ten photos over the whole video get one stage each, three ways
  to say it, and the surest one stays (or none). Two crafts have hand-written words in 12 languages (`CRAFTS`), because the small model says "sewing" for knitting.
- **One certain title** ("Havuz yapımı: önce ve sonra") is always among the three; it is the first one when the model isn't sure.
- **Instagram's Audio API** (June 2026) was looked at and not used: it needs an approved Meta app and lists a connected Facebook Page as a condition, only offers audio
  cleared for other apps, and choosing a song by ear belongs on the phone.
- **Not proven here**: the "Open Instagram / TikTok" links on real phones (they are not official), and networks where devices can't see each other (guest Wi-Fi):
  there the dialog explains it and the files can be copied by hand.
