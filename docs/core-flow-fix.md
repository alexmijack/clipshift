# Core flow fix (1.2.80): "I dropped a video and nothing happened"

## Kısa rapor (Türkçe)

**Ne bozuktu?** Kolay modda bir video bırakınca (ya da dosya seçince) video ekrandan kayboluyor, proje
açılmıyor, ilerleme ve hata görünmüyordu. Sunucu aslında videoyu alıyor ve işliyordu (04:13'teki
"seraphine support tek.mp4" bırakman `j413` olarak içe aktarıldı ve render edildi), ama sayfa bunu
hiç göstermiyordu. "Sunucu hiçbir şey yazmadı" görüntüsünün sebebi: sunucu her HTTP isteği için satır
yazmıyordu (uvicorn `warning` seviyesinde) ve o video zaten bir projeye sahip olduğu için yeni kart da
çıkmadı.

**Hangi sürümden beri?** Kolay modun kendisiyle geldi: **1.2.16, commit `3fe931e`**. git bisect
(1.2.16, 1.2.40, 1.2.60, 1.2.70, 1.2.76, 1.2.79 aynı betikle): iş geçmişi boş değilse hepsinde bırakılan
video kayboluyor; 1.2.79 sadece iş geçmişi tamamen boşken çalışıyor. "Eskiden çalışıyordu" hissinin
sebebi: 1.2.16'da "Son videolar" listesi bırakma alanının hemen altındaydı, yeni video orada
"Hazırlanıyor..." diye görünüyordu; sonraki sürümlerde araya eklenen satırlar listeyi ekranın altına itti.

**Neden?** `EasyHome.tsx` içindeki bir effect: "bekleyen iş canlı iş listesinde yoksa, unut".
Yükleme cevabı (iş numarası) her zaman canlı listenin (SSE, 0,25 sn'de bir) güncellemesinden önce
geliyor. Listede eski bir bitmiş iş olduğu anda (her gerçek kurulumda) yeni iş aynı karede
"unutuluyordu": dosya kayboluyor, ilerleme hiç açılmıyordu. Hata yok, kayıt yok.
İkinci yol: bırakma alanı olmayan sayfalarda tarayıcı videoyu kendisi açıp uygulamanın yerine koyuyordu.

**Ne düzeltildi?**
- Listede henüz olmayan iş artık doğrudan soruluyor (`GET /api/jobs/{id}`); sadece "böyle bir iş yok"
  cevabı onu bitirir, o da görünen bir mesajla. Bitince proje açılıyor; hata/iptal ekranda yazıyor.
- Kolay modda bırakmak/seçmek = başlat (ikinci tık yok).
- Uygulamanın her yerinde bırakma güvenli: tarayıcı videoyu açmıyor; alan dışına bırakılan video
  oluşturma ekranına (Kolay) ya da "Yeni proje" penceresine (Pro) gidiyor.
- Sessiz hata yok: içe aktarma / yazıya dökme / an bulma / analiz başarısız olursa her sayfada uyarı;
  yükleme hataları, kaybolan iş ve sayfa hataları uygulama kaydına yazılıyor.
- Kayıt: her içe aktarma adımı tek net satır (`Import: receiving / received / job jN queued / started /
  project ... ready`), her başarısız iş `Job failed: ...`. Zararsız WinError 10054 izleri susturuldu
  (yeniden başlattıktan sonra 0; eski kayıtta 2.895 tane).
- Ayrıca bulunan üç sessiz hata: (0) paylaşım ekranı (1.2.79) gönderileri ayrı bir iş parçacığında
  başlatıyordu ve "kullanıcı istedi" işareti kayboluyordu: bir klibi TikTok/Instagram için Atla'dıktan
  sonra yeniden paylaşınca hiçbir iş başlamıyor, 60 sn sonra "Preparing this post stopped" diyordu
  (gerçek uygulamada yakalandı, düzeltildi, gerçek uygulamada yeniden doğrulandı); (1) paylaşılacak klip başka bir işin arkasında sırada beklerken kart
  sadece "Hazırlanıyor" diyordu, artık "sıranı bekliyor, önünde N iş var" diyor; (2) kayıt klasörü
  izleyicide "Hiç atlama" (0 dk) ayarı 2 dk olarak okunuyordu, kısa kayıtlar atlanıyordu.
- Kalıcı koruma: "golden path" uçtan uca testi (gerçek sunucu, gerçek Whisper, Türkçe karakterli dosya
  adı, bırak -> proje -> klipler -> sahte YouTube'a paylaş). Her push'ta Windows CI'da çalışıyor ve
  sürüm iş akışında diğer tüm işler ona bağlı: çekirdek akış bozuksa sürüm çıkamaz. 1.2.79'da bu test
  "the drop did not open a project" diye düşüyor, 1.2.80'de geçiyor.

**Kanıt (gerçek uygulama, port 8000, senin ayarların; videolar geçici klasöre kopyalandı, orijinallere dokunulmadı):**

| Adım | Sonuç |
|---|---|
| Kolay mod, sürükle-bırak (`Easy sürükle bırak testi ığü.mp4`, 3 dk) | GEÇTİ: proje 1,6 sn'de açıldı, ilerleme göründü, 3 klip, senin tarzında başlıklar, bip: c01 1/1, c03 1/1, duyulan küfür 0 |
| Kolay mod, dosya seçici + uzun video (`uzun yayın testi 1 saat+.mp4`, 84,7 dk, 6 GB) | GEÇTİ: 48 sn'de yüklendi, proje açıldı, 4.251 kelime yazıya döküldü, 6 klip render edildi (başlıklarla). Yapay zekâ analizi 30 dk kuralı yüzünden 17/21'de durduruldu (tahmini toplam ~38 dk); hat buna rağmen klipleri bitirdi |
| Pro mod, kutunun dışına bırakma (`Pro mod testi ş ç.mp4`) | GEÇTİ: "Yeni proje" penceresi dosyayla açıldı, proje oluştu, kütüphanede kartı var |
| Bağlantıdan içe aktarma (kendi Short'un) | GEÇTİ: 12 sn'de açıldı; bozuk bağlantı net hata gösterdi ("This video is unavailable") |
| Kayıt klasörü (OBS) izleyici, "Kontrol et" | GEÇTİ (ayarlarını değiştirmemek için ayrı test sunucusunda), "Hiç atlama" hatası düzeltildikten sonra |
| YouTube'a GİZLİ paylaşım | GEÇTİ: https://youtu.be/ChxaUuXsjro privacy=private, hemen ardından uygulamanın "klibi ve gönderisini sil" ile silindi (deleted: ChxaUuXsjro, failed: yok); varsayılan ayarların aynen geri yüklendi |
| TikTok yardımlı yükleme (Paylaş'a basmadan) | KISMEN, tasarım gereği: Chrome (TikTok'a giriş yapılmış profil) "ClipShift Yardımcısı'nı kur (bir kez)" rehberini gösterdi, çünkü eklenti Chrome'a hiç eklenmemiş ("Paketlenmemiş öğe yükle" senin tek seferlik tıklaman). Edge'de Yardımcı 3 sn'de bağlandı ve gerçek TikTok Studio görevini aldı, sonra TikTok giriş sayfasında durdu (Edge profili giriş yapmamış; girişi ClipShift asla otomatik yapmaz). Doldurma + Paylaş'tan önce durma, gerçek Edge ile sahte TikTok Studio'ya karşı otomatik testlerde geçiyor. Hiçbir şey paylaşılmadı. **Senden:** Chrome'da Yardımcı'yı bir kez yükle (uygulamadaki rehber) ya da Edge profilinde TikTok'a bir kez giriş yap |
| Türkçe karakterli/boşluklu dosya adları | GEÇTİ (yukarıdaki tüm dosyalar) |
| "OBS en yeni kayıt" düğmesi | Uygulamada böyle bir düğme yok; en yakın yol kayıt klasörü izleyicisi (yukarıda) |
| Golden path testi (yerel) | GEÇTİ 82 sn; 1.2.79 kodunda "the drop did not open a project" ile düşüyor |

Kayıt (yeni satırlar, gerçek uygulamadan):

```
Page: import.picked {"name": "Easy sürükle bırak testi ığü.mp4", "mb": 184, "type": "video/mp4"}
Import: receiving Easy sürükle bırak testi ığü.mp4 (184 MB)
Import: received Easy sürükle bırak testi ığü.mp4 (184 MB)
Import: job j421 queued: Easy sürükle bırak testi ığü.mp4 (mode gaming, Easy)
Import: job j421 started: Easy sürükle bırak testi ığü.mp4
Import: job j421: project easy-surukle-birak-testi-igu-a72940d8 ready (3.0 min)
Job failed: import j432: Download failed: [youtube] zzzzzzzzzz0: This video is unavailable
```

Ekran görüntüleri: [bırakınca proje açılıyor](core-flow-fix/1-easy-drop-opens-project.png),
[klipler](core-flow-fix/2-easy-clips.png), [Pro: kutunun dışına bırakma](core-flow-fix/3-pro-drop-outside-box.png),
[bağlantı](core-flow-fix/4-link-import.png), [uzun video](core-flow-fix/5-long-video-picker.png),
[TikTok tek seferlik Yardımcı rehberi](core-flow-fix/6-tiktok-helper-guide.png).

Test projeleri (kisa-test, easy-surukle-birak, uzun-yayin, bu-oyuncu, pro-mod-testi) uygulamanın
çöp kutusuna taşındı (30 gün geri yüklenebilir); "tam videoyu YouTube'a yükle" hepsi için atlandı.

---

## Work log (English, unattended session 2026-12-03)

### 1. Reproduction on the owner's running app

- App: the installed git copy, `launch --tray` (port 8000, version 1.2.79, Easy mode), owner's real settings.
- The owner's drop at 04:13 ("seraphine support tek.mp4", 2.9 GB, 45 min): the server **did** receive it
  (job `j413` import, then shape + 6 renders). The video already had a project from 2026-11-28, so the
  import re-used it; no new card appeared in "Recent", and the Easy screen showed nothing.
- The server log has no line per HTTP request (uvicorn runs with `log_level="warning"`), so "the server
  logged nothing" did not mean "no request". Since 1.2.80 every import step writes a line (see 5).
- Reproduced with a 3-minute cut of a real recording (`kısa test çğüşöİ klip.mp4`, copied to a temp
  folder, the original only read), headless Edge driving the real app on port 8000:

  ```
  [3.64s] confirmed prompt                       (the "update in progress" question, rule 2)
  [3.94s] state {"working":false,"file":"kısa test çğüşöİ klip.mp4","uploadBar":true,...}
  [5.26s] response PUT /api/uploads?filename=k%C4%B1sa+test+...&easy=true 200
  [5.27s] state {"working":false,"file":null,"uploadBar":false,"error":null,"url":"/","pending":null}
  [67.38s] end url http://127.0.0.1:8000/          (never opened the project)
  ```

  Upload OK (200), import job `j421` done, transcription queued: the server worked. The page went back
  to an empty drop zone 10 ms after the upload answered, and never opened the project.

### 2. Root cause

`frontend/src/pages/EasyHome.tsx` (since 1.2.16, commit `3fe931e`, "Easy mode - drop a video"):

```ts
// A reload after the job left the list: forget it.
useEffect(() => {
  if (pending && jobs.length && !job) { writePending(null); setPending(null); }
}, [pending, jobs, job]);
```

After the upload answers, `pending` is set to the new job id. The live job list (`/api/events`, SSE)
is pushed by a loop that looks for changes every 0.25 s, so the list in the page does not contain the
new job yet. The upload handler (`async def api_upload`) answers on the event loop right after
`submit_import`, so the answer **always** arrives before the SSE update. With any finished job in the
list (`jobs.length > 0`, true on every install that has ever rendered or uploaded: finished
persistent jobs come back from `_queue.json`), the effect "forgot" the job in the same render: the
file vanished, the progress view never appeared, and the project never opened. No error, nothing in
the log.

Bisect (git worktrees of the tags, a throwaway home, the same drop script, headless Edge):

| version | empty job list | one finished job in the list |
|---|---|---|
| 1.2.16 | - | LOST |
| 1.2.40 | - | LOST |
| 1.2.60 | - | LOST |
| 1.2.70 | - | LOST |
| 1.2.76 | - | LOST |
| 1.2.79 | opens the project | LOST |
| 1.2.80 (fix) | opens the project | opens the project |

So the bug is not a recent regression of one commit: the faulty effect came with Easy mode itself
(1.2.16, `3fe931e`) and has lost every drop whenever the job history was not empty. Why it "used to
work": in 1.2.16 the "Recent videos" list sat right under the drop zone, so a new video appeared there
as "Preparing..." and could be clicked (screenshot in the bisect run). Later versions added the
language switcher, Photo slideshow, Connect my channel and the sample row between the drop zone and
that list, plus the banners at the top; on a laptop screen the list moved below the fold. In the
owner's 04:13 case the dropped video already had a project, so not even a new card appeared.

A second way to "lose" a drop (also fixed): pages without a drop zone (Easy project page, Easy
library, Settings, Easy home while it showed progress) did not cancel the browser's default, so a
video dropped there was opened by the browser itself and replaced the app.

### 3. Fix

- **EasyHome:** a job missing from the live list is asked for directly (`GET /api/jobs/{id}`, new) every
  2.5 s until the list has it; only a 404 ends it, and then with a visible message ("ClipShift lost
  track of this video... look under Recent videos"). Done -> the project opens; error / cancelled /
  done without project -> the message is shown on the create screen.
- **Drop or choose = start** (Easy): no second click on "Find clips". A second drop while one upload is
  still sending is ignored (the file stays shown).
- **App-wide drop guard** (`components/CoreFlowGuard.tsx`, mounted once): a file drag is allowed
  everywhere (the browser never opens the file); a drop that no zone took goes to the create screen
  and starts there (Easy), or opens Pro's "New project" dialog with the file filled in.
- **No silent failures:** a failed import / transcription / highlights / analysis shows a toast on every
  page (with "Open"), unless the create screen already shows it inline. Upload errors, a lost job and
  script errors are also written to the app log through `POST /api/client-log` (rate-limited, redacted).
- **Log:** one line per import step (`Import: receiving / received / job jN queued / started / project
  <id> ready`), `Job failed: <kind> <id> (<project>): <message>` for every failed job (before, a
  `ClipShiftError` was shown in the UI but never logged), `Job done: <kind> ...` for the core steps.
  The asyncio "WinError 10054 ... _call_connection_lost" traceback (a browser tab closing first) is
  dropped by `web/quietlog.py`; every other asyncio error still reaches the log.

### 4. Proof

Real app on this PC (port 8000, the owner's settings, Easy mode unless noted; every test video
was a copy in a temp folder, originals only read). Same table in Turkish at the top; details:

- Easy drop: project page after 1.6 s with progress; 3 clips; AI titles in the owner's style; bleeps
  c01 1/1, c03 1/1, audible swears 0.
- Picker + long video (84.7 min, 6 GB): uploaded in ~48 s; transcript 4,251 words to 5052 s; 6 clips
  rendered with titles. The LLM analysis (my test job) was stopped at the 30-minute rule at 17/21
  windows (estimated ~38 min in total); the pipeline still finished the clips. The voices step was
  also stopped once to let the YouTube test through.
- Pro: a drop next to the dialog's box opened "New project" with the file; project + library card.
- Link import: opened in 12 s; a bad link shows "This video is unavailable" (its pip hint is
  developer jargon: follow-up, not changed here).
- Recording-folder watcher: picked up after 26 s on a throwaway server, after the "Never skip" fix.
- YouTube PRIVATE: https://youtu.be/ChxaUuXsjro privacy=private, deleted right after by the app's
  "delete clip + its posts" (`deleted: ChxaUuXsjro, failed: []`); publish defaults restored exactly.
  The first try did not upload within 15 min: its export waited behind the long video's LLM job and
  the card said only "Preparing" (fixed: "Waiting for its turn: ... N other task(s) first").
- TikTok assisted: Chrome (logged-in profile) shows the one-time "Install the ClipShift Helper"
  guide (the Helper was never loaded into Chrome; "Load unpacked" is the owner's click by design).
  Edge (loads the Helper itself): the Helper connected and claimed the real TikTok Studio task in
  3 s, then stopped at TikTok's login (that profile is not logged in; ClipShift never automates the
  login). Filling up to Post and stopping there passes against the fake TikTok Studio with real Edge
  (`test_assisted_upload.py`). Nothing was posted. Found on the way: sharing a clip again after Skip
  started no job (the share batch thread lost the `jobs.explicit()` mark, so the Skip's tombstone
  blocked it) and failed 60 s later with "Preparing this post stopped"; fixed in `share._run_batch`,
  test `test_sharing_again_after_skip_really_starts_the_post`, re-checked on the real app (the task
  was claimed 3 s after the share).
- Test projects moved to the app's trash; their "full video to YouTube" (the owner's default) skipped.
- WinError 10054 tracebacks after the restart: 0 (2,895 in the old log).

### 5. Golden path test (never again)

`backend/tests/e2e/golden_path.py` + `frontend/scripts/golden-path.mjs`: the real server
(`cli.py serve`) on a throwaway home **whose job list already holds a finished job** (the condition of
this bug), a fake YouTube with a connected channel, headless Edge:
drop the built-in synthetic sample (renamed `Yayın testi ğüşİ çö.mp4`) on the Easy drop zone ->
the project page opens within 60 s and shows progress -> real Whisper -> highlights -> voices ->
strict swear check -> rendered clips -> cards with titles on the page -> no audible swear -> one
clip shared to the fake YouTube through the share sheet's call -> no failed job, the import log lines
present, no WinError 10054 noise. CI job "Golden path (drop -> clips -> share, Windows)" runs it on
every push (`windows-latest`); the release workflow (`installer.yml`) runs it first and every other
job (installer, install.sh, website) `needs:` it, so a broken core flow cannot be released.
Unit tests: `backend/tests/test_core_flow.py`.
