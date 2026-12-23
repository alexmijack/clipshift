"""The words of a video from photos (1.2.117, 1.2.118): titles, the short text at the start, description, hashtags, tags.

  plain()     always there, at once, without any AI: from the kind of video, the dates of the photos and their file names
  write()     free local models (Ollama on this computer, never a paid service): one looks at up to LOOK_AT photos and says
              what kind of video they make, the best writer on this computer writes in the content language: simple, only
              what can be seen. It writes more titles than are shown, so "Suggest other titles" answers at once. When
              anything goes wrong, the plain texts stay
  captions()  "Write the steps for me": a few words on every photo, only when the user asks for it
  final()     what is shown and posted: the user's own words first, then the written ones, then the plain ones; the line
              about the business ("For information ...") is part of the description

Which eyes: the app's own model when it can look at pictures, else another installed one that can, else a small free one
(SMALL_EYES), downloaded in the background without asking. There is never a made-up text at the start of the video: either
one that fits these photos, the user's own, or none.
"""

from __future__ import annotations

import base64
import io
import math
import re
from datetime import datetime
from typing import Callable

from . import config, slideshow as S
from .errors import ClipShiftError
from .project import Project

SMALL_EYES = "qwen3.5:2b"  # Apache-2.0, 2.7 GB, can look at pictures
LOOK_AT = 10
LOOK_SIDE = 448
TITLE_MAX = 70
SHOWN = 3

MONTHS = {
    "en": "January February March April May June July August September October November December",
    "tr": "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık",
    "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    "pt": "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro",
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
    "hu": "január február március április május június július augusztus szeptember október november december",
    "pl": "styczeń luty marzec kwiecień maj czerwiec lipiec sierpień wrzesień październik listopad grudzień",
    "ru": "январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь",
    "ar": "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر",
}
MONTHS_OF = {  # "12 September": another form of the word
    "pl": "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia",
    "ru": "января февраля марта апреля мая июня июля августа сентября октября ноября декабря",
}
DAY = {"en": "{m} {d}, {y}", "tr": "{d} {m} {y}", "es": "{d} de {m} de {y}", "pt": "{d} de {m} de {y}", "de": "{d}. {m} {y}",
       "fr": "{d} {m} {y}", "hu": "{y}. {m} {d}.", "pl": "{d} {m} {y}", "ru": "{d} {m} {y}", "ar": "{d} {m} {y}",
       "zh": "{y}年{n}月{d}日", "ja": "{y}年{n}月{d}日"}
MONTH = {"en": "{m} {y}", "tr": "{m} {y}", "es": "{m} de {y}", "pt": "{m} de {y}", "de": "{m} {y}", "fr": "{m} {y}", "hu": "{y}. {m}",
         "pl": "{m} {y}", "ru": "{m} {y}", "ar": "{m} {y}", "zh": "{y}年{n}月", "ja": "{y}年{n}月"}

# without a date / with {when}; "about" = with the user's own words or the files' names in {what}
PLAIN = {
    "en": {"titles": ["Lovely memories", "Our memories in {n} photos", "From our photo album"],
           "dated": ["Lovely memories, {when}", "{when} in {n} photos", "From our album, {when}"],
           "about": ["{what}", "{what} in {n} photos", "Memories: {what}"],
           "hook": "Lovely memories", "text": "{n} photos, one small story.", "tags": "memories photos family album"},
    "tr": {"titles": ["Güzel anılar", "{n} fotoğrafla anılarımız", "Albümümüzden kareler"],
           "dated": ["Güzel anılar, {when}", "{n} fotoğrafla {when}", "Albümümüzden, {when}"],
           "about": ["{what}", "{n} fotoğrafla {what}", "Anılarımızdan: {what}"],
           "hook": "Güzel anılar", "text": "{n} fotoğraf, küçük bir hikâye.", "tags": "anılar fotoğraf aile albüm"},
    "es": {"titles": ["Bonitos recuerdos", "Nuestros recuerdos en {n} fotos", "De nuestro álbum de fotos"],
           "dated": ["Bonitos recuerdos, {when}", "{when} en {n} fotos", "De nuestro álbum, {when}"],
           "about": ["{what}", "{what} en {n} fotos", "Recuerdos: {what}"],
           "hook": "Bonitos recuerdos", "text": "{n} fotos, una pequeña historia.", "tags": "recuerdos fotos familia album"},
    "pt": {"titles": ["Boas memórias", "Nossas memórias em {n} fotos", "Do nosso álbum de fotos"],
           "dated": ["Boas memórias, {when}", "{when} em {n} fotos", "Do nosso álbum, {when}"],
           "about": ["{what}", "{what} em {n} fotos", "Memórias: {what}"],
           "hook": "Boas memórias", "text": "{n} fotos, uma pequena história.", "tags": "memorias fotos familia album"},
    "de": {"titles": ["Schöne Erinnerungen", "Unsere Erinnerungen in {n} Fotos", "Aus unserem Fotoalbum"],
           "dated": ["Schöne Erinnerungen, {when}", "{when} in {n} Fotos", "Aus unserem Album, {when}"],
           "about": ["{what}", "{what} in {n} Fotos", "Erinnerungen: {what}"],
           "hook": "Schöne Erinnerungen", "text": "{n} Fotos, eine kleine Geschichte.", "tags": "erinnerungen fotos familie album"},
    "fr": {"titles": ["Beaux souvenirs", "Nos souvenirs en {n} photos", "De notre album photo"],
           "dated": ["Beaux souvenirs, {when}", "{when} en {n} photos", "De notre album, {when}"],
           "about": ["{what}", "{what} en {n} photos", "Souvenirs : {what}"],
           "hook": "Beaux souvenirs", "text": "{n} photos, une petite histoire.", "tags": "souvenirs photos famille album"},
    "hu": {"titles": ["Szép emlékek", "Emlékeink {n} fotóban", "A fotóalbumunkból"],
           "dated": ["Szép emlékek, {when}", "{when}, {n} fotóban", "Az albumunkból, {when}"],
           "about": ["{what}", "{what}, {n} fotóban", "Emlékek: {what}"],
           "hook": "Szép emlékek", "text": "{n} fotó, egy kis történet.", "tags": "emlékek fotók család album"},
    "pl": {"titles": ["Piękne wspomnienia", "Nasze wspomnienia na zdjęciach", "Z naszego albumu"],
           "dated": ["Piękne wspomnienia, {when}", "{when} na zdjęciach", "Z naszego albumu, {when}"],
           "about": ["{what}", "{what} na zdjęciach", "Wspomnienia: {what}"],
           "hook": "Piękne wspomnienia", "text": "Zdjęcia: {n}, jedna mała historia.", "tags": "wspomnienia zdjęcia rodzina album"},
    "ru": {"titles": ["Тёплые воспоминания", "Наши воспоминания, {n} фото", "Из нашего альбома"],
           "dated": ["Тёплые воспоминания, {when}", "{when}, {n} фото", "Из нашего альбома, {when}"],
           "about": ["{what}", "{what}, {n} фото", "Воспоминания: {what}"],
           "hook": "Тёплые воспоминания", "text": "{n} фото, одна маленькая история.", "tags": "воспоминания фото семья альбом"},
    "ar": {"titles": ["ذكريات جميلة", "ذكرياتنا في {n} صور", "من ألبوم صورنا"],
           "dated": ["ذكريات جميلة، {when}", "{when} في {n} صور", "من ألبومنا، {when}"],
           "about": ["{what}", "{what} في {n} صور", "ذكريات: {what}"],
           "hook": "ذكريات جميلة", "text": "{n} صور وحكاية صغيرة.", "tags": "ذكريات صور عائلة ألبوم"},
    "zh": {"titles": ["美好的回忆", "{n}张照片里的回忆", "来自我们的相册"],
           "dated": ["美好的回忆，{when}", "{n}张照片里的{when}", "来自我们的相册，{when}"],
           "about": ["{what}", "{n}张照片里的{what}", "回忆：{what}"],
           "hook": "美好的回忆", "text": "{n}张照片，一个小故事。", "tags": "回忆 照片 家人 相册"},
    "ja": {"titles": ["大切な思い出", "{n}枚の写真でふりかえる思い出", "わが家のアルバムから"],
           "dated": ["大切な思い出、{when}", "{n}枚の写真でふりかえる{when}", "わが家のアルバムから、{when}"],
           "about": ["{what}", "{n}枚の写真でふりかえる{what}", "思い出：{what}"],
           "hook": "大切な思い出", "text": "{n}枚の写真と小さな物語。", "tags": "思い出 写真 家族 アルバム"},
}

# the other kinds: three titles that are always true, three with the user's own words in {what}, a sentence, hashtags
KIND_PLAIN = {
    "steps": {
        "en": ("Step by step|How it is made|{n} steps from start to finish", "How to make it: {what}|{what}, step by step|{what}: start to finish",
               "Step by step, with {n} photos.", "handmade howto stepbystep"),
        "tr": ("Adım adım yapılışı|Baştan sona nasıl yapılır|{n} adımda kolay anlatım", "{what} nasıl yapılır|Adım adım {what}|Baştan sona {what}",
               "{n} fotoğrafla adım adım anlattık.", "adımadım elişi nasılyapılır"),
        "es": ("Paso a paso|Cómo se hace|{n} pasos de principio a fin", "Cómo se hace: {what}|{what}, paso a paso|{what}: de principio a fin",
               "Paso a paso, con {n} fotos.", "pasoapaso hechoamano tutorial"),
        "pt": ("Passo a passo|Como se faz|{n} passos do início ao fim", "Como se faz: {what}|{what}, passo a passo|{what}: do início ao fim",
               "Passo a passo, com {n} fotos.", "passoapasso feitoamao tutorial"),
        "de": ("Schritt für Schritt|So wird es gemacht|In {n} Schritten erklärt", "So geht es: {what}|{what}, Schritt für Schritt|{what}: von Anfang bis Ende",
               "Schritt für Schritt, mit {n} Fotos.", "schrittfürschritt handgemacht anleitung"),
        "fr": ("Étape par étape|Comment c'est fait|{n} étapes du début à la fin", "Comment faire : {what}|{what}, étape par étape|{what} : du début à la fin",
               "Étape par étape, en {n} photos.", "étapeparétape faitmain tuto"),
        "hu": ("Lépésről lépésre|Így készül|{n} lépés az elejétől a végéig", "Így készül: {what}|{what}, lépésről lépésre|{what}: az elejétől a végéig",
               "Lépésről lépésre, {n} fotóval.", "lépésrőllépésre kézimunka útmutató"),
        "pl": ("Krok po kroku|Jak to się robi|Od początku do końca", "Jak to zrobić: {what}|{what}, krok po kroku|{what}: od początku do końca",
               "Krok po kroku, zdjęcia: {n}.", "krokpokroku rękodzieło poradnik"),
        "ru": ("Шаг за шагом|Как это делается|От начала до конца", "Как это сделать: {what}|{what}, шаг за шагом|{what}: от начала до конца",
               "Шаг за шагом, {n} фото.", "шагзашагом своимируками урок"),
        "ar": ("خطوة بخطوة|كيف يُصنع|من البداية إلى النهاية", "طريقة العمل: {what}|{what} خطوة بخطوة|{what} من البداية إلى النهاية",
               "خطوة بخطوة في {n} صور.", "خطوةبخطوة عمليدوي شرح"),
        "zh": ("一步一步教你做|制作全过程|{n}个步骤从头到尾", "{what}怎么做|{what}，一步一步来|{what}全过程", "用{n}张照片一步一步讲解。", "手工 教程 步骤"),
        "ja": ("ステップごとに解説|作り方のすべて|{n}ステップで完成まで", "{what}の作り方|{what}をステップごとに|{what}ができるまで",
               "{n}枚の写真で順番に紹介します。", "作り方 手作り ハンドメイド")},
    "beforeafter": {
        "en": ("Before and after|From the first day to the last|See how it changed", "{what}: before and after|{what}, from start to finish|How we made it: {what}",
               "From the first day to the finished work, in {n} photos.", "beforeandafter work transformation"),
        "tr": ("Önce ve sonra|İlk günden son güne|Baştan sona değişim", "{what}: önce ve sonra|{what}, baştan sona|{what} böyle tamamlandı",
               "İlk günden bitmiş hâline, {n} fotoğrafta.", "öncesonra değişim işimiz"),
        "es": ("Antes y después|Del primer día al último|Así cambió", "{what}: antes y después|{what}, de principio a fin|Así se hizo: {what}",
               "Del primer día al trabajo terminado, en {n} fotos.", "antesydespues trabajo transformacion"),
        "pt": ("Antes e depois|Do primeiro ao último dia|Veja como mudou", "{what}: antes e depois|{what}, do início ao fim|Assim foi feito: {what}",
               "Do primeiro dia ao trabalho pronto, em {n} fotos.", "antesedepois trabalho transformacao"),
        "de": ("Vorher und nachher|Vom ersten bis zum letzten Tag|So hat es sich verändert", "{what}: vorher und nachher|{what}, von Anfang bis Ende|So entstand es: {what}",
               "Vom ersten Tag bis zum fertigen Ergebnis, in {n} Fotos.", "vorhernachher handwerk verwandlung"),
        "fr": ("Avant et après|Du premier au dernier jour|Regardez le changement", "{what} : avant et après|{what}, du début à la fin|Les étapes : {what}",
               "Du premier jour au résultat final, en {n} photos.", "avantapres travaux transformation"),
        "hu": ("Előtte és utána|Az első naptól az utolsóig|Így változott meg", "{what}: előtte és utána|{what}, az elejétől a végéig|Így készült: {what}",
               "Az első naptól a kész munkáig, {n} fotóban.", "előtteutána munka átalakulás"),
        "pl": ("Przed i po|Od pierwszego do ostatniego dnia|Zobacz, jak się zmieniło", "{what}: przed i po|{what}, od początku do końca|Tak powstało: {what}",
               "Od pierwszego dnia do gotowej pracy, zdjęcia: {n}.", "przedipo praca metamorfoza"),
        "ru": ("До и после|От первого дня до последнего|Посмотрите, как изменилось", "{what}: до и после|{what}, от начала до конца|Как это было: {what}",
               "От первого дня до готовой работы, {n} фото.", "доипосле работа преображение"),
        "ar": ("قبل وبعد|من اليوم الأول إلى الأخير|شاهدوا كيف تغيّر", "{what}: قبل وبعد|{what} من البداية إلى النهاية|هكذا أُنجز: {what}",
               "من اليوم الأول إلى العمل المنجز في {n} صور.", "قبلوبعد عمل تحول"),
        "zh": ("前后对比|从第一天到最后一天|看看变化有多大", "{what}：前后对比|{what}，从开始到完工|{what}是这样完成的", "{n}张照片，从第一天到完工。", "前后对比 施工 改造"),
        "ja": ("ビフォーアフター|最初の日から完成まで|こんなに変わりました", "{what}のビフォーアフター|{what}、完成までの記録|{what}ができるまで",
               "最初の日から完成までを{n}枚の写真で。", "ビフォーアフター 施工 変化")},
    "progress": {
        "en": ("Day by day|How it came together|From the first day until now", "{what}, day by day|{what}: from the first day until now|How {what} came together",
               "Day by day, in {n} photos.", "progress daybyday work"),
        "tr": ("Gün gün ilerleme|Adım adım ortaya çıktı|İlk günden bugüne", "{what}, gün gün|{what}: ilk günden bugüne|{what} böyle ilerledi",
               "Gün gün nasıl ilerlediğini {n} fotoğrafta görebilirsiniz.", "güngün ilerleme süreç"),
        "es": ("Día a día|Así fue tomando forma|Del primer día a hoy", "{what}, día a día|{what}: del primer día a hoy|Así avanzó: {what}",
               "Día a día, en {n} fotos.", "diaadia progreso proceso"),
        "pt": ("Dia a dia|Como foi ganhando forma|Do primeiro dia até hoje", "{what}, dia a dia|{what}: do primeiro dia até hoje|Assim avançou: {what}",
               "Dia a dia, em {n} fotos.", "diaadia progresso processo"),
        "de": ("Tag für Tag|So ist es entstanden|Vom ersten Tag bis heute", "{what}, Tag für Tag|{what}: vom ersten Tag bis heute|So ging es voran: {what}",
               "Tag für Tag, in {n} Fotos.", "tagfürtag fortschritt projekt"),
        "fr": ("Jour après jour|Petit à petit|Du premier jour à aujourd'hui", "{what}, jour après jour|{what} : du premier jour à aujourd'hui|L'avancement : {what}",
               "Jour après jour, en {n} photos.", "jouraprèsjour avancement projet"),
        "hu": ("Napról napra|Így állt össze|Az első naptól máig", "{what}, napról napra|{what}: az első naptól máig|Így haladt: {what}",
               "Napról napra, {n} fotóban.", "naprólnapra haladás munka"),
        "pl": ("Dzień po dniu|Tak to powstawało|Od pierwszego dnia do dziś", "{what}, dzień po dniu|{what}: od pierwszego dnia do dziś|Postępy: {what}",
               "Dzień po dniu, zdjęcia: {n}.", "dzieńpodniu postępy praca"),
        "ru": ("День за днём|Как это создавалось|С первого дня до сегодня", "{what}, день за днём|{what}: с первого дня до сегодня|Как шла работа: {what}",
               "День за днём, {n} фото.", "деньзаднём процесс работа"),
        "ar": ("يومًا بعد يوم|هكذا اكتمل العمل|من اليوم الأول إلى اليوم", "{what} يومًا بعد يوم|{what}: من اليوم الأول إلى اليوم|مراحل {what}",
               "يومًا بعد يوم في {n} صور.", "يومابعديوم مراحل عمل"),
        "zh": ("一天一天的变化|就这样慢慢成形|从第一天到今天", "{what}，一天一天的变化|{what}：从第一天到今天|{what}的进展", "{n}张照片记录每一天的进展。", "进展 记录 过程"),
        "ja": ("日ごとの記録|少しずつ形に|最初の日から今日まで", "{what}、日ごとの記録|{what}：最初の日から今日まで|{what}の進み具合",
               "日ごとの様子を{n}枚の写真で。", "記録 過程 進捗")},
    "product": {
        "en": ("Take a closer look|Every detail up close|Made with care", "{what}: a closer look|{what}, every detail up close|Meet {what}",
               "A closer look, in {n} photos.", "handmade smallbusiness newin"),
        "tr": ("Yakından bakın|Her ayrıntısıyla|Özenle hazırlandı", "{what}: yakından bakın|Her ayrıntısıyla {what}|Özenle hazırlanan {what}",
               "{n} fotoğrafla yakından bakın.", "ürün elemeği küçükişletme"),
        "es": ("Míralo de cerca|Cada detalle|Hecho con cariño", "{what}: míralo de cerca|{what}, cada detalle|Conoce {what}",
               "Míralo de cerca, en {n} fotos.", "hechoamano pequeñonegocio novedad"),
        "pt": ("Veja de perto|Cada detalhe|Feito com carinho", "{what}: veja de perto|{what}, cada detalhe|Conheça {what}",
               "Veja de perto, em {n} fotos.", "feitoamao pequenonegocio novidade"),
        "de": ("Ganz nah betrachtet|Jedes Detail|Mit Sorgfalt gemacht", "{what}: ganz nah betrachtet|{what}, jedes Detail|{what} im Überblick",
               "Ganz nah, in {n} Fotos.", "handgemacht kleinunternehmen neu"),
        "fr": ("Regardez de plus près|Chaque détail|Fait avec soin", "{what} : regardez de plus près|{what}, chaque détail|Découvrez {what}",
               "À voir de plus près, en {n} photos.", "faitmain petiteentreprise nouveauté"),
        "hu": ("Nézze meg közelről|Minden részlete|Gonddal készült", "{what}: nézze meg közelről|{what}, minden részlete|Bemutatjuk: {what}",
               "Közelről, {n} fotóban.", "kézzelkészült kisvállalkozás újdonság"),
        "pl": ("Zobacz z bliska|Każdy szczegół|Zrobione z troską", "{what}: zobacz z bliska|{what}, każdy szczegół|Poznaj: {what}",
               "Zobacz z bliska, zdjęcia: {n}.", "ręczniezrobione małafirma nowość"),
        "ru": ("Посмотрите поближе|Каждая деталь|Сделано с заботой", "{what}: посмотрите поближе|{what}, каждая деталь|Знакомьтесь: {what}",
               "Посмотрите поближе, {n} фото.", "ручнаяработа малыйбизнес новинка"),
        "ar": ("نظرة عن قرب|كل التفاصيل|صُنع بعناية", "{what}: نظرة عن قرب|{what} بكل التفاصيل|تعرّفوا على {what}",
               "نظرة عن قرب في {n} صور.", "صناعةيدوية مشروعصغير جديد"),
        "zh": ("近距离看一看|每一个细节|用心制作", "{what}：近距离看一看|{what}的每一个细节|认识一下{what}", "{n}张照片，近距离看细节。", "手作 小店 新品"),
        "ja": ("近くで見てください|細部まで|心をこめて作りました", "{what}を近くで|{what}、細部まで|{what}のご紹介", "{n}枚の写真で細部までご紹介します。", "ハンドメイド 小さなお店 新作")},
}

# what cameras, phones and chat apps write into file names: says nothing about the photo
NOISE = re.compile(r"^(img|image|images|dsc|dscn|dscf|pxl|mvimg|photo|photos|picture|pic|foto|fotos|fotoğraf|resim|whatsapp|"
                   r"screenshot|screen|ekran|görüntüsü|telegram|signal|received|fb|wa|at|am|pm|kopya|copy|edited|edit|scan|tmp|"
                   r"download|untitled|adsız|unnamed|file|bild|obraz|zdjęcie|the|ve|and|jpeg|jpg|png|heic)$", re.I)


# ===================================================================== without any AI


def _months(lang: str, of: bool) -> list[str]:
    return ((MONTHS_OF.get(lang) if of else None) or MONTHS.get(lang) or MONTHS["en"]).split()


def day_text(t: datetime, lang: str) -> str:
    return DAY.get(lang, DAY["en"]).format(d=t.day, n=t.month, m=_months(lang, True)[t.month - 1], y=t.year)


def month_text(t: datetime, lang: str) -> str:
    m = MONTH.get(lang, MONTH["en"]).format(n=t.month, m=_months(lang, False)[t.month - 1], y=t.year)
    return m[:1].upper() + m[1:]


def when_text(data: dict, lang: str) -> str:
    """The day, the month or the year of the photos, only from the camera's own date ("" = not known: a file's date is
    often just the day it was copied)."""
    days = []
    for p in S.active(data):
        if p.get("date_source") in ("exif", "name") and p.get("taken_at"):
            try:
                days.append(datetime.fromisoformat(p["taken_at"]))
            except ValueError:
                continue
    if not days or len(days) < len(S.active(data)) * 0.6 or min(days).year < 1950:
        return ""
    a, b = min(days), max(days)
    if a.date() == b.date():
        return day_text(a, lang)
    if (a.year, a.month) == (b.year, b.month):
        return month_text(a, lang)
    return str(a.year) if a.year == b.year else f"{a.year}-{b.year}"


def file_words(data: dict) -> str:
    """Words the user gave the files ("Antalya tatili 3.jpg"), when at least half of them have the same ones."""
    seen: dict[str, int] = {}
    live = S.active(data)
    for p in live:
        stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", str(p.get("name") or ""))
        words = [w for w in re.split(r"[\s_\-.,()\[\]]+", stem) if len(w) > 1 and re.fullmatch(r"[^\W\d_]+", w)]
        words = [w for w in words if not NOISE.match(w)]
        if words:
            key = " ".join(words[:5])
            seen[key] = seen.get(key, 0) + 1
    if not seen:
        return ""
    best = max(seen, key=lambda k: seen[k])
    if seen[best] < max(1, len(live) / 2) or len(best) < 4 or (len(live) > 1 and seen[best] < 2):
        return ""
    return best[:1].upper() + best[1:]


def plain(data: dict, lang: str) -> dict:
    kind = S.kind_of(data)
    n = len(S.active(data))
    what = S.clean_text(data.get("subject"), 60) or file_words(data)
    when = when_text(data, lang)
    if kind == "memory" or n < 2:
        words = PLAIN.get(lang) or PLAIN["en"]
        titles = [t.format(n=n, what=what, when=when) for t in words["about" if what else "dated" if when else "titles"]]
        if n == 1:  # "in 1 photos" never reads well
            titles = [titles[0], titles[2], words["titles"][0]]
        rest, text, tags = [t.format(n=n) for t in words["titles"]], words["text"], words["tags"].split()
    else:
        own, about, text, raw = KIND_PLAIN[kind].get(lang) or KIND_PLAIN[kind]["en"]
        rest, tags = [t.format(n=n) for t in own.split("|")], raw.split()
        titles = [t.format(n=n, what=what) for t in about.split("|")] if what else rest
    titles = list(dict.fromkeys([*(t[:1].upper() + t[1:] if lang != "tr" or t[:1] != "i" else "İ" + t[1:] for t in titles), *rest]))
    search = list(tags)
    if what:
        tags = [re.sub(r"[^\w]", "", what.lower().replace(" ", ""))[:30], *tags]
    return {"titles": titles[:SHOWN], "hook": S.clean_text(data.get("subject"), 40),
            "description": text.format(n=n) if n > 1 else titles[0], "hashtags": [t for t in tags if t][:4],
            "tags": [x for x in [what, when, *search] if x]}


# ===================================================================== what is shown and posted


def current(project: Project, data: dict) -> dict:
    """The written texts when there are any, else the plain ones."""
    lang = S.language_of(project, data)
    w = data.get("words") or {}
    if w.get("titles") and w.get("lang") == lang:
        return {**plain(data, lang), **{k: w[k] for k in ("titles", "hook", "description", "hashtags", "tags") if w.get(k)}}
    return plain(data, lang)


def final(project: Project, data: dict) -> dict:
    from . import slidebiz
    from .edit import brand
    from .titles import platformtext

    lang = S.language_of(project, data)
    t = current(project, data)
    own = data.get("own") or {}
    titles = t["titles"][:SHOWN]
    title = own.get("title") or titles[min(max(0, int(data.get("pick") or 0)), len(titles) - 1)]
    hashtags = own.get("hashtags")
    if hashtags is None:
        city = re.sub(r"[^\w]", "", slidebiz.load()["city"].lower().replace("i̇", "i"))  # people near it find the business
        hashtags = platformtext.youtube_hashtags([*t["hashtags"][:2], city, *t["hashtags"][2:]] if city else t["hashtags"],
                                                 lang, brand.channel_hashtags())
    about = slidebiz.line(lang)
    return {"titles": titles, "title": title, "description": own["description"] if own.get("description") is not None
            else f"{t['description']}\n\n{about}" if about else t["description"],
            "hashtags": ["#" + str(h).lstrip("#") for h in hashtags],
            "tags": own["tags"] if own.get("tags") is not None else t["tags"][:12],
            "language": lang, "ai": bool((data.get("words") or {}).get("titles"))}


def fresh(project: Project, data: dict) -> bool:
    """The written texts still belong to these photos (nothing to look at again)."""
    w = data.get("words") or {}
    return bool(w.get("titles")) and w.get("for") == S.set_digest(data) and w.get("lang") == S.language_of(project, data) \
        and w.get("subject", "") == S.clean_text(data.get("subject"), 60) and w.get("kind", "memory") == S.kind_of(data)


def more_titles(project: Project) -> bool:
    """The next titles that are written already. False = none left, they have to be written."""
    with S.lock(project):
        data = S.load(project)
        w = data.get("words") or {}
        rest = list(w.get("more") or [])
        if len(rest) < SHOWN:
            return False
        w["seen"] = (list(w.get("seen") or []) + list(w.get("titles") or []))[-60:]
        w["titles"], w["more"] = rest[:SHOWN], rest[SHOWN:]
        data["words"] = w
        data["pick"] = 0
        data["own"] = {k: v for k, v in (data.get("own") or {}).items() if k != "title"}
        S.save(project, data)
    return True


# ===================================================================== the local model


def eyes() -> tuple[str | None, bool]:
    """(the model that can look at pictures, is it installed). (None, False) = no Ollama on this computer."""
    from . import llm

    if config.get("llm_enabled") is False:
        return None, False
    if llm.server_version(1.0) is None and llm.ollama_exe() is None:
        return None, False
    llm.ensure_server()
    seeing = llm.vision_models()
    wanted = llm.choose_model()
    if wanted in seeing:
        return wanted, True
    for name in (llm.fast_model(), llm.DEFAULT_MODEL, SMALL_EYES, *seeing):
        if name in seeing:
            return name, True
    return SMALL_EYES, False


def writer(eye: str) -> str:
    """The best installed model for the texts: the one that looks is often a small one that can't write well."""
    from . import llm

    wanted = llm.choose_model()
    return wanted if wanted != eye and llm.has_model(wanted) else eye


def _pictures(project: Project, live: list[dict], places: list[int], side: int = LOOK_SIDE) -> list[str]:
    out = []
    for k in places:
        img = S.open_image(S.photos_dir(project) / live[k]["file"], side * 2)
        img.thumbnail((side, side))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        out.append(base64.b64encode(buf.getvalue()).decode())
    return out


def _spread(n: int, most: int) -> list[int]:
    k = min(most, n)
    return sorted({round(i * (n - 1) / max(1, k - 1)) for i in range(k)}) if n else []


KIND_SCHEMA = {"type": "object", "required": ["kind"], "properties": {
    "kind": {"type": "string", "enum": ["lesson", "building_or_repair", "slow_progress", "product", "people_or_trip"]}}}
KIND_NAMES = {"lesson": "steps", "building_or_repair": "beforeafter", "slow_progress": "progress", "product": "product", "people_or_trip": "memory"}


def _guess(model, look: dict, live: list[dict]) -> str | None:
    """What kind of video these photos make, from the notes about them and the days they were taken on."""
    days = sorted(p["taken_at"][:10] for p in live if p.get("date_source") in ("exif", "name") and p.get("taken_at"))
    span = (datetime.fromisoformat(days[-1]) - datetime.fromisoformat(days[0])).days if days else 0
    notes = "\n".join(f"{k + 1}. {x}" for k, x in enumerate(look.get("photos") or []))
    ask = (f"Notes about {len(live)} photos one person took, in order:\n{notes}\nAll together: {look.get('together') or ''}\n"
           f"{f'Taken over {span} days.' if span else ''}\n\nWhat do they show together? Choose one word.\n"
           "lesson = something small is being made by hand, step by step (knitting, sewing, cooking, craft)\n"
           "building_or_repair = a place or a big thing is being built, repaired, cleaned or changed (a pool, a house, a room, a car)\n"
           "slow_progress = one living thing grows or changes over weeks (a plant, a pet, a body)\n"
           "product = only finished things, shown on their own; nothing is being made in the photos\n"
           "people_or_trip = people, family, a party, a trip, nature, animals")
    return KIND_NAMES.get(model.json("You sort photo albums.", ask, KIND_SCHEMA, temperature=0, retries=1, num_predict=60).get("kind"))


LOOK_SCHEMA = {"type": "object", "required": ["photos", "together"], "properties": {
    "photos": {"type": "array", "items": {"type": "string"}}, "together": {"type": "string"}}}
WRITE_SCHEMA = {"type": "object", "required": ["titles", "hook", "description", "hashtags", "tags"], "properties": {
    "titles": {"type": "array", "items": {"type": "string"}, "minItems": 6, "maxItems": 10}, "hook": {"type": "string"},
    "description": {"type": "string"}, "hashtags": {"type": "array", "items": {"type": "string"}},
    "tags": {"type": "array", "items": {"type": "string"}}}}

LOOK_SYSTEM = "You describe photos in plain English. Only what can really be seen. Never guess names, places, ages or family ties."


def _look(model, pictures: list[str]) -> dict:
    n = len(pictures)
    ask = (f"These {n} photos are from one person's own photo album, in order. 'photos': for each photo, 4 to 10 plain words "
           f"about what it shows ({n} entries). 'together': one plain sentence about what the album is about.")
    return model.json(LOOK_SYSTEM, ask, LOOK_SCHEMA, temperature=0, retries=1, num_predict=900, images=pictures)


VOICE = {  # who writes, what about
    "memory": ("the way a kind grandparent or parent writes under their own photos for family and friends: warm, calm",
               "about the whole album or its nicest moment (the mood, the day, being together, nature, the animals)"),
    "steps": ("the way a friendly craft teacher writes about their own lesson: clear, helpful, calm",
              "about what is being made and that it is shown step by step (what you learn, how easy it is to follow, the finished piece)"),
    "beforeafter": ("the way an honest craftsman writes about a finished job: clear, proud, calm",
                    "about the work and its change from the first day to the finished result (name the thing that was built or repaired)"),
    "progress": ("the way somebody writes about a project that grows day by day: clear, calm",
                 "about the thing that grew and the days it took (name the thing)"),
    "product": ("the way the owner of a small shop writes about something they made or sell: friendly, honest",
                "about the product itself (what it is, what it looks like, what it is made of; name it)"),
}


def _system(lang_label: str, kind: str = "memory") -> str:
    return (f"You write in {lang_label}, {VOICE[kind][0]}, simple everyday words, correct grammar. Never loud advertising, never "
            "clickbait, no big words, no promises, no prices. You only write what the photo notes say; you never invent names, "
            "places, dates, numbers or who somebody is to somebody.")


def _task(lang_label: str, look: dict, *, n: int, when: str, subject: str, seen: list[str], style: str, kind: str = "memory") -> str:
    notes = "\n".join(f"- {x}" for x in look.get("photos") or [])
    lines = [f"A short video made of {n} of my own photos. Notes about the photos, in order:", notes,
             f"All together: {look.get('together') or ''}"]
    if look.get("cover"):
        lines.append(f"The cover of the video shows: {look['cover']}. The first title has to fit this cover.")
    if subject:
        lines.append(f"In my own words, the video is about: {subject}. Build the texts on this.")
    if when and kind == "memory":
        lines.append(f"Taken: {when} (use it in at most two titles).")
    if seen:
        lines.append("I did not like these titles, write clearly different ones: " + " | ".join(seen[-12:]))
    if style:
        lines.append(style)
    lines += [
        f"Write everything in {lang_label}:",
        f"titles: 9 different titles, 2 to 7 words each, at most 50 characters. Each one is a short natural phrase somebody would "
        f"really say {VOICE[kind][1]}. Only common words you are sure about; never a list of the things in the photos, never a "
        "literal description of one photo. Normal sentence case, no emoji, no hashtags, no quotation marks. They must not all "
        "start the same way.",
        "hook: 2 to 5 words shown on the first photo (at most 28 characters), no emoji. It has to name the thing this video is "
        "about; never a general phrase that would fit any video.",
        "description: one or two short sentences in the first person" + (", warm." if kind == "memory" else ", what the viewer sees."),
        "hashtags: 4 single words or joined words without spaces, the words people of this trade or hobby really use.",
        "tags: 8 short search phrases people would type to find such a video."]
    return "\n".join(lines)


def _style_line(lang: str) -> str:
    """The channel's own habits, only where they fit a quiet photo video (its length and its emojis)."""
    from .titles import profiles

    r = profiles.rules(lang)
    if r.get("source") != "channel":
        return ""
    return f"The titles of my channel are usually {r['len_lo']} to {r['len_hi']} characters long and have at most {min(1, r['emoji_max'])} emoji."


def _rules() -> dict:
    """Quiet titles: no shouting, whatever the language's gaming titles do."""
    from .titles import profiles

    return {**profiles.DEFAULT_RULES, "case": "normal", "emoji_max": 1, "double_ok": False}


TO_YOU = re.compile(r"(?!(?:altın|aydın|kadın|satın|odun|bütün|üstün)$)\w+[dt][ıiuü]n(?:[ıiuü]z)?", re.I)


def title_problem(text: str, lang: str) -> str | None:
    from .titles import locales, natural

    if lang == "tr" and TO_YOU.fullmatch(text.rstrip(" .!?").split(" ")[-1]):  # "... adım adım ördün": it was not the viewer
        return "it says the viewer did the work: say what we did or what can be seen"

    if not 4 <= len(text) <= TITLE_MAX:
        return "length"
    if "#" in text or re.search(r"https?:|[<>{}\[\]|]", text):
        return "marks"
    bad = natural.problems(text, lang, "title", _rules())
    if bad:
        return bad[0]
    return "language" if locales.wrong_language(text, lang) else None


def _clean_title(text: str, lang: str) -> str:
    from .titles import natural

    t = " ".join(str(text or "").split()).strip(" \"'“”„«»「」.")
    t = natural.tidy(t, lang, _rules())
    return t[:1].upper() + t[1:] if lang != "tr" else (t[:1].replace("i", "İ").upper() + t[1:])


def _words_of(text: str) -> set[str]:
    return {w.casefold() for w in re.findall(r"[^\W\d_]{3,}", text)}


def _different(a: str, b: str) -> bool:
    x, y = _words_of(a), _words_of(b)
    if not x or not y:
        return a.casefold() != b.casefold()
    return len(x & y) / min(len(x), len(y)) < 0.67


def _good_titles(raw: list, lang: str, seen: list[str]) -> list[str]:
    from .titles import natural

    out: list[str] = []
    old = {s.casefold() for s in seen}
    cand = [_clean_title(t, lang) for t in raw]
    ok = [t for t in cand if t and t.casefold() not in old and title_problem(t, lang) is None]
    ok.sort(key=lambda t: natural.penalty(t, lang, _rules()))  # stable: the model's own order inside one value
    for t in ok:
        if all(_different(t, x) for x in out):
            out.append(t)
    for t in ok:  # alike ones only at the end ("Suggest other titles")
        if t not in out:
            out.append(t)
    return out


JUDGE = (
    ("You are a strict {lang} copy editor. A small AI wrote short {lang} titles for somebody's own photo video, and many of them are "
     "clumsy, wrong or make no sense. Read the title word by word. Is every word correctly spelled and correctly inflected, does "
     "the whole title make clear sense, and would a native speaker really write exactly this under their own photos? If any answer "
     "is no, or you are not sure: NO. Answer with one word: YES or NO."),
    ("Photo notes:\n{notes}\n\nYou check one {lang} title for a video of these photos. Does it say one clear and logical thing, "
     "without claiming something the notes do not show (a wrong animal, food, person or event), and without strange or poetic "
     "word combinations nobody says? If unsure: NO. Answer with one word: YES or NO."))
JUDGE_MIN = 0.6
HASH_JUDGE = ("You check one {lang} hashtag for a video about: {about}. Is it one real, correctly spelled {lang} word or a common "
              "joined phrase that people really use as a hashtag for exactly this? If unsure: NO. Answer with one word: YES or NO.")
TAG_JUDGE = ("You check one {lang} search phrase for a video about: {about}. Is every word a real, correctly spelled {lang} word, and would "
             "somebody who types exactly this into a search box want to see this video? If unsure: NO. Answer with one word: YES or NO.")
STEP_JUDGE = ("You check one {lang} caption a craft teacher puts on one photo of a step by step video about: {about}. Is every word a "
              "correct, common {lang} word of this craft, and does the caption make clear sense on its own? If unsure: NO. Answer with "
              "one word: YES or NO.")


def judge(model, titles: list[str], look: dict, label: str) -> list[float]:
    """How natural and true every title is (0..1), from the same local model, one title at a time."""
    from .titles.quality import SCORE_NO, SCORE_YES, _logit

    notes = "\n".join(f"- {x}" for x in look.get("photos") or [])
    out = []
    for t in titles:
        marks = []
        for system in JUDGE:
            p = model.yes_prob(system.format(lang=label, notes=notes), t, SCORE_YES, SCORE_NO)
            if p is None:
                return [1.0] * len(titles)  # an older Ollama can't say: the rules have checked them
            marks.append(_logit(p))
        out.append(1 / (1 + math.exp(-sum(marks) / len(marks))))
    return out


def _script_ok(text: str, lang: str) -> bool:
    """A single Latin word in a language with its own letters is English here ("nature" under a Japanese video)."""
    from .titles import locales

    return lang not in locales.SCRIPTS or bool(locales.SCRIPTS[lang].search(text))


def generic_hook(text: str, lang: str) -> bool:
    """ "Lovely memories", "Step by step": it would fit any video, so it says nothing."""
    plain_ones = [*PLAIN.get(lang, PLAIN["en"])["titles"], *(t for k in KIND_PLAIN.values() for t in (k.get(lang) or k["en"])[0].split("|"))]
    words = _words_of(text)
    return any(words and words <= _words_of(t.replace("{n}", "")) | COMMON.get(lang, set()) for t in plain_ones)


COMMON = {"en": {"our", "the", "memories", "moments", "beautiful", "happy", "day", "special"},
          "tr": {"anılar", "anılarımız", "anı", "güzel", "mutlu", "anlar", "unutulmaz", "özel", "günler", "hatıralar", "bizim", "gün"},
          "de": {"erinnerungen", "schöne", "momente", "unsere"}, "es": {"recuerdos", "momentos", "bonitos", "nuestros"},
          "fr": {"souvenirs", "moments", "beaux", "nos"}, "pt": {"memórias", "momentos", "nossas", "boas"}}


def _write(model, look: dict, *, lang: str, n: int, when: str, subject: str, seen: list[str], kind: str = "memory") -> dict:
    from . import languages
    from .titles import locales, natural

    label = languages.prompt_name(lang)
    found: dict = {}

    def check(d: dict) -> list[str]:
        found["titles"] = list(dict.fromkeys([*found.get("titles", []), *_good_titles(d.get("titles") or [], lang, seen)]))
        if len(found["titles"]) >= SHOWN:
            return []
        why = {title_problem(_clean_title(t, lang), lang) for t in d.get("titles") or []} - {None}
        return [f"only {len(found['titles'])} usable titles. Problems: {'; '.join(sorted(str(x) for x in why)) or 'too much alike'}"]

    d = model.json(_system(label, kind), _task(label, look, n=n, when=when, subject=subject, seen=seen, kind=kind,
                                                style=_style_line(lang) + craft_words(f"{look.get('together')} {subject}", lang)),
                   WRITE_SCHEMA, temperature=0.7, retries=2, num_predict=1100, check=check)
    marks = judge(model, found["titles"], look, label)
    about = f"{look.get('together') or ''} {subject}"
    certain = craft_title(about, lang, kind)
    good = [t for t, m in sorted(zip(found["titles"], marks, strict=True), key=lambda x: -x[1]) if m >= (0.9 if certain else JUDGE_MIN)]
    shown: list[str] = []
    for t in good:  # the best three that are not alike
        if len(shown) < SHOWN and all(_different(t, x) for x in shown):
            shown.append(t)
    good = [*shown, *(t for t in good if t not in shown)]
    if certain and certain not in good[:2]:  # one of the three is always right, and the first one when the model isn't very sure
        at = SHOWN - 1 if good and max(marks) >= 0.97 else 0
        good = [*good[:at], certain, *good[at:]]
    out = {"titles": good[:SHOWN], "more": good[SHOWN:], "marks": {t: round(m, 2) for t, m in zip(found["titles"], marks, strict=True)}}
    hook = S.clean_text(_clean_title(d.get("hook"), lang), 60)
    if 2 <= len(hook) <= 32 and not generic_hook(hook, lang) and not locales.wrong_language(hook, lang) and not natural.problems(hook, lang, "title", _rules()) \
            and judge(model, [hook], look, label)[0] >= 0.75:
        out["hook"] = hook
    desc = " ".join(str(d.get("description") or "").split())[:400]
    if desc and not natural.problems(desc, lang, "description", _rules()) and not locales.wrong_language(desc, lang) \
            and judge(model, [desc], look, label)[0] >= 0.88:
        out["description"] = natural.tidy(desc, lang, _rules())
    raw_tags = [h for h in d.get("hashtags") or [] if not locales.foreign_hashtag(str(h).lstrip("#"), lang) and _script_ok(str(h), lang)]
    tags = [re.sub(r"[^\w]", "", str(h).replace(" ", "")) for h in raw_tags]
    tags = [h for h in dict.fromkeys(tags) if 2 < len(h) <= 30 or lang in ("zh", "ja") and h]
    from .titles.quality import SCORE_NO, SCORE_YES

    sure = []
    for h in tags[:8]:  # a small model likes to make up words here
        said = model.yes_prob(HASH_JUDGE.format(lang=label, about=look.get("together") or subject), h, SCORE_YES, SCORE_NO)
        if said is None or said >= 0.7:
            sure.append(h)
    crafts = craft_tags(about, lang) if kind != "memory" else []
    sure = [*crafts, *(h for h in sure if h.lower() not in crafts)]
    if kind != "memory":
        sure += [t for t in (KIND_PLAIN[kind].get(lang) or KIND_PLAIN[kind]["en"])[3].split() if t not in sure]
    out["hashtags"] = sure[:5]
    words = [t for t in dict.fromkeys(" ".join(str(x).lstrip("#").split()) for x in d.get("tags") or [])
                   if 2 <= len(t) <= 40 and _script_ok(t, lang) and not locales.wrong_language(t, lang)][:8]
    ok = [(t, model.yes_prob(TAG_JUDGE.format(lang=label, about=look.get("together") or subject), t, SCORE_YES, SCORE_NO)) for t in words]
    out["tags"] = list(dict.fromkeys([*crafts, *(t for t, said in ok if said is None or said >= 0.8)]))
    return out


def _eyes_ready(stage: Callable[[str, float | None], None]) -> str:
    from . import llm

    name, there = eyes()
    if name is None:
        raise ClipShiftError("The free AI on this computer isn't set up.", code="no_ai")
    if not there:
        stage("slideshow_model", None)
        llm.pull_model(name, lambda _m, f: stage("slideshow_model", f))
    return name


def write(project: Project, *, again: bool = False, on_stage: Callable[[str, float | None], None] | None = None) -> dict:
    """The job: look at the photos (once per set of photos), say what kind of video they make, write the texts. Raises when
    there is no model; whatever happens the plain texts are there."""
    from . import llm

    stage = on_stage or (lambda _s, _f: None)
    data = S.load(project)
    lang, key = S.language_of(project, data), S.set_digest(data)
    old = data.get("words") or {}
    name = _eyes_ready(stage)
    stage("slideshow_looking", None)
    looked = old.get("look") if old.get("look") and old.get("for") == key else None
    seen = [*(old.get("seen") or []), *(old.get("titles") or [])] if again else []
    subject = S.clean_text(data.get("subject"), 60)
    live = S.active(data)
    ids = [p["id"] for p in live]
    guessed = data.get("guess") or {}
    out: dict = {}

    def texts(model) -> dict:
        stage("slideshow_writing", None)
        return _write(model, looked, lang=lang, n=len(live), when=when_text(data, lang), subject=subject, seen=seen, kind=kind)

    best = writer(name)
    kind = S.kind_of(data)
    if looked is None:
        with llm.session(name, auto=False) as eye:
            places = sorted({*_spread(len(live), LOOK_AT - 1), S.cover_photo(data)})
            looked = _look(eye, _pictures(project, live, places))
            if len(live) > 1 and not set(guessed.get("photos") or []) & set(ids):
                found = _guess(eye, looked, live)
                if found:
                    with S.lock(project):  # the screen shows the kind at once
                        data = S.load(project)
                        data["guess"] = {"kind": found, "photos": ids}
                        S.save(project, data)
                    kind = S.kind_of(data)
            notes = looked.get("photos") or []
            cover = S.cover_photo(data)
            looked["cover"] = notes[places.index(cover)] if cover in places and places.index(cover) < len(notes) else ""
            if best == name:
                out = texts(eye)
    if not out:
        with llm.session(best, auto=False) as pen:
            out = texts(pen)
    for t in plain(data, lang)["titles"]:  # too few good ones: the plain titles are always right
        if len(out["titles"]) < SHOWN and t not in out["titles"] and t not in seen:
            out["titles"].append(t)
    if len(out["titles"]) < SHOWN:
        raise ClipShiftError("The AI found no good texts for these photos.", code="no_texts")
    with S.lock(project):
        data = S.load(project)
        if S.set_digest(data) == key:  # the photos are still the ones it looked at
            data["words"] = {**out, "look": looked, "for": key, "lang": lang, "subject": subject, "model": best, "kind": kind, "seen": seen[-60:]}
            if again:
                data["pick"] = 0
                data["own"] = {k: v for k, v in (data.get("own") or {}).items() if k != "title"}
            S.save(project, data)
    return out


# ===================================================================== a few words on every step

# The words of two crafts, written by hand: the small model mixes them up in most languages ("sewing" for knitting).
CRAFTS = (
    (re.compile(r"knit|crochet|yarn|wool", re.I), {
        "en": "yarn, needles, cast on stitches, knit, ribbing, pattern band, leg, sleeve, bind off",
        "tr": "iplik, şiş, ilmek atmak, örmek, lastik örgü, desen, ağ kısmı, paça, kol, ilmek kapatmak (never: dikiş, dikmek, iğne)",
        "es": "lana, agujas, montar los puntos, tejer, elástico, cenefa, pierna, manga, cerrar los puntos",
        "pt": "lã, agulhas, montar os pontos, tricotar, barra canelada, faixa com desenho, perna, manga, arrematar os pontos",
        "de": "Garn, Stricknadeln, Maschen anschlagen, stricken, Bündchen, Musterband, Bein, Ärmel, Maschen abketten",
        "fr": "laine, aiguilles, monter les mailles, tricoter, côtes, bande à motif, jambe, manche, rabattre les mailles",
        "hu": "fonal, kötőtű, szemek felszedése, kötni, passzé, mintás sáv, szár, ujj, leláncolni a szemeket",
        "pl": "włóczka, druty, nabrać oczka, robić na drutach, ściągacz, wzór, nogawka, rękaw, zakończyć oczka",
        "ru": "пряжа, спицы, набрать петли, вязать, резинка, полоса с узором, штанина, рукав, закрыть петли",
        "ar": "خيط الصوف، إبر التريكو، بدء الغرز، الحياكة، الحافة المطاطية، شريط النقش، الساق، الكم، إغلاق الغرز",
        "zh": "毛线、棒针、起针、编织、罗纹、花纹、裤腿、袖子、收针",
        "ja": "毛糸、棒針、作り目、編む、ゴム編み、模様、足の部分、袖、伏せ止め"}),
    (re.compile(r"pool|excavat|concrete|rebar|construct|renovat|plaster|tiling|brick", re.I), {
        "en": "dig, level the ground, rebar, formwork, pour the concrete, plaster, waterproofing, lay the tiles, fill with water, paving",
        "tr": "kazı, zemini düzeltmek, demir bağlamak, kalıp, beton dökmek, sıva, su yalıtımı, seramik döşemek, su doldurmak, çevre düzenlemesi",
        "es": "excavar, nivelar el terreno, armadura de hierro, encofrado, verter el hormigón, enlucido, impermeabilizar, colocar los azulejos, llenar de agua",
        "pt": "escavar, nivelar o terreno, armação de ferro, cofragem, despejar o betão, reboco, impermeabilizar, colocar os azulejos, encher de água",
        "de": "ausheben, Boden ebnen, Bewehrung, Schalung, Beton gießen, verputzen, abdichten, Fliesen legen, Wasser einlassen, Pflaster",
        "fr": "creuser, niveler le terrain, ferraillage, coffrage, couler le béton, enduit, étanchéité, poser le carrelage, remplir d'eau, dallage",
        "hu": "kiásni, talajt egyengetni, vasalás, zsaluzat, betonozni, vakolás, vízszigetelés, csempézni, feltölteni vízzel, térkövezés",
        "pl": "wykop, wyrównać teren, zbrojenie, szalunek, wylać beton, tynk, hydroizolacja, układać płytki, napełnić wodą, kostka",
        "ru": "вырыть котлован, выровнять грунт, арматура, опалубка, залить бетон, штукатурка, гидроизоляция, уложить плитку, наполнить водой",
        "ar": "الحفر، تسوية الأرض، حديد التسليح، القوالب، صب الخرسانة، اللياسة، العزل المائي، تركيب البلاط، ملء الماء",
        "zh": "开挖、平整地面、绑钢筋、支模板、浇混凝土、抹灰、做防水、贴瓷砖、注水",
        "ja": "掘削、整地、鉄筋、型枠、コンクリート打設、左官、防水、タイル貼り、水張り"}))


def craft_words(about: str, lang: str) -> str:
    """The right words of this work, for the prompt ("" = another kind of work)."""
    return next((f"\nIf you need them, the right words of this work in this language: {w[lang]}. Say only what is really there." for rule, w in CRAFTS if lang in w and rule.search(about)), "")


# hashtags people really look for in these two crafts (the model makes words up): a pool, knitting, building work
CRAFT_TAGS = (
    (re.compile(r"\bpool\b", re.I), {"en": "pool poolconstruction", "tr": "havuz havuzinşaatı", "es": "piscina construccióndepiscinas", "pt": "piscina construçãodepiscinas",
        "de": "pool poolbau", "fr": "piscine constructionpiscine", "hu": "medence medenceépítés", "pl": "basen budowabasenu", "ru": "бассейн строительствобассейна",
        "ar": "مسبح بناء_مسابح", "zh": "泳池 泳池施工", "ja": "プール プール工事"}),
    (re.compile(r"knit|crochet", re.I), {"en": "knitting handmade", "tr": "örgü elişi", "es": "tejer hechoamano", "pt": "tricô feitoamao", "de": "stricken handgemacht",
        "fr": "tricot faitmain", "hu": "kötés kézimunka", "pl": "nadrutach rękodzieło", "ru": "вязание ручнаяработа", "ar": "تريكو عمل_يدوي", "zh": "编织 手工", "ja": "編み物 手作り"}),
    (re.compile(r"construct|renovat|excavat|concrete|plaster|tiling|brick", re.I), {"en": "construction renovation", "tr": "inşaat tadilat", "es": "construcción reforma",
        "pt": "construção remodelação", "de": "bau renovierung", "fr": "chantier rénovation", "hu": "építkezés felújítás", "pl": "budowa remont", "ru": "стройка ремонт",
        "ar": "بناء ترميم", "zh": "施工 装修", "ja": "工事 リフォーム"}))


# the same three in a title ("Havuz yapımı: önce ve sonra"), in the order of CRAFT_TAGS
CRAFT_NAMES = (
    {"en": "building a pool", "tr": "havuz yapımı", "es": "construcción de una piscina", "pt": "construção de uma piscina", "de": "Poolbau", "fr": "construction d'une piscine",
     "hu": "medenceépítés", "pl": "budowa basenu", "ru": "строительство бассейна", "ar": "بناء مسبح", "zh": "泳池施工", "ja": "プール工事"},
    {"en": "knitting", "tr": "örgü", "es": "labor de punto", "pt": "tricô", "de": "Strickarbeit", "fr": "tricot", "hu": "kötés", "pl": "robótka na drutach", "ru": "вязание",
     "ar": "التريكو", "zh": "手工编织", "ja": "編み物"},
    {"en": "building work", "tr": "inşaat ve tadilat", "es": "obra y reforma", "pt": "obra e remodelação", "de": "Umbau", "fr": "travaux", "hu": "építkezés", "pl": "remont",
     "ru": "ремонт", "ar": "أعمال البناء", "zh": "施工改造", "ja": "リフォーム工事"})


def craft_title(about: str, lang: str, kind: str) -> str:
    """One title written by hand that is certainly true ("" = we don't know this kind of work)."""
    name = next((n.get(lang, "") for (rule, _), n in zip(CRAFT_TAGS, CRAFT_NAMES, strict=True) if rule.search(about)), "")
    if not name or kind not in ("steps", "beforeafter", "progress"):
        return ""
    t = (KIND_PLAIN[kind].get(lang) or KIND_PLAIN[kind]["en"])[1].split("|")[1 if kind == "steps" else 0].format(what=name)
    return _clean_title(t, lang)


def craft_tags(about: str, lang: str) -> list[str]:
    return next((w[lang].split() for rule, w in CRAFT_TAGS if lang in w and rule.search(about)), [])


STEPS = 10  # photos the eye looks at in one go
STEP_LOOK = {"type": "object", "required": ["photos"], "properties": {"photos": {"type": "array", "items": {"type": "object", "required": ["new"], "properties": {
    "new": {"type": "string"}}}}}}
STEP_MIN = 0.68


def captions(project: Project, on_stage: Callable[[str, float | None], None] | None = None) -> int:
    """ "Write the steps for me": a few words on every step (the user can change or undo them). The photos are looked at from
    start to end, every step gets three ways to say it and keeps the one the model is sure about. All of them or none
    (1.2.119): words on some steps only, or the same words twice, look like a mistake. "Step 3" stands there anyway."""
    from . import languages, llm
    from .titles import locales, natural
    from .titles.quality import SCORE_NO, SCORE_YES

    stage = on_stage or (lambda _s, _f: None)
    data = S.load(project)
    lang, live, kind = S.language_of(project, data), S.active(data), S.kind_of(data)
    todo = [k for k, p in enumerate(live) if not S.clean_text(p.get("text"))]
    if len(live) > S.BEST or not todo:
        return 0
    name = _eyes_ready(stage)
    best = writer(name)
    label = languages.prompt_name(lang)
    words = data.get("words") or {}
    subject = S.clean_text(data.get("subject"), 60)
    title = final(project, data)["title"] if words.get("titles") else ""
    about = "; ".join(x for x in (subject, title, (words.get("look") or {}).get("together") or "") if x) or "hand work"
    notes: dict[int, str] = {}
    made: dict[int, str] = {}
    used = [S.clean_text(p.get("text")) for p in live if S.clean_text(p.get("text"))]

    def look(eye) -> None:
        for at in range(0, len(live), STEPS):
            places = list(range(at, min(len(live), at + STEPS)))
            stage("slideshow_looking", 0.4 * at / len(live))
            n = len(places)
            ask = (f"The whole video: {about}. These {n} photos are steps {at + 1} to {at + n} of {len(live)}, in order. 'photos': for each photo "
                   f"({n} entries) 'new' = which stage of the work it shows, in 3 to 9 plain words, as somebody who knows this work would say it "
                   "(what has been made since the photo before, not where the tools lie, nothing about the camera or the table).")
            got = eye.json(LOOK_SYSTEM, ask, STEP_LOOK, temperature=0, retries=1, num_predict=900, images=_pictures(project, live, places)).get("photos") or []
            notes.update((k, str(x["new"])) for k, x in zip(places, got, strict=False) if isinstance(x, dict) and x.get("new"))

    def put(pen) -> None:
        if any(k not in notes for k in todo):
            return
        for turn in range(2):  # a step without good words gets a second chance
            open_ = [k for k in todo if k not in made]
            if not open_:
                return
            schema = {"type": "object", "required": ["steps"], "properties": {"steps": {
                "type": "array", "minItems": len(open_), "maxItems": len(open_), "items": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3}}}}
            rows = "\n".join(f"{i + 1}. {notes[k]}" for i, k in enumerate(open_))
            not_again = "\nThese are taken by other steps, say something else: " + "; ".join(used) if used else ""
            ask = (f"A step by step video: {about}. Its stages, in order:\n{rows}\n\nWrite in {label}, for each of these {len(open_)} stages, three different "
                   "captions a teacher would put on the photo: what is done in this stage, as a short complete sentence. 2 to 6 simple words, at most "
                   f"40 characters, the words people who do this work use in {label}, never the name of another craft, no number, no full stop, no emoji."
                   + craft_words(f"{about} {rows}", lang) + " Say only what the note of that stage says." + not_again)
            got = pen.json(_system(label, kind), ask, schema, temperature=0.25 + 0.3 * turn, retries=1, num_predict=1800).get("steps") or []
            for at, (k, three) in enumerate(zip(open_, got, strict=False)):
                stage("slideshow_writing", 0.5 + 0.25 * turn + 0.25 * at / len(open_))
                top, top_p = "", STEP_MIN
                for line in three if isinstance(three, list) else [three]:
                    t = S.clean_text(re.sub(r"^\W*\d+[.):]\s*", "", str(line)).strip(" ."), 48)
                    if len(t) < 3 or any(not _different(t, x) for x in used) or locales.wrong_language(t, lang) or natural.problems(t, lang, "title", _rules()):
                        continue
                    sure = pen.yes_prob(STEP_JUDGE.format(lang=label, about=about), t, SCORE_YES, SCORE_NO)
                    sure = STEP_MIN if sure is None else sure
                    if sure >= top_p and (not top or sure > top_p):
                        top, top_p = t, sure
                if top:
                    used.append(top)
                    made[k] = _clean_title(top, lang)

    with llm.session(name, auto=False) as eye:
        look(eye)
        if best == name:
            put(eye)
    if best != name:
        with llm.session(best, auto=False) as pen:
            put(pen)
    if any(k not in made for k in todo):
        return 0
    words_of = {live[k]["id"]: t for k, t in made.items()}
    n = 0
    with S.edit(project) as data:
        now = S.active(data)
        if any(not S.clean_text(p.get("text")) and p["id"] not in words_of for p in now):
            return 0  # photos came in meanwhile: some would stay without words
        for p in now:
            if words_of.get(p["id"]) and not p.get("text"):
                p["text"], n = words_of[p["id"]], n + 1
    return n
