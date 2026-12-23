"""1.2.104 natural titles: the phrases and habits that make a title / description read as AI-written,
in all 12 app languages, and the local fixes that take them out.

Why: real gaming Shorts titles (docs/research/style-profiles, the creator's own channel) are short, say
what happened, rarely shout and use 0-1 emoji; the AI's titles were full of "INCREDIBLE" / "BU ANI
KAÇIRMAYIN" / "wait for the end", fake viewer questions, long dashes, "?!" and 2 emojis on every one.

  HYPE[lang]       clickbait phrases: never in a title or a description (a hard problem)
  SOFT[lang]       hype words real gamers do use now and then ("efsane", "insane"): at most one, and
                   only one title of the three
  ASK[lang]        questions put to the viewer ("sizce...?", "what would you do?"): never in a title
  DESC[lang]       template sentences of descriptions ("in this video", "don't forget to subscribe")
  problems()       the reasons a text breaks the rules (fed back to the LLM, used by the quality gates)
  penalty()        how AI-like a text looks (0 = fine); ranks the options
  tidy()           the deterministic repair: long dashes, "!!" / "?!", too many emojis, a whole title in
                   capitals when the style says 1-2 key words
  structure()      a rough shape key, so the 3 options are not three copies of one pattern

The channel's own habits win: when the creator's channel writes "?!" or ALL CAPS, rules() says so and
tidy() keeps it (titles.profiles.rules: channel first, then the language profile).
"""

from __future__ import annotations

import re
import unicodedata

from . import profiles

# ------------------------------------------------------------------ the lists (lowercase, accents kept)

HYPE = {
    "en": ["all hell broke loose", "things got heated", "chaos broke out", "went crazy", "went wild", "insane moment", "craziest moment", "shocked", "omg", "no way", "you won't guess", "you won't believe", "you will not believe", "you wont believe", "unbelievable", "incredible", "shocking",
           "don't miss", "dont miss", "must see", "must watch", "must-see", "watch till the end", "watch until the end",
           "watch to the end", "wait for the end", "wait till the end", "wait for it", "what happened next",
           "what happens next", "nobody expected", "no one expected", "mind-blowing", "mind blowing", "jaw-dropping",
           "jaw dropping", "you have to see this", "you need to see this", "epic moment", "legendary moment",
           "chat went crazy", "gone wrong", "the moment when", "this changes everything", "like never before"],
    "tr": ["ortalık karıştı", "ortalığı karıştırdı", "savaşı patladı", "savaş patladı", "ortalık yıkıldı", "kavga çıktı", "kaos çıktı", "savaş kızıştı", "kızıştı", "alevlendi", "ortalığı patlattık", "efsane an", "efsane bir an", "olay an", "abi bu neydi", "bu nasıl oyun", "ağzım açık kaldı", "çıldırdım", "çıldırdık", "şoke", "inanılmaz", "inanamayacaksınız", "inanamayacaksın", "şok edici", "şok oldum", "şok", "akılalmaz",
           "akıl almaz", "kaçırmayın", "sakın kaçırma", "sonuna kadar izle", "sonunu izleyin", "sonunu izle",
           "sonuna kadar bekleyin", "sonunu bekleyin", "bunu izlemeniz lazım", "bunu izlemelisiniz", "görmeniz gereken",
           "kimse beklemiyordu", "kimsenin beklemediği", "kimse bunu beklemiyordu", "sonra olanlar", "olanlara bakın",
           "bakın ne oldu", "işte o an", "efsanevi an", "tarihi an", "muhteşem an", "chat çıldırdı", "chat yıkıldı",
           "herkes şok", "akılları uçuran", "nefes kesen"],
    "es": ["se armó", "se armó la gorda", "caos total", "se volvió loco", "momento increíble", "flipante", "increíble", "no vas a creer", "no creerás", "no lo vas a creer", "impactante", "no te lo pierdas",
           "mira hasta el final", "espera al final", "espera hasta el final", "nadie esperaba", "nadie se esperaba",
           "lo que pasó después", "momento épico", "tienes que ver esto", "alucinante", "el chat enloqueció"],
    "pt": ["deu ruim", "virou bagunça", "caos total", "momento insano", "surreal", "inacreditável", "você não vai acreditar", "vocês não vão acreditar", "chocante", "não perca",
           "assista até o final", "assista até o fim", "espere até o final", "ninguém esperava", "o que aconteceu depois",
           "momento épico", "você precisa ver", "vocês precisam ver", "surreal demais", "o chat enlouqueceu"],
    "de": ["es eskaliert", "eskaliert", "komplett eskaliert", "das chaos bricht aus", "krasser moment", "der hammer", "unglaublich", "du wirst nicht glauben", "ihr werdet nicht glauben", "schockierend", "nicht verpassen",
           "bis zum ende schauen", "bis zum schluss", "warte bis zum ende", "wartet bis zum ende", "niemand hat erwartet",
           "keiner hat erwartet", "was dann passierte", "epischer moment", "musst du sehen", "müsst ihr sehen",
           "der chat rastet aus"],
    "fr": ["ça part en vrille", "c'est le chaos", "ça dégénère", "moment de folie", "masterclass", "incroyable", "vous n'allez pas croire", "tu ne vas pas croire", "vous allez pas croire", "choquant",
           "à ne pas manquer", "ne ratez pas", "regardez jusqu'à la fin", "regarde jusqu'à la fin", "attendez la fin",
           "attends la fin", "personne ne s'attendait", "ce qui s'est passé ensuite", "moment épique", "il faut voir ça",
           "hallucinant", "le chat devient fou"],
    "hu": ["elszabadult a pokol", "káosz", "őrület", "durva pillanat", "hihetetlen", "nem fogod elhinni", "nem fogjátok elhinni", "sokkoló", "ne hagyd ki", "nézd végig",
           "várd meg a végét", "senki sem számított", "senki nem számított", "ami ezután történt", "epikus pillanat",
           "ezt látnod kell", "ezt látnotok kell"],
    "ru": ["хаос", "дичь", "безумный момент", "жесть", "невероятно", "невероятный", "невероятная", "ты не поверишь", "вы не поверите", "шокирующ", "шок",
           "не пропусти", "не пропустите", "смотри до конца", "смотрите до конца", "досмотри до конца",
           "досмотрите до конца", "никто не ожидал", "что было дальше", "эпичный момент", "ты должен это увидеть",
           "чат сошёл с ума", "чат сошел с ума"],
    "ar": ["فوضى", "جنون", "انقلبت الأمور", "لحظة جنونية", "لن تصدق", "لن تصدقوا", "لا يصدق", "صادم", "لا تفوت", "لا تفوتوا", "شاهد حتى النهاية",
           "شاهدوا حتى النهاية", "انتظر النهاية", "انتظروا النهاية", "لم يتوقع أحد", "ما حدث بعد ذلك", "لحظة أسطورية",
           "يجب أن ترى", "لازم تشوف"],
    "zh": ["乱成一团", "炸锅了", "名场面", "高能", "难以置信", "你不会相信", "震惊", "不要错过", "千万别错过", "看到最后", "一定要看到最后", "等到最后", "没人想到",
           "谁也没想到", "接下来发生的", "史诗级时刻", "必看", "太离谱了吧"],
    "ja": ["カオス", "大荒れ", "神展開", "ヤバい瞬間", "信じられない", "衝撃", "見逃すな", "見逃し厳禁", "最後まで見て", "最後まで見てください", "誰も予想しなかった",
           "まさかの展開", "必見", "驚愕"],
    "pl": ["rozpętało się piekło", "chaos", "afera", "szalony moment", "niewiarygodne", "nie uwierzysz", "nie uwierzycie", "szokujące", "szok", "nie przegap", "nie przegapcie",
           "oglądaj do końca", "obejrzyj do końca", "zobacz do końca", "nikt się nie spodziewał", "co stało się potem",
           "epicki moment", "musisz to zobaczyć", "musicie to zobaczyć"],
}
SOFT = {
    "en": ["insane", "crazy", "epic", "legendary", "ultimate", "best ever", "craziest", "unreal", "absolutely"],
    "tr": ["efsane", "çılgın", "muhteşem", "harika", "mükemmel", "olay", "acayip", "tarihi"],
    "es": ["épico", "épica", "locura", "brutal", "legendario", "el mejor"],
    "pt": ["épico", "épica", "insano", "absurdo", "lendário", "monstro"],
    "de": ["episch", "krass", "legendär", "wahnsinn", "brutal"],
    "fr": ["épique", "dingue", "fou", "légendaire", "énorme", "insane"],
    "hu": ["epikus", "őrült", "legendás", "brutális", "durva"],
    "ru": ["эпично", "эпичный", "безумн", "легендарн", "жесть", "имба"],
    "ar": ["أسطوري", "خرافي", "جنون", "رهيب"],
    "zh": ["史诗", "离谱", "疯狂", "神级", "炸裂"],
    "ja": ["神回", "ヤバすぎ", "伝説", "神業", "鬼"],
    "pl": ["epicki", "szalony", "legendarny", "kozak", "masakra"],
}
ASK = {
    "en": [r"\bwhat would you\b", r"\bcan you believe\b", r"\bwould you\b.*\?", r"\bdid you see\b", r"\bguess what\b",
           r"\bwho else\b", r"\bam i the only\b", r"\bhave you ever\b", r"\bdo you think\b"],
    "tr": [r"\bsizce\b", r"\bsiz olsan[ıi]z\b", r"\bsiz ne yapard[ıi]n[ıi]z\b", r"\banlayabildiniz mi\b",
           r"\bg[öo]rd[üu]n[üu]z m[üu]\b", r"\bsen olsan\b", r"\bne dersiniz\b", r"\btahmin edin\b", r"\bsiz de\b.*\?"],
    "es": [r"¿?\bqué harías\b", r"\bqué opinan\b", r"\bustedes qué\b", r"\bpodrías creer\b", r"\badivina\b"],
    "pt": [r"\bo que você faria\b", r"\bvocês acham\b", r"\bvocê acha\b", r"\badivinha\b", r"\bo que vocês fariam\b"],
    "de": [r"\bwas hättet ihr\b", r"\bwas würdest du\b", r"\bwas meint ihr\b", r"\bratet mal\b", r"\bhättest du\b"],
    "fr": [r"\bvous auriez fait quoi\b", r"\bqu'auriez-vous\b", r"\bt'aurais fait quoi\b", r"\bdevinez\b",
           r"\bvous en pensez quoi\b"],
    "hu": [r"\bte mit csináltál volna\b", r"\bszerintetek\b", r"\bti mit\b", r"\btaláljátok ki\b"],
    "ru": [r"а вы бы", r"что бы вы сделали", r"как думаете", r"угадайте", r"а ты бы"],
    "ar": [r"ماذا كنت ستفعل", r"ما رأيكم", r"تتوقعون", r"خمنوا"],
    "zh": [r"你会怎么做", r"你们觉得", r"猜猜", r"换你你会"],
    "ja": [r"あなたならどうする", r"みんなはどう", r"どう思う", r"当ててみて"],
    "pl": [r"\bco byś zrobił", r"\bco myślicie\b", r"\bjak myślicie\b", r"\bzgadnijcie\b"],
}
DESC = {
    "en": ["in this video", "in today's video", "don't forget to like", "dont forget to like", "like and subscribe",
           "smash that like", "smash the like", "make sure to subscribe", "hit the bell", "let me know in the comments",
           "drop a comment", "comment below", "in this clip", "check out this", "welcome back", "enjoy the video"],
    "tr": ["bu videoda", "bu klipte", "bugünkü videoda", "abone olmayı unutmayın", "beğenmeyi unutmayın",
           "like atmayı unutmayın", "yorumlarda belirtin", "yorumlara yazın", "yorumlarda buluşalım", "zili açmayı",
           "keyifli seyirler", "iyi seyirler", "videoyu beğendiyseniz", "kanalıma hoş geldiniz"],
    "es": ["en este video", "en el video de hoy", "no olvides suscribirte", "no olvides darle like", "dale like",
           "déjame en los comentarios", "activa la campanita", "bienvenidos a"],
    "pt": ["neste vídeo", "no vídeo de hoje", "não esqueça de se inscrever", "deixe seu like", "deixa o like",
           "comenta aí", "ative o sininho", "sejam bem-vindos"],
    "de": ["in diesem video", "im heutigen video", "vergiss nicht zu abonnieren", "lass ein abo da", "lasst ein abo da",
           "schreibt es in die kommentare", "glocke aktivieren", "viel spaß beim zuschauen"],
    "fr": ["dans cette vidéo", "dans la vidéo d'aujourd'hui", "n'oubliez pas de vous abonner", "abonne-toi",
           "abonnez-vous", "laisse un like", "dites-moi en commentaire", "activez la cloche", "bon visionnage"],
    "hu": ["ebben a videóban", "a mai videóban", "ne felejts el feliratkozni", "iratkozz fel", "nyomj egy lájkot",
           "írd meg kommentben", "jó szórakozást"],
    "ru": ["в этом видео", "в сегодняшнем видео", "не забудьте подписаться", "подписывайся", "ставь лайк",
           "ставьте лайк", "пишите в комментариях", "приятного просмотра"],
    "ar": ["في هذا الفيديو", "في فيديو اليوم", "لا تنسى الاشتراك", "لا تنسوا الاشتراك", "اشترك في القناة",
           "اكتبوا في التعليقات", "مشاهدة ممتعة"],
    "zh": ["在这个视频中", "本期视频", "别忘了点赞", "记得点赞", "记得订阅", "一键三连", "评论区告诉我"],
    "ja": ["この動画では", "今回の動画", "チャンネル登録お願いします", "チャンネル登録よろしく", "高評価お願いします",
           "コメントで教えて", "ぜひご覧ください"],
    "pl": ["w tym filmie", "w dzisiejszym filmie", "nie zapomnij zasubskrybować", "zostaw suba", "zostaw łapkę",
           "dajcie znać w komentarzach", "miłego oglądania"],
}
DASH = re.compile(r"\s*[—–]\s*")
MULTI_MARK = re.compile(r"(?:[!！]{2,}|[?？][!！]+|[!！]+[?？]+|[?？]{2,})")
COLON_HEAD = re.compile(r"^[^:]{3,40}:\s+\S")  # "Viktor pentakill: the ultimate comeback"


def _norm(text: str) -> str:
    """Lowercase for matching in every language: Turkish İ / I / ı all count as i ("İNANILMAZ", "INANILMAZ",
    "inanılmaz" and "inanilmaz" match the same phrase)."""
    t = unicodedata.normalize("NFC", text or "").replace("İ", "i").replace("I", "i")
    return t.casefold().replace("i̇", "i").replace("ı", "i").replace("’", "'")


def _has(phrase: str, low: str, lang: str) -> bool:
    p = _norm(phrase)
    if lang in ("zh", "ja", "ar"):
        return p in low
    return re.search(rf"(?<![^\W\d_]){re.escape(p)}", low) is not None


def hype(text: str, lang: str | None) -> list[str]:
    """Clickbait phrases in the text (the content language's list + English, which leaks into every language)."""
    low = _norm(text)
    out: list[str] = []
    for lg in dict.fromkeys([lang or "en", "en"]):
        for ph in HYPE.get(lg, []):
            if _has(ph, low, lg) and ph not in out:
                out.append(ph)
    return out


def soft(text: str, lang: str | None) -> list[str]:
    low = _norm(text)
    return [w for w in SOFT.get(lang or "en", []) if _has(w, low, lang or "en")]


def asks_viewer(text: str, lang: str | None) -> bool:
    low = _norm(text)
    return any(re.search(p, low) for p in ASK.get(lang or "en", []) + (ASK["en"] if lang != "en" else []))


def template_sentences(text: str, lang: str | None) -> list[str]:
    low = _norm(text)
    out = []
    for lg in dict.fromkeys([lang or "en", "en"]):
        out += [ph for ph in DESC.get(lg, []) if _has(ph, low, lg)]
    return out


def _caps_ok(text: str, rules: dict) -> bool:
    return rules.get("case") == "upper" or profiles.caps_kind(text) != "upper"


def problems(text: str, lang: str | None, kind: str = "title", rules: dict | None = None) -> list[str]:
    """Why the text reads AI-written ([] = fine). kind: title / description / caption."""
    lang = lang or "en"
    rules = rules or profiles.rules(lang)
    errs = []
    h = hype(text, lang)
    if h:
        errs.append(f"clickbait phrase {h[0]!r}: say what happened in plain words instead")
    if kind == "title" and asks_viewer(text, lang):
        errs.append("no questions to the viewer: tell what happened")
    if kind in ("description", "caption"):
        tpl = template_sentences(text, lang)
        if tpl:
            errs.append(f"template sentence {tpl[0]!r}: write one short line like a person, in the first person")
    if DASH.search(text):
        errs.append("no long dash (— or –): use a comma or two short sentences")
    if kind == "title":
        if MULTI_MARK.search(text) and not rules.get("double_ok"):
            errs.append('no "!!", "?!" or "?!?": one mark at most')
        n_emo = len(profiles.emojis(text))
        if n_emo > max(rules.get("emoji_max", 1), 0):
            errs.append(f"at most {rules.get('emoji_max', 1)} emoji")
        if lang not in profiles.NO_CAPS and not _caps_ok(text, rules):
            errs.append("not the whole title in capitals: at most 1-2 key words")
        if len(text) > profiles.TITLE_LIMIT:
            errs.append(f"at most {profiles.TITLE_LIMIT} characters")
        if len(soft(text, lang)) > 1:
            errs.append("one hype word at most")
        if rules.get("modern"):  # 1.2.122
            from . import modern

            if lang not in profiles.NO_CAPS and rules.get("case") != "upper" and len(modern.caps_words(text)) > 1:
                errs.append("at most one word in capitals")
            if lang not in ("zh", "ja") and modern.length(text) > modern.LEN_HI + 5:
                errs.append(f"shorter: {modern.LEN_LO}-{modern.LEN_HI} characters")
    return errs


def penalty(text: str, lang: str | None, rules: dict | None = None) -> float:
    """0 = reads like a person wrote it; each AI habit adds to it (hype phrases weigh the most)."""
    lang = lang or "en"
    rules = rules or profiles.rules(lang)
    p = 3.0 * len(hype(text, lang)) + 2.0 * asks_viewer(text, lang) + 0.6 * len(soft(text, lang))
    p += 1.0 * bool(DASH.search(text)) + (0.8 if MULTI_MARK.search(text) and not rules.get("double_ok") else 0)
    p += 0.7 * max(0, len(profiles.emojis(text)) - rules.get("emoji_max", 1))
    if lang not in profiles.NO_CAPS and not _caps_ok(text, rules):
        p += 1.0
    if lang not in ("zh", "ja") and COLON_HEAD.search(profiles.core(text)):
        p += 0.5
    n = len(profiles.core(text))
    if lang not in ("zh", "ja") and n > rules.get("len_hi", 55) + 15:
        p += 0.5
    return round(p, 2)


def tidy(text: str, lang: str | None, rules: dict | None = None, keep: set[str] | frozenset[str] = frozenset()) -> str:
    """The deterministic part of the fix (meaning never changes): dashes, stacked marks, extra emojis,
    a whole title in capitals when the style wants 1-2 key words. keep: lowercase names / terms that stay
    in capitals (they become the key words)."""

    lang = lang or "en"
    rules = rules or profiles.rules(lang)
    t = DASH.sub(", ", text or "").replace(" ,", ",")
    if not rules.get("double_ok"):
        t = MULTI_MARK.sub(lambda m: "?" if "?" in m.group(0) or "？" in m.group(0) else "!", t)
    em = profiles.emojis(t)
    limit = max(0, int(rules.get("emoji_max", 1)))
    if len(em) > limit:
        drop = em[limit:] if limit else em
        for e in reversed(drop):
            i = t.rfind(e)
            t = t[:i] + t[i + len(e):]
    caps = 1 if rules.get("modern") else 2
    if lang not in profiles.NO_CAPS and rules.get("case") in ("emphasis", "normal") and profiles.caps_kind(t) == "upper":
        tags = profiles.HASHTAG.findall(t)
        emph = KEY_TERMS if rules.get("modern") else set(keep) | KEY_TERMS  # 1.2.122: the game term, the name stays a name
        body = uncaps(profiles.HASHTAG.sub("", t), lang, emph if rules["case"] == "emphasis" else frozenset(), names=keep,
                      max_caps=caps)
        t = body.rstrip() + (" " + " ".join(tags) if tags else "")
    if rules.get("modern") and lang not in profiles.NO_CAPS and rules.get("case") != "upper":
        t = limit_caps(t, lang, caps, keep)
    t = re.sub(r"\s+([,!?.])", r"\1", t)
    t = re.sub(r",\s*,", ",", t)
    return " ".join(t.split()).strip(" ,")


def limit_caps(text: str, lang: str, n: int = 1, names=frozenset()) -> str:
    """1.2.122: at most n words in capitals for emphasis (game terms like KDA, ACE stay free); the rest are written
    normally ("Viktor" for a name, "attım" for a word; the first word of a sentence keeps its capital letter)."""
    from . import lexicon, modern, style

    extra = modern.caps_words(text)[n:]
    if not extra:
        return text
    nm = {_norm(k) for k in names} | bank_names()
    for w in extra:
        m = re.search(rf"(?<![^\W_]){re.escape(w)}(?![^\W_])", text)  # the whole word, never inside a longer one
        if not m:
            continue
        i = m.start()
        before = text[:i].rstrip()
        if _norm(w) in nm and w.isascii():
            low = w[0] + w[1:].lower()  # a name: "VIKTOR" -> "Viktor" (never "Vıktor")
        else:
            low = style.lower_title(w, lang)
            if not before or before[-1] in ".!?…":
                low = lexicon.upper_char(low[0], lang) + low[1:]
        text = text[:i] + low + text[i + len(w):]
    return text


# game words players write in capitals as the key word of a title (kept when a whole-caps title is lowered)
KEY_TERMS = {"pentakill", "quadrakill", "quadra", "penta", "ace", "clutch", "baron", "shutdown", "outplay", "1v1", "1v2",
             "1v3", "1v4", "1v5", "headshot", "noscope", "flick", "steal", "ult", "ulti"}
ACRONYMS = {"hp", "mvp", "kda", "adc", "jg", "op", "gg", "ez", "ff", "ai", "cs", "fps", "rp", "pov", "ttk", "ult", "dps",
            "awp", "smg", "lmg", "ar", "ok", "ko", "lol", "pvp", "pve", "fov", "ping", "cs2", "1v1", "2v2"}
# German: in a sentence-case title only the nouns keep a capital; these common non-nouns go lower
DE_LOWER = {"ich", "du", "er", "sie", "es", "wir", "ihr", "mich", "mir", "dich", "dir", "uns", "euch", "habe", "hab",
            "hat", "haben", "hatte", "bin", "ist", "sind", "war", "waren", "wird", "werden", "den", "der", "die", "das",
            "dem", "des", "ein", "eine", "einen", "einem", "einer", "und", "oder", "aber", "mit", "ohne", "in", "im",
            "am", "an", "auf", "aus", "bei", "für", "gegen", "nach", "über", "unter", "vor", "von", "vom", "zu", "zum",
            "zur", "nicht", "kein", "keine", "keiner", "noch", "schon", "nur", "mal", "so", "wie", "was", "wer", "wo",
            "dann", "doch", "ganz", "alle", "allein", "einfach", "gerade", "sehr", "mein", "meine", "meinen",
            "dein", "sein", "seine", "letzte", "letzten", "erste", "ersten", "beste", "besten", "hier", "da", "jetzt",
            "geklaut", "gemacht", "getötet", "gewonnen", "verloren", "gesehen", "gespielt", "geholt", "gerettet"}


def uncaps(text: str, lang: str, emphasis=frozenset(), names=frozenset(), max_caps: int = 2) -> str:
    """A whole title in capitals -> sentence case: the first 1-2 `emphasis` words (game terms, the champion)
    stay in capitals as the key words, other `names` get a capital first letter, the first word of each
    sentence too. English gaming words / names keep the English i ("VIKTOR" -> "Viktor", not "Vıktor")."""
    from . import lexicon, style

    emph = {_norm(k) for k in emphasis}
    nm = {_norm(k) for k in names} | emph
    left = max_caps
    start = True

    def sub(m: re.Match) -> str:
        nonlocal left, start
        w = m.group(0)
        f = _norm(w)
        before = text[: m.start()].rstrip()
        new_sentence = start or (before and before[-1] in ".!?…؟\"“«")
        start = False
        if f in emph and left > 0:
            left -= 1
            return w
        if f in ACRONYMS and not new_sentence:
            return w
        if f in nm and w.isascii():
            return w[0] + w[1:].lower()
        if lang == "tr" and w.isascii() and "I" in w and len(w) > 2 and (w.lower() in bank_names() or (
                lexicon.zipf(lexicon.lower(w, lang), lang) == 0 and lexicon.zipf(w.lower(), lang) == 0
                and not re.search(r"(?:[DT][IU]K|[DT][IU]M|[DT][IU]N|[LN]AR|M[IU]S|[IU]YOR|SIN|IZ)$", w))):
            # a Turkish verb with an ASCII I ("DALDIK") is not a name: "daldık", never "Daldik"
            return w[0] + w[1:].lower()  # an English name ("SERAPHINE" -> "Seraphine", never "Seraphıne")
        low = style.lower_title(w, lang)
        if f in nm or new_sentence:
            return lexicon.upper_char(low[0], lang) + low[1:]
        if lang == "de":
            return low if f in DE_LOWER else w[0] + low[1:]
        return low

    return re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)?", sub, text)


def _draw(seed: str, what: str) -> float:
    import hashlib

    return int(hashlib.sha1(f"{what}:{seed}".encode("utf-8")).hexdigest()[:6], 16) / 0xFFFFFF


def seed_of(text: str) -> str:
    """The same title (whatever its capitals, emojis, hashtags) always draws the same form."""
    return _norm(profiles.core(text))


_BANK_NAMES: set[str] | None = None


def bank_names() -> set[str]:
    """Champion / agent / map names of the built-in game banks (lower case): English names in a Turkish
    title keep the plain I in capitals ("LUCIAN", not "LUCİAN") even at the start of a sentence."""
    global _BANK_NAMES
    if _BANK_NAMES is None:
        import json
        from pathlib import Path

        out: set[str] = set()
        for f in (Path(__file__).resolve().parent / "game_banks").glob("*.json"):
            try:
                terms = json.loads(f.read_text(encoding="utf-8")).get("terms") or {}
            except (OSError, ValueError):
                continue
            for vals in terms.values():
                for v in vals if isinstance(vals, list) else ():
                    if isinstance(v, str) and v.isascii():
                        out.update(w.lower() for w in re.findall(r"[A-Za-z]{3,}", v))
        _BANK_NAMES = out
    return _BANK_NAMES


def _upper_tr(text: str, names: set[str]) -> str:
    """Turkish capitals, but English names keep the plain I ("Viktor" -> "VIKTOR", "baron" -> "BARON")."""
    from . import style

    out = style.upper(text, "tr")
    names = set(names) | {w.lower() for w in re.findall(r"[A-Za-z]{3,}", text) if w.lower() in bank_names()}
    for n in names:
        if n.isascii() and "i" in n:
            out = re.sub(rf"(?<![^\W\d_]){re.escape(style.upper(n, 'tr'))}(?![^\W\d_])", n.upper(), out)
    return out


def vary(text: str, lang: str | None, rules: dict | None = None, keep: set[str] | frozenset[str] = frozenset(),
         platform: str = "options") -> str:
    """1.2.104: one title's form drawn from the measured spread (the creator's channel or the language): ALL CAPS
    on about upper_share of titles, no emoji on emoji_none of them, two on emoji_two of the rest, "#Shorts" (YouTube
    only) on hashtags_in_title of them. Deterministic per title, so a title never changes form between screens.
    Uniform titles (every one ALL CAPS + 2 emojis + #Shorts) were the clearest AI tell in the blind test."""
    from . import style

    lang = lang or "en"
    rules = rules or profiles.rules(lang)
    seed = seed_of(text)
    tags = [h for h in profiles.HASHTAG.findall(text or "") if not re.fullmatch(r"#(?:youtube)?shorts?", h, re.I)]
    body = profiles.HASHTAG.sub("", text or "")
    body = " ".join(body.split())
    if lang not in profiles.NO_CAPS:
        up = _draw(seed, "caps") < float(rules.get("upper_share", 1.0 if rules.get("case") == "upper" else 0.0))
        if up and profiles.caps_kind(body) != "upper":
            # a capitalised ASCII word mid-sentence is a name ("ile Viktor"); one that starts a sentence
            # ("Bir anda", "Ekip güldü") is an ordinary Turkish word unless the clip's facts name it
            names = {k.lower() for k in keep} | {m.group(1).lower() for m in re.finditer(
                r"(?<![!?.:…]\s)(?<!^)\b([A-Z][a-z]{2,})\b", body) if m.start(1) > 0
                and not re.search(r"[!?.:…]\s*$", body[:m.start(1)])}
            body = style.upper(body, lang, names=None) if lang != "tr" else _upper_tr(body, names)
        elif not up and profiles.caps_kind(body) == "upper":
            body = uncaps(body, lang, KEY_TERMS if rules.get("modern") else set(keep) | KEY_TERMS, names=keep,
                          max_caps=1 if rules.get("modern") else 2)
    em = profiles.emojis(body)
    want = 0 if _draw(seed, "emoji") < float(rules.get("emoji_none", 0.5)) else \
        2 if _draw(seed, "two") < float(rules.get("emoji_two", 0.2)) else 1
    want = min(want, int(rules.get("emoji_max", 2)), len(em))
    for e in reversed(em[want:]):
        i = body.rfind(e)
        body = body[:i] + body[i + len(e):]
    body = re.sub(r"\s+([,!?.])", r"\1", " ".join(body.split())).strip()
    if tags and float(rules.get("hashtags_in_title", 0)) >= 0.3:
        body = f"{body} {' '.join(tags)}"
    # a template that always ends in "#Shorts" (My style without channel stats) keeps it on the options too
    if (platform == "youtube" or (platform == "options" and float(rules.get("hashtags_in_title", 0)) >= 0.95)) \
            and _draw(seed, "shorts") < float(rules.get("hashtags_in_title", 0)) and len(body) + 8 <= profiles.TITLE_LIMIT:
        body = f"{body} #Shorts"
    return body[: profiles.TITLE_LIMIT]


def one_sentence(text: str, share: float = 0.65) -> str:
    """A built-in "HEAD! TAIL!" title keeps only its head on about `share` of titles (drawn per title): two stacked
    exclamations on every title read like a template."""
    body = profiles.HASHTAG.sub("", text or "").strip()
    parts = re.split(r"(?<=[!?！？])\s+(?=[^\W\d_\"“])", body, maxsplit=1)
    if len(parts) < 2 or _draw(seed_of(text), "tail") >= share:
        return text
    emo = "".join(profiles.emojis(parts[1]))
    return f"{parts[0]} {emo}".strip()


def structure(text: str) -> str:
    """A rough shape: how it ends + emoji or not + quote or not + short / long. Three options with three
    different shapes read like three people, not one template."""
    c = profiles.core(text)
    end = "q" if c.rstrip("!").endswith(("?", "？", "؟")) else "b" if c.endswith(("!", "！")) else "n"
    return "".join([end, "e" if profiles.emojis(text) else "-", "\"" if re.search(r"[\"“”«»「」]", c) else "-",
                    "s" if len(c) <= 28 else "l"])
