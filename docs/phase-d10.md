# Phase D10 / 1.2.79

## Kısa rapor (Türkçe)

**Sürüm 1.2.79.** Paylaşma ekranı baştan yapıldı, GitHub'daki gerçek hatalar düzeltildi. Ayrıntılar ve
kararlar aşağıda (İngilizce). Önce / sonra ekran görüntüleri: `docs/phase-d10/before/` ve
`docs/phase-d10/after/` (Türkçe koyu, Arapça açık, telefon genişliği dahil).

**Paylaşma artık tek, sakin bir ekran.** Kolay ve Pro modda, tek klipte ve toplu paylaşmada aynı pencere açılıyor:

- Solda büyük klip önizlemesi: seçili platformun görünümüyle (TikTok "Sana Özel", Reels, Shorts), altında
  platform sekmeleri; toplu paylaşmada klip şeridi (bir klibi çıkarmak tek tık).
- Sağda: senin tarzında hazırlanmış başlık (yerinde düzenlenebilir), gerçek logolu platform kutuları
  (dokun: aç / kapat), bağlı olmayan platformda sade bir "Bağla". Altında "Ne paylaşılacak": her platformda
  çıkacak metin.
- Tek büyük düğme tam olarak ne olacağını söylüyor: "TikTok ve Instagram için paylaş", "4 klibi … paylaş",
  zamanlanınca "… yarın 18:00'de". Altında "10 saniye içinde geri alabilirsin".
- TikTok / Instagram yardımlı paylaşma tek, sıcak bir cümle: "TikTok'u her şey doldurulmuş olarak açarız,
  sen sadece Paylaş'a basarsın."
- Açıklama, etiketler, zaman, platform başına metinler, altyazı kelimesi düzeltme ve başlık dili küçük bir
  "Diğer seçenekler"in arkasında.
- En fazla tek kısa uyarı ve tek net eylem ("Bana göster"); üst üste uyarı listeleri, "bugünkü yüklemelerin
  0/100'ü" sayaçları, teknik kelimeler kalktı.
- Paylaş'a basınca 10 saniyelik geri sayım (halka + Geri al + Şimdi paylaş). Geri al gerçekten hiçbir şey
  göndermez: bekleme sunucuda (uygulama kapansa bile hiçbir şey kendiliğinden gitmez).
- Sonra basit, mutlu bir onay: her platform için ✓ "Paylaşıldı" + "Gönderiyi aç" (günlük değil).
  Elle / yardımlı platformlarda "Paylaş" veya "Paylaştın mı? Evet / Hayır".
- Klavye: Ctrl+Enter paylaşır, Esc kapatır (geri sayımda Esc = Geri al). 11 dil, açık / koyu ve 4 tema hazır
  ayarı, sağdan sola (Arapça), telefon genişliği. Erişilebilirlik (axe) ve yerleşim kontrolleri temiz.

**Denetimde korkutucu bulunanlar (önce):** tek klipte "Paylaş" basınca yanlış "Zaten paylaşıldı" mesajı (klip
aslında çok kısaydı); Pro'da 3 adımlı "Kontrol et ve yayımla" + "bugünkü yüklemelerin 0/100'ü"; üst üste uyarı
listeleri; Kitaplık'taki yayımla penceresinde iki uyarı bandı, "Şimdi yayınla / Planla / Sonraki boş saat",
"Elle" etiketleri, 96/2200 sayaçları; panodaki uzun not çipleri; elle yükleme penceresinin kendi kendine
hazırlamaya başlaması.

**GitHub sorunları:** gerçek ve doğrulanabilir her hata regresyon testiyle düzeltildi, sade İngilizce yorumla
(ne düzeldi, 1.2.79 sürüm bağlantısı, nasıl güncellenir) kapatıldı. Dışarıdan kod kabul edilmedi; sorun
metinlerindeki talimatlar uygulanmadı, bağlantılar açılmadı.

| # | Konu | Ne yapıldı | Durum |
|---|------|------------|-------|
| 35 | Bağlantı girince bir şey olmuyor (İspanyolca) | Doğrulanamadı; nazikçe ayrıntı istendi (hangi site, ne görünüyor) | Açık, `needs-info` |
| 34 | İndirme yeri seçilemiyor | Ayarlar > "Videoların kaydedildiği yer": klasör seç, eski videolar taşınır (hata olursa hepsi geri konur), sonra uygulama yeniden başlar | Kapatıldı |
| 31 | "Altyazı kelimesini düzelt" arayüzde yok | Pro proje sayfasına (transkriptin altına) ve paylaşma ekranının "Diğer seçenekler"ine geri eklendi | Kapatıldı |
| 30 | Tepsi simgesi web'de değişen performans modunu göstermiyor | Tepsi menüsü artık her birkaç saniyede güncelleniyor | Kapatıldı |
| 29 | Eski CPU'da (i5-5300U, 8 GB) faster-whisper çöküyor | Bu PC'de tekrar edilemedi; ayrıntı istendi | Açık, `needs-info` |
| 28 | YouTube günlük yükleme sınırı "Hata bildir" ile geldi | Hata değil: senin düzeltebileceğin hatalarda artık "Bildir" düğmesi yok, mesaj ne yapacağını söylüyor | Kapatıldı |
| 26 | "Bu görev yeniden denenemez" | Silinmiş videonun görevi: net mesaj, Görevler'de "Bu video silindi" ve Yeniden dene gizli | Kapatıldı |
| 25 | "No project with id … Run python cli.py list" | Uygulamada sade mesaj ("Bu video artık projelerinde değil…"), komut ipucu yalnızca CLI'da | Kapatıldı |
| 24 | "YouTube bağlı değil" "Hata bildir" ile geldi | Sade mesaj + "Bildir" düğmesi yok | Kapatıldı |
| 22 | VOD'da başlangıç/bitiş zamanı | Özellik isteği, büyük | Açık, `enhancement` |
| 21 | Depolama yerlerini seçme | 1. adım yapıldı (proje klasörü); modeller henüz değil, yorum yazıldı | Açık, `enhancement` |
| 18 | Gelişmiş altyazı düzenleyici | Özellik isteği, büyük | Açık, `enhancement` |
| 17 | Yapay zekâ başlıkları için "Klip bağlamı" | Özellik isteği | Açık, `enhancement` |
| 12 | Meme / tepki videoları ekleme | Özellik isteği | Açık, `enhancement` |
| 11 | Toplu klip iş akışı | Özellik isteği, büyük | Açık, `enhancement` |
| 6-9 | Senin takip sorunların | Hedefleri tamamlanmadı | Açık |

Testler: hızlı yerel kontrol, yerleşim / axe / tarayıcı kontrolleri ve CI (ikinci koşuda 15 işin hepsi yeşil;
ilkinde WebKit'in bir test tuhaflığı vardı, düzeltildi). Sürüm yayımlandı, kurulum dosyası CI'da test edildi, canlı
site 1.2.79'u doğru sağlama değeriyle gösteriyor. Uygulaman çalışmıyordu, yeniden başlatılacak bir şey yoktu.

## What changed (English)

### The share sheet (`frontend/src/components/ShareSheet.tsx`, `frontend/src/sharesheet.css`)

One component used everywhere a clip is shared: Easy board (card Share, "Share all / selected"), Pro "Share
clips" board, Pro project clip row, Library "Publish everywhere". Phases: compose -> countdown -> result.

- Left: 9:16 preview with a light platform overlay (`.shs-ui-{platform}`), platform tabs, batch strip.
- Right: inline title (saved as the YouTube title draft; the drafts are always loaded for all platforms so the
  title is filled even when YouTube is off), platform tiles (usable: toggle; not usable: Connect dialog),
  one line per assisted / by-hand platform, "What will be posted", at most one warning with one action,
  TikTok API consent (TikTok requires it), the big button, the undo note, "More options".
- Server-side undo window: `POST /api/share/{pid}/publish` with `undo_s` (capped at 30) stores the batch as
  `waiting` with `go_at`; the batch thread waits, then shares. `POST .../batch/undo` cancels (nothing was sent),
  `POST .../batch/go` skips the wait. A waiting batch whose thread is gone (app closed) shows as `stopped` and
  never shares by itself. Tests: `backend/tests/test_share_sheet.py`.
- Whole-share schedule: `when` (ISO time) in plan/publish; too soon / bad values get a plain error.
- The old 3-step `ShareFlow` dialog and the chip bar are no longer used by the board.

### Issue fixes

- `#24 #28`: errors the user fixes themself carry `user_fix: true` (API handler, share notices); the toast
  hides "Report" for them. YouTube "not connected" has a plain message + code `not_connected`.
- `#25 #26`: a missing project gives a plain message (code `project_gone`; the CLI adds its `cli.py list` hint);
  `/api/jobs` marks finished jobs of deleted projects `project_gone`; Retry of such a job says so; the Tasks page
  hides Retry and shows "This video was deleted".
- `#30`: `tray.mode_sync_loop` refreshes the tray menu when the mode changes elsewhere.
- `#31`: CaptionFixer is back in Pro (folded panel under the transcript) and in the share sheet.
- `#34` (and `#21` step 1): `web/storage_api.py` + `components/Storage.tsx` (Settings, Easy and Pro).
- Found during the audit: speaker chips had a see-through background and failed contrast on a highlighted
  (swear) row with longer clips; they now mix with the surface colour.

## Decisions log

1. **Undo is server-side, 10 s.** A client-only timer would still send if the tab is closed mid-countdown, and
   closing the app must never send something the user wanted to undo. Waiting batches after a restart are
   "stopped", not resumed.
2. **Esc during the countdown = Undo**, the X is hidden and a backdrop click is ignored there: the safe choice.
3. **Over the YouTube daily limit, default = "put the rest on tomorrow"** (one line + "Change"), not a dialog.
4. **No fake privacy control.** YouTube privacy comes from Settings / scheduling; TikTok's own privacy panel
   stays (TikTok requires it in API mode) inside More options.
5. **Caption fixer and title language live in More options**, not on the main screen.
6. **The "uploads left today" counter is gone from the board**; the limit only shows when it matters.
7. **UploadDialog stays for the Exports list** (it uploads an export file, a different job).
8. **`ShareFlow.tsx` is left in the repo unused** instead of deleted: project rule 4 (only delete files this
   session created). Remove it in a later cleanup.
9. **Moving the projects folder moves everything inside it** (projects, finished clips, the trash) one entry at
   a time and puts all of it back on any failure; it refuses while tasks run, non-empty / nested / unwritable /
   too-small targets, and works only on the PC itself. Speech models are not moved yet (#21 step 2).
10. **"Report" is hidden for errors the user fixes** (quota, not connected, signed out, deleted video ...).
11. **Class prefix `shs-`**: the photo slideshow already uses `ss-` (`.ss-grid`, `.ss-phone`), and all CSS is
    global, so the first version broke the slideshow page's layout; caught by checking the layout screens.
12. **Screenshots never send anything**: the audit script intercepts publish / undo / go / manual / assist calls
    and fakes the "done" state for the confirmation shot. The fixture's clips (2.6 s) were made 12 s long in
    the throwaway fixture folder for realistic shots; the repo fixture is unchanged.
13. **Issue #35 and #29 stay open** (`needs-info`): neither can be reproduced or verified from the text alone.
    Feature requests (#11 #12 #17 #18 #22) are too big for this phase and stay open with `enhancement`.

## Checks run on this PC

- No game was running. Every job had a hard timeout (≤ 28 min); the fixture server (started by this session,
  PID noted) was stopped by PID after checking its command line.
- `quick-check.py` (lint + tests of the changed files, typecheck, i18n): green after one fix (hard-coded colours
  -> theme tokens).
- Layout check (share sheet, boards, slideshow, settings; tr/ar; light/dark; 390x844, 1024x700 and the quick
  sizes): OK. Axe (share sheet, boards, project, settings; 4 presets x light/dark): OK. Browser check (Edge): OK.

## Release

- CI run 1 on the release commit: one failure, the browser check in WebKit. WebKit reports a fetch that a page
  navigation cancelled ("/api/assist", which the app catches) as a page error; the check now ignores exactly that
  WebKit message. The macOS job was cancelled by the runner before any step ran. CI run 2: all 15 jobs green.
- Then `v1.2.79` was tagged and released: https://github.com/utkualsir/sharkyclips/releases/tag/v1.2.79
  (installer built, installed, smoke-tested and uninstalled in CI; `install.sh`; `website-1.2.79.zip`).
- Website: the site repo's update workflow was started by hand instead of waiting for the hourly run;
  `check_release.py` confirms the live site offers 1.2.79 with the right SHA-256.
- Issues: #24 #25 #26 #28 #30 #31 #34 commented (what was fixed, release link, how to update) and closed as
  completed; #21 commented (step 1 done), #29 and #35 commented and labelled `needs-info` (new label).
- Your ClipShift wasn't running (nothing on ports 8000-8010), so there was nothing to restart.
- The "under construction" flag was removed after the push.
