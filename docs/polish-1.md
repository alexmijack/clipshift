# Polish 1 (1.2.81): one job, done well

<!-- REPORT-TR -->

## Kısa rapor (Türkçe)

**Amaç:** video bırak → klipler → kontrol et / düzenle → paylaş. Yolda gereksiz bir şey kalmasın.
**Sonuç:** 1.2.81 bu tek işe odaklandı. Altı hata düzeltildi, gereksiz ekstralar kaldırıldı ya da ana yoldan taşındı.
Hiçbir hesaba bir şey yayınlanmadı. Projelerine, kliplerine, geçmişine ve ayarlarına dokunulmadı.

### Tut / taşı / kaldır

| Özellik | Karar |
|---|---|
| Video bırakma / link, klip bulma, altyazı + bip, başlık ve açıklama, düzenleme, paylaşım ekranı, çöp kutusu | **Tut** (ana yol) |
| Yükleme geçmişi | **Tut**, Kitaplık'ta sekme oldu (Klipler / Yükleme geçmişi) |
| Güncellemeler, fotoğraf slayt gösterisi, arayüz dili | **Taşı**: sağ üstteki küçük "…" menüsüne |
| Temalar | **Sadeleştir**: Klasik, Okyanus, Yüksek karşıtlık + vurgu rengi. Shark Sign → Klasik, ayrıntılı renkler gitti |
| Yükleme istatistikleri, canlı işaretler, hareketli grafikler, çevrilmiş altyazılar | **Yerinde** (ana yolda değiller; Ayarlar / Kitaplık) |
| Pro mod (kuyruk, istatistik, stüdyo, takvim) | **Tut**, Pro anahtarının arkasında. Kuyruk / İstatistik / Stüdyo "…" menüsünde |
| Bekleme mini oyunu | **Kaldır**: klip işiyle ilgisi yoktu, her ekranda yükleniyordu |
| Açılış (kanca) A/B testi + YouTube Analytics izni | **Kaldır**: az kullanılıyordu, ek Google izni istiyordu. Uygulama artık yalnızca `youtube` iznini istiyor. Kanca puanı duruyor |
| Yayın Kuyruğu | **Kaldır**: Paylaş'ın yanında ikinci bir kuyruktu, kendi günlük sınırları vardı. Gönderileri bir kez yükleme geçmişine aktarıldı |
| Sahip kota sayfası, ortak havuz sayacı, "ortak günlük havuz" etiketi | **Kaldır**: teknik sayılar |
| Ana ekrandaki sarı Instagram şeridi, "bekleyen yükleme" rozeti, "Klipleri bul" düğmesi, slayt gösterisi kartı | **Kaldır** (şerit sadece Kitaplık'ta) |
| Oyun hata ayıklama sayfası | **Kaldır** |

### Düzeltilen hatalar

1. **Başlıklarda küfür:** başlık, açıklama ve etiketlerde küfür gizleniyor; eski kliplerde de (yüklenirken, paylaşım
   ekranında ve yükleme anında). Gerçek veride "AMANAK" → "AM*NAK".
2. **"KILL" → "KİL'L":** İngilizce oyun sözcükleri ve BÜYÜK HARFLİ sözcükler bozulmuyor. Gerçek veride bulunan
   "KİLLERİ" de artık "KILL'LERİ".
3. **Paylaşım durumu:** aynı videonun başka projesinden paylaşılan klip "paylaşıldı" görünüyor. viktor penta:
   önce 11 paylaşılmadı / 0 paylaşıldı, şimdi 7 / 4 (yükleme geçmişiyle aynı).
4. **Günlük sınırlar:** ClipShift'in kendi günlük sınırları ve "ertesi güne taşındı" yazıları kalktı. Sadece
   YouTube'un gerçek yükleme sınırı duruyor.
5. **Eski projeler açılınca yeniden yapılıyordu:** gerçek veride 11 projenin hepsini açınca 1.2.80 yaklaşık 50 klip
   yapmaya başladı. 1.2.81 hiçbir iş başlatmadı, hiçbir klip dosyası değişmedi. (İki neden vardı: "eski ayarla
   yapılmış" klipler yeniden yapılıyordu, ve Pro'da / tam video için yapılmış projeler Kolay modda ilk kez açılınca
   tüm klipleri yapıyordu.)
6. **Ayarlar donuyor:** test kopyasında da gerçek verinin kopyasında da **yeniden üretilemedi** (sayfa ~3 sn'de
   sakinleşiyor, uzun görev yok). Bulunan tek gerçek yük düzeltildi: bir iş çalışırken sayfa saniyede birkaç kez
   baştan çiziliyordu. Tekrar donarsa: `node frontend/scripts/settings-perf.mjs <adres>` o anda çalıştır.

Çalışma sırasında yakalanan iki yan hata da düzeltildi: Yardımlı yükleme (TikTok) bitince kaldırılan kuyruğa
yazmaya çalışıp "başarısız" diyordu. Paylaşım panosunun stili de üst çubuktaki kaldırılan etiketle birlikte
gidiyordu (ikisi de yayından önce testlerle yakalandı).

### Nasıl doğrulandı

- Gerçek veri: ayarlarının ve projelerinin **gölge kopyası** (hesap anahtarları ve tarayıcı profilleri hariç,
  kaynak videolar salt okunur bağlantı, tüm platform adresleri kapalı), yeni kodla ve 1.2.80 ile ayrı ayrı açıldı.
  Gerçek klasörlere hiç yazılmadı.
- Golden path (bırak → klipler → paylaş, gerçek Whisper): geçti, 200 sn. Tüm testler, yerleşim (216 görünüm),
  erişilebilirlik (156 görünüm), önizleme ve tarayıcı kontrolleri: geçti.

### Önce / sonra (yapay demo verisiyle; gerçek ekranlar yüzünü ve kanalını gösterdiği için repoya konmadı)

| | 1.2.80 | 1.2.81 |
|---|---|---|
| Ana ekran | ![önce](polish-1/before-home.png) | ![sonra](polish-1/after-home.png) |
| Proje / paylaşım | ![önce](polish-1/before-project.png) | ![sonra](polish-1/after-project.png) |
| Kitaplık | ![önce](polish-1/before-library.png) | ![sonra](polish-1/after-library.png) |
| "…" menüsü | (yoktu) | ![sonra](polish-1/after-more-menu.png) |

## Decision log (written while working, unattended)

Goal: drop a video -> clips -> check / edit -> share. Bug fixes and simplification only (feature
freeze). Nothing is published to the owner's accounts, no project / clip / history / settings data is
deleted (old settings keys are left in config.json and simply ignored).

### Feature inventory: keep / move / remove

| Feature | Decision | Why |
|---|---|---|
| Import: file drop, link (YouTube / Twitch / Kick), recording folder (watch) | **keep (core)** | the first step of the one job |
| Clip finding (transcribe, signals, LLM picks, non-kill moments, talk profile) | **keep (core)** | the product |
| Captions + bleeps + swear check (bleep report, strict check, voice pass) | **keep (core)** | needed for safe posting |
| Caption words per game / corrections | keep (core, inside captions) | captions must be right |
| My-style titles + descriptions | **keep (core)**, fixed (first person, no swears) | the text that goes out |
| Clip editing (trim, captions, edit sheet, Pro editor, transcript editor) | **keep (core)** | "check / edit" step |
| Share sheet: YouTube automatic, TikTok / Instagram assisted, Upload manually | **keep (core)** | the last step |
| Upload history | **keep (core)**, moved into Library (tab) | "did I post this?" |
| Trash (30 days) | **keep (core)** | safe deletes |
| Updates (release history) | **move** -> small "..." menu | not part of the daily job |
| UI language switch in the top bar | **move** -> "..." menu (home keeps one big switch) | one language control per screen |
| Photo slideshow | **move** -> "..." menu (was a button on Create) | extra, not the main path |
| Themes / personalization | **move/trim**: Settings only, 3 presets (Classic, Ocean, High contrast) + accent; own colours and Shark Sign removed (Shark Sign -> Classic) | fewer choices |
| Upload stats | **move** -> Library > History | numbers, not a daily step |
| Live markers (hotkey, "clip it", !clip) | **move** -> Settings > More | extra |
| Motion graphics (on/off) | **move** -> Settings > More | extra |
| Translated captions | **move** -> Settings > More / clip edit sheet | extra |
| Pro mode (Library, Publish list/calendar, Queue, Studio, Best-of, Stories) | keep behind the Pro switch; Stats -> "..." menu | power users |
| Channel monitoring (Kick / Twitch / YouTube), Autopilot, phone approval, LAN | keep in Settings (off by default) | automation users rely on it |
| Cover studio, my-voice dub, study cards, visualizer, music | keep (Pro / clip edit), unchanged | not on the main path already |
| Waiting mini game ("Beklerken oyna") | **remove** | toy, not part of the job; loads code and a dock on every screen |
| Hook A/B test + YouTube Analytics (yt-analytics.readonly scope) | **remove** | half-used; needs an extra Google permission; the predicted hook stays as the normal hook |
| Owner quota view (Cloud Console link setting) | **remove** | developer tool inside the user app |
| Shared-pool counter (prepared, always off) | **remove** | dead code |
| "Shared daily pool" pill in the top bar | **remove** | technical term on every screen; quota shows only in the share screen when it matters |
| Publish queue / Yayın Kuyruğu (folder for an outside uploader, own per-day limits and next-day rollover) | **remove** | duplicate queue next to the share sheet + assisted upload; source of the leftover daily-limit rules |
| TikTok "safe posts a day" cap + next-day rollover texts | **remove** | 1.2.68 already said "no daily limit"; leftovers confused (bug A4) |
| Yellow "Instagram posts waiting" strip + "N uploads waiting" badge on Create | **remove from Create** (pending items live in Library) | no nagging |
| "Find clips" button | **remove** (drop / pick starts at once; a link starts with Enter or its small Start button) | one less step |
| Game debug page (#/p/<id>/game, linked from Pro project) | **remove** | debug page reachable from the normal UI |

### Bugs (section A)

| # | Bug | Cause | Fix |
|---|---|---|---|
| A1 | Swears in titles / descriptions / hashtags | only captions were checked; the LLM text and stored titles of old clips were not | one mask for every text that goes out (title, description, hashtags), at load time, in the share sheet and again in the upload path; test with the real Viktor-style lines |
| A2 | "KILL" -> "KİL'L" | the Turkish suffix / casing rules ran on English game words and ALL-CAPS words | English game vocabulary and ALL-CAPS words are left alone (no apostrophe, no re-casing); found in the real data too: "KİLLERİ" (Turkish upper-casing) -> "KILL'LERİ" (`style.fix_caps_terms`, also at load time); a Turkish word like "acele" is never split ("ace'le") |
| A3 | Share status ignored the upload history | status came only from the clip's own project | `history.match_posts`: the same video + same moment in another project, or a re-made clip, counts as shared |
| A4 | Daily limits and "next day" rollover | leftovers of the 1.2.68 change (TikTok safe-posts cap, one full video a day, publish queue per-day limits, planner texts) | all removed in code and in the 11 languages; only YouTube's real upload quota stays (it is Google's rule) |
| A5 | Old projects re-render on open | two causes: (1) opening re-made clips whose settings hash changed; (2) found in the real data: a project made in Pro mode / for a full video, opened in Easy mode for the first time, made all its clips (11 projects opened -> ~50 renders in 1.2.80) | (1) `keep_existing`: a clip with a video is never re-made on open; (2) opening resumes renders only for projects Easy made itself (`easy.json` `created_at`); other projects play the moment from the stream and Share makes the video. Real data: 0 jobs, 0 clip files changed |
| A6 | Settings page freezes the browser | **not reproduced** (see below) | the page no longer re-renders on every job update; measuring tool added |

**A6 details.** Measured with the fixture server (Edge, CDP Performance metrics, CPU profile) and with the
real app's endpoints: Easy and Pro Settings open fast (longest task about 130 ms in Pro), scrolling is
smooth, every endpoint answers under 0.4 s except `/api/setup` (1.3 s) and `/api/llm` (1.0 s, Pro only),
which load in the background and do not block the page. One real cost was found: the whole Settings
page subscribed to the job list, which the server sends up to 4 times a second, so it re-rendered all
sections while a job ran. That subscription now lives in a small `BenchmarkWatcher` component. A
`content-visibility` CSS change was tried and dropped (no measurable gain). Dev tool:
`node frontend/scripts/settings-perf.mjs <url>`. If the freeze comes back, run it on the real app while
it happens.

### UI and removals (sections B and C)

- B1: top bar = Create, Library, Settings, Pro switch, theme and a small "..." menu (Upload history,
  Photo slideshow, Updates with its "New" dot, the UI language; in Pro also Queue, Stats, Studio). Library
  has two tabs: Clips and Upload history. The "shared daily pool" pill is gone.
- B2: the yellow Instagram strip shows only on the Library pages; no "uploads waiting" badge on Create.
- B3: home = one big language switch, the drop zone / link field (small arrow button, or Enter), the
  content type chip with a visible label ("Auto detect" is labelled "Content type"); no "Find clips" button;
  the lede names Shorts, TikTok and Instagram Reels. The content language is in the share sheet's More options.
- B4: clip cards: small status badge, one Share button (always the main button), "Upload manually" as a
  small link, the full title on hover.
- B5: description prompts ask for first person with the Viktor example; a description in the third person
  ("the streamer...", "yayıncı...") is sent back to the model once (`titles.style.person_problem`). Fixed
  template lines of the user's own style are not forced into first person. TikTok / Instagram never get
  "#Shorts" (already true, checked).
- B6: plain words in normal screens (YouTube quota texts, verification note, markers hint, tour).
- C: deleted files went with `git rm` (they stay in git history). Settings keys of removed features are
  left in config.json and ignored; Shark Sign theme -> Classic, own colours dropped (accent stays); the
  publish queue's posts are copied once into the upload history.
- Docs: the `yt-analytics.readonly` scope is removed from the site (11 languages), the privacy policy, the
  verification guide, the own-client guide, the demo captions and how-it-works.

### Found while verifying (fixed before the release)

- The assisted upload (TikTok / Instagram) still wrote to the removed publish-queue calendar after "posted"
  and so ended as "failed" (serial test `test_assisted_upload`). The call is gone.
- `share.css` was imported only by the removed top-bar uploads pill: the share board lost all its styles.
  Imported globally again; new test `test_every_stylesheet_is_still_imported` (the layout check did not see it).
- The layout fixture wrote upload-history posts for every clip; since A3 the history counts, so no clip was
  left to share. The fixture now shares only the first half.
- The Photo slideshow card was still on the Easy home and the Pro library: removed (the "..." menu has it).

### How it was verified in the real app

The owner's app was not running. Starting it on the real folders could run scheduled posts or autopilot, so the
checks ran on a **shadow copy** (scratchpad): settings + projects copied, every token / key / browser profile left
out, source videos hard-linked (read only), publish / live loops off, every platform address pointed at a dead
port. The same copy was opened with 1.2.80 (a temporary git worktree) for the "before" numbers. Nothing was
written to the real folders and nothing was published. Screenshots in this report come from the synthetic layout
fixture (the real ones show the owner's face and channel).

