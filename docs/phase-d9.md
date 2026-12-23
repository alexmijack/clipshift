# Phase D9 / 1.2.78

## Kısa rapor (Türkçe)

**Sürüm 1.2.78.** Hepsi yapıldı; ayrıntılar ve kararlar aşağıda (İngilizce).

- **0. Web sitesi:** site 1.2.76'da kalmıştı (sürüm + SHA-256). 1.2.77 ile yeniden yayımlandı ve canlı sitede
  doğrulandı. Artık her sürümde otomatik: CI siteyi o sürümün gerçek boyut/sağlama değerleriyle derleyip sürüme
  `website-<v>.zip` olarak ekliyor, site deposundaki saatlik iş bunu yayına alıyor, günlük bir CI kontrolü canlı
  site ile son sürüm uyuşmazsa kırmızı oluyor. Testler de uyuşmazlıkta düşüyor. (Deploy key + secret oluşturmak
  güvenlik kontrolü tarafından reddedildi; bu yüzden yeni bir kimlik bilgisi gerektirmeyen yol seçildi.)
- **1. Altyazı kelimeleri:** oyun başına düzenlenebilir liste (Ayarlar > Altyazı kelimeleri) + oyun profillerinin
  hazır adları. Whisper'a ipucu olarak gidiyor (yalnızca senin kelimelerin ve oyun adları: argo ipucu "okay"i
  "EZ" yazdırdı, ölçtüm, çıkardım) ve otomatik düzeltme: "reina" -> "Reyna", "reynayı" -> "Reyna'yı",
  "vandalla" -> "Vandal'la", "hedşot" -> "headshot". Gerçek Türkçe kelimeler ("soba", "bindi") bozulmuyor.
  Tek dokunuşla düzeltme o kelimeyi o oyunun listesine öğretiyor.
- **2. Çeviri altyazı:** Ayarlar > Altyazılar > dil (örn. English). Yerel yapay zekâ render sırasında çeviriyor;
  yapay zekâ yoksa orijinal altyazı + not (render asla düşmüyor). Çeviride küfürler de maskeleniyor.
- **3. Stiller:** 4 yeni stil (Pop, Neon, Daktilo, Etiket) + "Stilimi çeşitlendir": her klip farklı stil/yazı
  tipi/renk, marka kitinin renk tonu ve yazı tipi korunuyor. 3 OFL yazı tipi eklendi (Anton, Bebas Neue,
  Bangers; Türkçe harfler tamam).
- **4. Kolay başlangıç:** tur 4 adım (geçilebilir) + "Örneği dene": 104 sn'lik sentetik demo yayından
  (üçüncü taraf içerik yok) transkripsiyon/yapay zekâ olmadan klip. Örnek hiçbir yere yüklenemiyor.
- **5. YouTube:** bu PC'de gerçek test: bot kontrolü yoktu ama yt-dlp 2026.10.26 YouTube'un yeni oynatıcısında
  "n challenge" çözemiyordu, indirme düşüyordu. 2026.11.23 düzeltiyor, gereksinim yükseltildi. Bot kontrolü,
  eski indirme aracı ve giriş gerektiren video artık ayrı, net hatalar: tarayıcı oturumu (çerez) kullan,
  indirme aracını tek tıkla güncelle veya dosyayı bırak.
- **6.** League of Legends açıkken tam test paketi ve tarayıcı kontrolleri bu PC'de çalıştırılmadı (kural 5):
  hepsi CI'da koştu ve yeşil (ilk koşuda benim 2 hatam vardı, düzeltildi); etiket ondan sonra atıldı. Kurulum dosyası, web sitesi işi ve canlı site kontrolü de yeşil: site 1.2.78'i doğru sağlama değeriyle gösteriyor. Uygulaman çalışmıyordu, yeniden başlatılacak bir şey yoktu.


## Plan

0. Website always on the latest release (CI job + daily check + test), republish 1.2.77 now.
1. Caption vocabulary per game profile (+ "all games"), Whisper hints, fuzzy auto-correction, learn on
   one-tap fix. Turkish first.
2. Translated captions (burned): English captions on a Turkish clip with the local LLM; original stays an option.
3. More caption styles + "Vary my style" (rotate style / font / colors / animation between clips, within the brand kit).
4. First-run tour 4 steps (skippable) + a built-in sample project (result in under a minute, no own video).
5. YouTube link import: check the 2026 bot check; clear fix (browser sign-in cookies via yt-dlp, or drop the
   file); never fail silently.
6. Tests, 11 languages, layout / axe, CHANGELOG, release, CI green, flag removed, restart when idle.

Long jobs: none planned over a few minutes. The only CPU job is one Whisper run (CPU, small model) on the
~1-minute sample video to ship its transcript (about 1 minute, hard stop 10 minutes). Full test suite runs
with `-n 6` (about 10-15 minutes, hard stop 30 minutes), checked for a running game first.

## Decisions log

### 0. Website
- Cause: the site is built locally and published by hand (`docs/publish-site.sh`). 1.2.77 was released but the
  site was never rebuilt after the release assets existed, so it kept offering 1.2.76.
- The installer size was hard-coded (375 MB); it now comes from the release asset (stats.json "bytes", 380 MB for 1.2.77).
- `docs/site/release.json` (new): version, file names, URLs, SHA-256 and bytes the site offers. Machine-readable,
  so a checker doesn't have to scrape HTML.
- `docs/sitegen/check_release.py` (new, stdlib only): compares a built folder or the live URL with the newest
  GitHub release (version, both checksums, sizes, download link, Updates entry). Exit 1 on any difference.
- Publishing from CI: the first idea was a write deploy key on the site repo stored as a secret in the app repo.
  The session's safety check refused to create a new credential, so it was not done. Instead, with no new
  credential at all:
  - installer.yml gets a `website` job (after the installer + install.sh are attached): builds the site with
    `--stats --require-release` (real checksums / sizes of THIS release), checks it, and attaches
    `website-<v>.zip` to the release (the job's own token can write to its own release).
  - the site repo gets its own workflow (`docs/sitegen/site-repo/update.yml`, copied there by publish-site.sh),
    hourly + on demand: if the live site differs from the newest release it downloads that zip (public asset),
    refuses anything but site file types / paths with `..`, checks it, commits with its own token, then checks the
    live site (waits up to 15 min for Pages).
  - `.github/workflows/site-check.yml` (app repo, daily): the live site must match the newest release, else red.
  - So a release is live on the site within about an hour, and a stale site turns CI red within a day.
- Tests (`test_website.py`): the committed site offers VERSION (and this version's checksums when known, never
  another version's); the size comes from the release asset; check_release catches a stale site / wrong
  checksum / missing .sha256; the CI wiring exists; the site-repo script unpacks a fake release zip, keeps
  README/.github, and refuses a zip with a script in it.
- Republished now: live site = 1.2.77 (SHA-256 2243ce43...), checked with check_release against the live URL.
  The site repo workflow ran once by hand: green ("site already offers 1.2.77").
- Downloads counter ignores `website-*.zip`.

### 5. YouTube import (checked first: it decides how urgent it is)
- Real test on this PC (2026-11-28) with a public Creative Commons video (Big Buck Bunny), yt-dlp 2026.10.26 +
  Node: the lookup worked but YouTube's "n challenge" could not be solved (player changed:
  `a.addOnDisposeCallback is not a function`), so only a few formats were left and the download failed with
  "Requested format is not available". No "Sign in to confirm you're not a bot" on this connection.
- yt-dlp 2026.11.23 (+ yt-dlp-ejs 0.8.0) downloads the same video fine (5-second test download, 116 KB).
  -> minimum raised to `yt-dlp[default]>=2026.11.23`; the updater reinstalls packages when the requirements
  change, so installed apps get it with the update.
- The old error text was wrong for the bot check: any "sign in" message was called "age-restricted, private or
  members-only". Now three clear cases, each with a code the UI can act on (see below).
- Codes: `yt_bot_check` (bot check / HTTP 429 / PO token), `yt_tool_outdated` (n challenge, signature,
  "Requested format is not available", 403), `yt_cookies_failed` (the browser's cookies couldn't be read: Chrome /
  Edge lock and encrypt them; Firefox works best), `login_required` (age-restricted / private / members-only, checked
  before the bot markers because "Sign in to confirm your age" contains "sign in to confirm"), `download_failed`.
- Fixes offered in the import error box (Easy home, Queue) and Settings > YouTube links: browser sign-in
  (`ytdlp_cookies_browser`, yt-dlp `cookiesfrombrowser`) or a cookies.txt (`ytdlp_cookies_file`, Netscape format,
  this PC only); "Update the download tool" (`pip install -U yt-dlp[default]` into the app's own Python, then the
  loaded yt-dlp modules are dropped so the next import uses the new code, no restart; refused while a download runs);
  "Drop the video file instead". Cookies are used for YouTube links only (strict host check, tested against
  `youtube.com.evil.example`); ClipShift never stores or sends them anywhere else.
- Job errors now carry the error's `code` (they only had message + hint).

### 1. Caption vocabulary (`vocab.py`)
- Sources: your lists (`caption_vocab` {"all", "<game id>"}), the title glossary, the game profile's names
  (terms, games.json, LoL champion names when the icons were downloaded), profile phrases and built-in slang
  (`assets/vocab/tr.json`, `en.json`: slang + Turkish Whisper misspellings of English gaming words, exact only).
- Whisper hints: faster-whisper `hotwords` (mlx: initial prompt), your words first, then names, max ~600 chars.
  **Measured:** with slang in the hints, Whisper wrote "EZ, OK" for a spoken "Okay, okay" and "hands guns" for
  "hands" on the sample. Without slang: exact. So slang is never a hint, only a spelling source.
- Correction (inside `proof.fix_words`, so preview, render and the Easy sheet agree; your own retyped word wins):
  exact (folded) match, a "sound key" (ph=f, y=i, j=c, double letters...) so "reina" = "Reyna" and "fantom" =
  "Phantom", one-letter-off fuzzy for names only, Turkish endings kept with the apostrophe a name needs.
  Guards: never towards slang, never a common word of the language (wordfreq zipf >= 2.5; a sound-alike match
  is allowed up to 4.0: Turkish wordfreq lists "reina" at 3.26), 3-letter words exact only.
- Game for a project without reading the transcript: your choice, the cached detection, else title / Kick category.
- One-tap fix: an unknown word goes into that game's list (no game: the glossary, as before).

### 2. Translated captions
- Existing pieces reused: `analyze.translate_clip` (local LLM, cached per clip in highlights.json) and
  `subtitle_lang`. New: the render translates when the translation is missing (`prepare_translation`), falls back
  to the original captions with `captions_note: translation_failed`, and masks swears in the translation.
- Easy: Settings > Captions > Caption language ("As spoken" default). Pro: English is always in the subtitle
  language list (translated on render).

### 3. Caption styles + Vary my style (`edit/captionlook.py`)
- New styles in `clips.build_ass`: pop (one word, bounce, tilt, every other word in the highlight), neon (blurred
  glow layer + crisp layer), typewriter (lpha transform per word at its start), boxed (BorderStyle 3 label).
  Checked by rendering frames with libass (fonts really load, Turkish letters fine).
- Fonts: Anton, Bebas Neue, Bangers (OFL, licence texts in assets/fonts, listed in the app's licences). Lilita One
  was rejected (no Turkish letters). None has Cyrillic, so ru/ar/zh/ja keep the system font. Clip renders now pass
  `fontsdir` with a copy of the bundled fonts.
- Vary: 8 looks; the clip's place in the project (by start time) + a project hash picks one, so neighbours always
  differ and a re-render gives the same look. Brand kit on: brand font kept, highlight only changes shade (same hue).
  Off by default (no surprise re-renders for existing users). The live preview draws the chosen base style; it does
  not show the per-clip variation (the render does).

### 4. Easy start
- Tour: 4 steps (drop, find, sample, pro); skippable as before. Also fixed: Portuguese "Um clipe" -> "Um clique".
- Sample: `docs/demo/make_sample.py` (first 2 rounds of the synthetic demo, 104 s, 854x480, 2.0 MB) + its Whisper
  transcript shipped in `assets/sample/`. The sample runs the normal Easy pipeline but skips transcription, AI
  titles, the voice pass and the strict swear check; it can never be uploaded (`sample.refuse_publish` in Easy
  upload and multi-platform publish, full-video upload off, no auto-publish / phone cards).

### Release
- First CI run on main (before the tag): 2 failures, both mine. (1) The Whisper-hints test asked for model "small",
  which macOS's plan chooser doesn't offer: the test now stubs the plan. (2) Layout: the new "Vary my style"
  checkbox made the Pro render panel 20 px too wide in Turkish (378 > 358): that checkbox row now wraps.
- Second CI run: all green (backend on Windows / Ubuntu / macOS, layout matrix 4 shards, axe, preview = render,
  browsers, audits). Tag v1.2.78 only after that.
- Installer workflow: build + silent install smoke test + install.sh + **Publish the website** green;
  website-1.2.78.zip on the release. The site repo workflow (started by hand instead of waiting for the hourly
  run): "site updated to 1.2.78", live check green (SHA-256 15848370...). The whole automatic chain works.
- Owner's app: no ClipShift server was running (ports 8000-8010), so there was nothing to restart.
- The owner played League of Legends during the release: no full test suite / browser checks on this PC
  (rule 5); only small targeted tests at idle priority, everything else in CI.
