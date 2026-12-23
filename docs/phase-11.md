# Phase 11 (1.2.82): clip boundaries and editing

<!-- REPORT-TR -->

## Kısa rapor (Türkçe)

**Amaç:** klip sınırları doğru olsun (tepki kesilmesin), klip uzatılıp kısaltılabilsin, tam videodan elle klip
yapılabilsin, hiçbir yol platform süre sınırını aşmasın. Polish-1'den kalan 8 madde de kapandı.

### Faz 11

| Madde | Ne yapıldı |
|---|---|
| A. Akıllı son-kuyruk | Büyük andan sonra konuşma / gülme sürdükçe (2 sn'den kısa duraklarla) klip devam ediyor ve bir sonraki doğal sessizlikte bitiyor; cümle asla yarıda kesilmiyor. En fazla +30 sn, platform sınırı içinde. Yapay zekâ sınır düzeltmesi bu kuyruğu geri kesmiyor. |
| B. Zaman çizelgesi | Kartta "…" → "Uzat / kısalt" (paylaşım ekranında da). Başlangıç / bitiş tutamaçları, orijinal sınırların dışına tam videodan uzatma, tutamaçlar klavyeyle de (±0,5 / Shift ±5 sn), anında önizleme (kaynak videodan 9:16, render yok), kaydedince yalnızca o klip yeniden yapılıyor. |
| C. Elle klip | Proje sayfasında "Kendi klibini yap": tam videodan aralık seç → aynı akış (başlık, altyazı, bip, düzen, render, kart). Proje işleri sürerken yapılırsa render işler bitince başlıyor (Pro projelerde de). |
| D. Platform sınırları | Tek yer: `shortsfmt.clip_limits()` (Shorts 180, TikTok 600, Reels 900 → en kısası 180 sn). Otomatik kesim, son-kuyruk, yapay zekâ sınır düzeltmesi, tek dokunuş düğmeleri, zaman çizelgesi, elle klip, eski kayıtlı kırpmalar ve render hepsi bununla sınırlı. Zaman çizelgesi sınırda duruyor ve kısa bir uyarı gösteriyor. |

### Polish-1 artıkları

1. Ana ekrandaki "8 yükleme seni bekliyor" rozeti kaldırıldı. O 8 kayıt aslında zaten YouTube'a yüklenmiş, projesi
   silinmiş kliplerdi; artık "duran" sayılmıyor (veriye dokunulmadı). Gerçekten duran yüklemeler yalnızca Kitaplık >
   Yükleme geçmişi'nde: neden + tek düzeltme düğmesi (yeniden dene / yeniden bağlan / klibi aç).
2. Kitaplık'taki Instagram şeridi ve Otopilot satırı kaldırıldı.
3. Planlama gizlendi: "Planlandı" sekmesi, "Yüklemeleri otomatik planla", Otopilot'un "en iyi saatlerine planlanır"
   adımı, telefon botunun "Planla" düğmesi. Eski kayıtlar silinmedi (eski istekler "şimdi" olarak çalışıyor).
4. "Elle yükle" Paylaş'ın yanındaki "…" menüsüne taşındı.
5. Kart resmi = paylaşılacak videonun gerçek ilk karesi (render edilmeden önce: kaynak videonun klip başı).
6. Kitaplık'tan açılan klipte üst menüde Kitaplık seçili kalıyor, geri bağlantısı Kitaplık'a dönüyor.
7. Hesaplar: Meta otomasyonu kapalıyken Instagram'da yanlış 24 saat sayısı, "Geliştirme modu" yazısı ve "Meta
   uygulamamı onayladı" kutusu yok; TikTok başlığı moda göre (Destekli / yarı otomatik); "şifreli saklanıyor"dan
   sonraki fazla virgül gitti.
8. Başlık kalitesi: yanlış duyulmuş / ağız formları ("DİYEREKSİN", "NE DENECEZ", "NOLDUKI", "-yom") başlığa
   giremiyor; alıntıdaki sözcükler sözlükte yoksa alıntı yapılmıyor; istemde "dilbilgisine uygun standart Türkçe"
   kuralı. "KORKUYA YANDI" gibi anlamca tuhaf ama sözcükleri doğru ifadeler kurallarla yakalanamıyor: onlar için
   istem ve düzeltme adımı devrede.

### Nasıl doğrulandı

- **viktor penta, gerçek proje:** pentakill klibi (c01) yeni motorla yeniden yapıldı: 2006,67–2044,27 sn (37,6 sn)
  → 2006,67–2063,49 sn (56,8 sn). Eklenen kısım: "penta attın … 9-12 oldum penta'dan sonra … 4-12 değil kanka 4-12
  hee" (arkadaşın K/D/A ile dalga geçmesi); sonraki konuşma 39 sn sonra başlıyor. Bip kontrolü geçti (5 bip).
  Önce gerçek verinin gölge kopyasında eski (1.2.81) ve yeni motor karşılaştırıldı: aynı 11 klip, yalnızca sonlar uzadı
  (+17 / +8,4 / +4 / +1,9 sn). Eski dosyaların yedeği alındı; başka hiçbir proje / klip değişmedi.
- **Golden path** (bırak → gerçek Whisper → klipler → zaman çizelgesinde bitişi 5 sn uzat → yeniden render → sahte
  YouTube'a paylaş): geçti, 315 sn.
- **Yeni testler:** son-kuyruk (konuşma / gülme sürerken kesmiyor, cümleyi bitiriyor, sessizlikte duruyor, sınırda
  bitmiş cümleye dönüyor), orijinal sınırların dışına uzatma, elle klip (render + kart + ilk sıra, işler sürerken
  sonradan render), platform sınırı (düzenleme, elle klip, tek dokunuş, eski kırpmalar, son-kuyruk, /api/meta),
  poster = render edilmiş videonun ilk karesi (piksel karşılaştırması), duran yüklemeler, başlık kalitesi (3 gerçek
  bozuk başlık).
- **Tüm testler** (paralel + seri), ruff, 11 dil, yerleşim (1296 görünüm), erişilebilirlik (174 görünüm; yeni "…"
  menüsü, zaman çizelgesi ve "Kendi klibini yap" pencereleri dahil), önizleme, tarayıcı ve kişiselleştirme
  kontrolleri: geçti. 400 sn'lik projede zaman çizelgesi 3:00'da durup uyarı gösterdi, kaydedilen aralık 180 sn.

