"""1.2.68: one notice per clip per platform when sharing ends, never a silent failure.

  shared        "Shared to YouTube ✓" + the clip title, with the link (in-app toast + Windows notice)
  private       "Uploaded as private" + "make it public in YouTube Studio" (the Studio link)
  manual_ready  "Ready to upload by hand" (the file is saved, the texts are ready to copy)
  share_failed  "<Platform>: not shared" + what went wrong

Every notice goes through easy.push_notice (the tray turns it into a Windows notification, the UI
shows it as a toast) and every shared post into history.py. Called from the YouTube upload job,
platforms.record (TikTok / Instagram status changes) and the manual-upload "I posted it" button.
"""

from __future__ import annotations

from .. import config, easy as E, history

NAMES = {"youtube": "YouTube", "tiktok": "TikTok", "reels": "Instagram", "facebook": "Facebook"}

TEXT: dict[str, dict[str, str]] = {
    "en": {"shared": "Shared to {p} ✓", "private": "Uploaded as private on {p}",
           "private_body": "{t} - YouTube kept it private. Make it public in YouTube Studio.",
           "manual_ready": "Ready to upload by hand on {p}", "manual_body": "{t} - the video is saved and the texts are ready to copy.",
           "failed": "{p}: not shared", "failed_body": "{t} - {m}"},
    "tr": {"shared": "{p}'da paylaşıldı ✓", "private": "{p}'a gizli yüklendi",
           "private_body": "{t} - YouTube videoyu gizli tuttu. YouTube Studio'da herkese açık yap.",
           "manual_ready": "{p} için elle yüklemeye hazır", "manual_body": "{t} - video kaydedildi, metinler kopyalanmaya hazır.",
           "failed": "{p}: paylaşılamadı", "failed_body": "{t} - {m}"},
    "es": {"shared": "Compartido en {p} ✓", "private": "Subido como privado en {p}",
           "private_body": "{t} - YouTube lo dejó privado. Hazlo público en YouTube Studio.",
           "manual_ready": "Listo para subir a mano en {p}", "manual_body": "{t} - el video está guardado y los textos listos para copiar.",
           "failed": "{p}: no se compartió", "failed_body": "{t} - {m}"},
    "pt": {"shared": "Compartilhado no {p} ✓", "private": "Enviado como privado no {p}",
           "private_body": "{t} - o YouTube deixou privado. Deixe público no YouTube Studio.",
           "manual_ready": "Pronto para enviar à mão no {p}", "manual_body": "{t} - o vídeo está salvo e os textos prontos para copiar.",
           "failed": "{p}: não compartilhado", "failed_body": "{t} - {m}"},
    "de": {"shared": "Auf {p} geteilt ✓", "private": "Auf {p} als privat hochgeladen",
           "private_body": "{t} - YouTube hat es privat gelassen. Mach es in YouTube Studio öffentlich.",
           "manual_ready": "Bereit zum Hochladen von Hand auf {p}", "manual_body": "{t} - das Video ist gespeichert, die Texte sind bereit zum Kopieren.",
           "failed": "{p}: nicht geteilt", "failed_body": "{t} - {m}"},
    "fr": {"shared": "Partagé sur {p} ✓", "private": "Mis en ligne en privé sur {p}",
           "private_body": "{t} - YouTube l'a laissé privé. Rends-le public dans YouTube Studio.",
           "manual_ready": "Prêt à publier à la main sur {p}", "manual_body": "{t} - la vidéo est enregistrée et les textes sont prêts à copier.",
           "failed": "{p} : pas partagé", "failed_body": "{t} - {m}"},
    "hu": {"shared": "Megosztva: {p} ✓", "private": "Privátként feltöltve: {p}",
           "private_body": "{t} - a YouTube privát maradt. Tedd nyilvánossá a YouTube Studióban.",
           "manual_ready": "Kézi feltöltésre kész: {p}", "manual_body": "{t} - a videó elmentve, a szövegek másolásra készek.",
           "failed": "{p}: nincs megosztva", "failed_body": "{t} - {m}"},
    "pl": {"shared": "Udostępniono: {p} ✓", "private": "Wysłano jako prywatny: {p}",
           "private_body": "{t} - film na YouTube pozostał prywatny. Ustaw go jako publiczny w YouTube Studio.",
           "manual_ready": "Gotowe do ręcznego wysłania: {p}", "manual_body": "{t} - film zapisany, teksty gotowe do skopiowania.",
           "failed": "{p}: nie udostępniono", "failed_body": "{t} - {m}"},
    "ru": {"shared": "Опубликовано в {p} ✓", "private": "Загружено в {p} как приватное",
           "private_body": "{t} - YouTube оставил видео приватным. Сделайте его открытым в YouTube Studio.",
           "manual_ready": "Готово к ручной загрузке в {p}", "manual_body": "{t} - видео сохранено, тексты готовы к копированию.",
           "failed": "{p}: не опубликовано", "failed_body": "{t} - {m}"},
    "ar": {"shared": "تمت المشاركة على {p} ✓", "private": "تم الرفع بشكل خاص على {p}",
           "private_body": "{t} - أبقى YouTube الفيديو خاصًا. اجعله عامًا في YouTube Studio.",
           "manual_ready": "جاهز للرفع يدويًا على {p}", "manual_body": "{t} - تم حفظ الفيديو والنصوص جاهزة للنسخ.",
           "failed": "{p}: لم تتم المشاركة", "failed_body": "{t} - {m}"},
    "zh": {"shared": "已分享到 {p} ✓", "private": "已作为私享视频上传到 {p}",
           "private_body": "{t} - YouTube 将其设为私享。请在 YouTube Studio 中设为公开。",
           "manual_ready": "可以手动上传到 {p}", "manual_body": "{t} - 视频已保存，文字可以复制。",
           "failed": "{p}：未分享", "failed_body": "{t} - {m}"},
    "ja": {"shared": "{p} に共有しました ✓", "private": "{p} に非公開でアップロードされました",
           "private_body": "{t} - YouTube が非公開のままにしました。YouTube Studio で公開にしてください。",
           "manual_ready": "{p} に手動でアップロードできます", "manual_body": "{t} - 動画を保存し、テキストをコピーできます。",
           "failed": "{p}：共有できませんでした", "failed_body": "{t} - {m}"},
}


def _t(key: str, **kw) -> str:
    lang = str(config.get("ui_language") or "en")
    table = TEXT.get(lang, TEXT["en"])
    return (table.get(key) or TEXT["en"][key]).format(**kw)


def _title(project, cid: str) -> str:
    return (history._clip_title(project, cid) or cid)[:80]


def shared(project, cid: str, platform: str, url: str | None, *, video_id: str | None = None,
           private: bool = False, manual: bool = False, title: str | None = None, short: bool | None = None,
           out_at: str | None = None) -> dict:
    history.note_post(project, cid, platform, url=url, video_id=video_id, manual=manual, private=private,
                      title=title, short=short, out_at=out_at)
    t = (title or _title(project, cid))[:80]
    p = NAMES.get(platform, platform)
    if private:
        studio = f"https://studio.youtube.com/video/{video_id}/edit" if video_id else url
        return E.push_notice("private", _t("private", p=p), _t("private_body", t=t), studio)
    return E.push_notice("shared", _t("shared", p=p), t, url)


# 1.2.108: YouTube shows a clip as a normal video (shortscheck.py): one calm note, nothing is lost
NOT_SHORT = {
    "en": ("YouTube shows it as a normal video", "{t} - it is out and can be watched, just not on the Shorts page. YouTube sometimes changes this later."),
    "tr": ("YouTube bunu normal video olarak gösteriyor", "{t} - video yayında ve izlenebiliyor, sadece Shorts sayfasında değil. YouTube bunu bazen sonradan değiştirir."),
    "es": ("YouTube lo muestra como un video normal", "{t} - está publicado y se puede ver, solo que no en la página de Shorts. A veces YouTube lo cambia más tarde."),
    "pt": ("O YouTube mostra como um vídeo normal", "{t} - está publicado e pode ser visto, só não na página de Shorts. Às vezes o YouTube muda isso depois."),
    "de": ("YouTube zeigt es als normales Video", "{t} - es ist online und kann angesehen werden, nur nicht auf der Shorts-Seite. YouTube ändert das manchmal später."),
    "fr": ("YouTube l'affiche comme une vidéo normale", "{t} - elle est en ligne et visible, mais pas sur la page Shorts. YouTube change parfois cela plus tard."),
    "hu": ("A YouTube normál videóként mutatja", "{t} - kint van és megnézhető, csak nem a Shorts oldalon. A YouTube ezt néha később módosítja."),
    "pl": ("YouTube pokazuje to jako zwykły film", "{t} - jest opublikowany i można go oglądać, tylko nie na stronie Shorts. YouTube czasem zmienia to później."),
    "ru": ("YouTube показывает это как обычное видео", "{t} - оно опубликовано и доступно, но не на странице Shorts. Иногда YouTube меняет это позже."),
    "ar": ("يعرضه YouTube كفيديو عادي", "{t} - الفيديو منشور ويمكن مشاهدته، لكن ليس في صفحة Shorts. أحيانًا يغيّر YouTube ذلك لاحقًا."),
    "zh": ("YouTube 将其显示为普通视频", "{t} - 视频已发布并可以观看，只是不在 Shorts 页面。YouTube 有时会在之后更改。"),
    "ja": ("YouTube では通常の動画として表示されています", "{t} - 公開済みで視聴できますが、ショートのページには出ていません。YouTube が後で変更することもあります。"),
}


def not_short(title: str, video_id: str) -> dict:
    head, body = NOT_SHORT.get(str(config.get("ui_language") or "en"), NOT_SHORT["en"])
    return E.push_notice("not_short", head, body.format(t=title[:80]), f"https://youtu.be/{video_id}")


def manual_ready(project, cid: str, platform: str) -> dict:
    p = NAMES.get(platform, platform)
    return E.push_notice("manual_ready", _t("manual_ready", p=p), _t("manual_body", t=_title(project, cid)), None)


# Issues #24 / #28: failures the user fixes (or simply waits out) themselves: a limit for the day, an
# account to connect again. The app shows them without the "Report" button (they are not bugs).
USER_FIX = frozenset({"quotaExceeded", "uploadLimitExceeded", "uploads_full", "not_connected", "signed_out",
                      "auth", "quota", "account", "rate_limit", "sample", "project_gone"})


def failed(project, cid: str, platform: str, message: str, hint: str | None = None,
           reason: str | None = None) -> dict:
    p = NAMES.get(platform, platform)
    m = message + (f" {hint}" if hint else "")
    n = E.push_notice("share_failed", _t("failed", p=p), _t("failed_body", t=_title(project, cid), m=m[:300]), None)
    if reason in USER_FIX:
        n["user_fix"] = True
    return n


# 1.2.70: assisted upload: "ready, click Post", "the page needs you" (login / CAPTCHA), "did you post it?"
ASSIST_TEXT: dict[str, dict[str, str]] = {
    "en": {"assist_ready": "{p}: ready, check and click Post", "assist_action": "{p}: the browser needs you",
           "assist_action_body": "{t} - log in or finish the check in the browser. ClipShift waits.",
           "assist_confirm": "{p}: did you post it?", "assist_confirm_body": "{t} - answer Yes or No in ClipShift."},
    "tr": {"assist_ready": "{p}: hazır, kontrol edin ve Paylaş'a tıklayın", "assist_action": "{p}: tarayıcı sizi bekliyor",
           "assist_action_body": "{t} - tarayıcıda giriş yap ya da doğrulamayı bitir. ClipShift bekliyor.",
           "assist_confirm": "{p}: paylaştın mı?", "assist_confirm_body": "{t} - ClipShift'te Evet ya da Hayır de."},
    "es": {"assist_ready": "{p}: listo, revisa y haz clic en Publicar", "assist_action": "{p}: el navegador te necesita",
           "assist_action_body": "{t} - inicia sesión o termina la comprobación en el navegador. ClipShift espera.",
           "assist_confirm": "{p}: ¿lo publicaste?", "assist_confirm_body": "{t} - responde Sí o No en ClipShift."},
    "pt": {"assist_ready": "{p}: pronto, confira e clique em Publicar", "assist_action": "{p}: o navegador precisa de você",
           "assist_action_body": "{t} - entre ou conclua a verificação no navegador. O ClipShift espera.",
           "assist_confirm": "{p}: você publicou?", "assist_confirm_body": "{t} - responda Sim ou Não no ClipShift."},
    "de": {"assist_ready": "{p}: bereit, prüfen und auf Posten klicken", "assist_action": "{p}: der Browser braucht dich",
           "assist_action_body": "{t} - melde dich an oder schließe die Prüfung im Browser ab. ClipShift wartet.",
           "assist_confirm": "{p}: hast du es gepostet?", "assist_confirm_body": "{t} - antworte in ClipShift mit Ja oder Nein."},
    "fr": {"assist_ready": "{p} : prêt, vérifie et clique sur Publier", "assist_action": "{p} : le navigateur a besoin de toi",
           "assist_action_body": "{t} - connecte-toi ou termine la vérification dans le navigateur. ClipShift attend.",
           "assist_confirm": "{p} : tu l'as publié ?", "assist_confirm_body": "{t} - réponds Oui ou Non dans ClipShift."},
    "hu": {"assist_ready": "{p}: kész, ellenőrizd és kattints a Közzététel gombra", "assist_action": "{p}: a böngésző rád vár",
           "assist_action_body": "{t} - jelentkezz be vagy fejezd be az ellenőrzést a böngészőben. A ClipShift vár.",
           "assist_confirm": "{p}: közzétetted?", "assist_confirm_body": "{t} - válaszolj Igennel vagy Nemmel a ClipShiftben."},
    "pl": {"assist_ready": "{p}: gotowe, sprawdź i kliknij Opublikuj", "assist_action": "{p}: przeglądarka na ciebie czeka",
           "assist_action_body": "{t} - zaloguj się albo dokończ weryfikację w przeglądarce. ClipShift czeka.",
           "assist_confirm": "{p}: opublikowane?", "assist_confirm_body": "{t} - odpowiedz Tak lub Nie w ClipShift."},
    "ru": {"assist_ready": "{p}: готово, проверьте и нажмите «Опубликовать»", "assist_action": "{p}: браузер ждёт вас",
           "assist_action_body": "{t} - войдите или завершите проверку в браузере. ClipShift ждёт.",
           "assist_confirm": "{p}: вы опубликовали?", "assist_confirm_body": "{t} - ответьте «Да» или «Нет» в ClipShift."},
    "ar": {"assist_ready": "{p}: جاهز، راجِع ثم انقر نشر", "assist_action": "{p}: المتصفح يحتاجك",
           "assist_action_body": "{t} - سجّل الدخول أو أكمل التحقق في المتصفح. ClipShift ينتظر.",
           "assist_confirm": "{p}: هل نشرته؟", "assist_confirm_body": "{t} - أجب بنعم أو لا في ClipShift."},
    "zh": {"assist_ready": "{p}：已就绪，请检查后点击“发布”", "assist_action": "{p}：浏览器需要你操作",
           "assist_action_body": "{t} - 请在浏览器中登录或完成验证。ClipShift 会等待。",
           "assist_confirm": "{p}：你发布了吗？", "assist_confirm_body": "{t} - 请在 ClipShift 中回答“是”或“否”。"},
    "ja": {"assist_ready": "{p}：準備完了。確認して「投稿」をクリック", "assist_action": "{p}：ブラウザーで操作が必要です",
           "assist_action_body": "{t} - ブラウザーでログインするか確認を完了してください。ClipShift は待っています。",
           "assist_confirm": "{p}：投稿しましたか？", "assist_confirm_body": "{t} - ClipShift で「はい」か「いいえ」を選んでください。"},
}


def assist(project, cid: str, platform: str, kind: str) -> dict:
    lang = str(config.get("ui_language") or "en")
    table = {**ASSIST_TEXT["en"], **ASSIST_TEXT.get(lang, {})}
    p = NAMES.get(platform, platform)
    t = _title(project, cid)
    body = table.get(f"{kind}_body", "{t}").format(t=t)
    return E.push_notice(kind, table[kind].format(p=p), body, None)


def on_record(project, cid: str, platform: str, before: dict, after: dict) -> None:
    """platforms.record hook: a TikTok / Instagram post changed state."""
    old, new = before.get("status"), after.get("status")
    if new == old:
        return
    try:
        if new == "published":
            shared(project, cid, platform, after.get("url"), manual=bool(after.get("manual")))
        elif new == "ready" and after.get("mode") == "semi":
            manual_ready(project, cid, platform)
        elif new == "failed" and not after.get("next_try_at"):
            err = after.get("error") or {}
            failed(project, cid, platform, str(err.get("message") or "Something went wrong."), err.get("hint"),
                   err.get("code") or err.get("kind"))
    except Exception:  # noqa: BLE001 - a notice never breaks the post itself
        pass
