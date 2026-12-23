"""Facebook Page posting (1.2.116): a clip as a Reel (or a video) on the user's own Facebook Page.

Same Meta app and sign-in as Instagram (platforms.official_start): the sign-in hands over an access that also
reaches the Pages the person ticked. Meta only lets apps post to Pages, never to a private profile, so without a
Page the clip goes the helped way (web/helped.py).

  permissions  pages_show_list, pages_read_engagement, pages_manage_posts (Meta: "Reels Publishing API")
  up to 90 s   /{page}/video_reels: start -> bytes to rupload -> finish (the video id is known before the bytes go
               out, so an interrupted post is looked up and never sent twice)
  longer       /{page}/videos in one request; an answer that got lost is looked up among the Page's newest videos
"""

from __future__ import annotations

import time
from pathlib import Path

from . import platforms as PF
from .errors import ClipShiftError

REEL_MAX_S = 90.0
SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts")

_NO_PAGE = {
    "en": ("No Facebook Page is connected.", "Meta lets apps post to Pages only. Create a Page (free), press Connect again and tick it. Until then helped sharing is used."),
    "tr": ("Bağlı bir Facebook Sayfası yok.", "Meta, uygulamaların yalnızca Sayfalara paylaşmasına izin verir. Bir Sayfa oluşturun (ücretsiz), yeniden Bağlan'a basın ve onu işaretleyin. O zamana kadar yardımlı paylaşım kullanılır."),
    "es": ("No hay ninguna página de Facebook conectada.", "Meta solo deja publicar a las apps en páginas. Crea una página (gratis), pulsa Conectar otra vez y márcala. Mientras tanto se usa el envío con ayuda."),
    "pt": ("Nenhuma Página do Facebook está conectada.", "A Meta só deixa apps publicarem em Páginas. Crie uma Página (grátis), toque em Conectar de novo e marque-a. Até lá, o compartilhamento com ajuda é usado."),
    "de": ("Es ist keine Facebook-Seite verbunden.", "Meta lässt Apps nur auf Seiten posten. Erstelle eine Seite (kostenlos), klicke wieder auf Verbinden und wähle sie aus. Bis dahin wird mit Hilfe geteilt."),
    "fr": ("Aucune Page Facebook n'est connectée.", "Meta laisse les applis publier seulement sur des Pages. Crée une Page (gratuit), appuie de nouveau sur Connecter et coche-la. En attendant, le partage guidé est utilisé."),
    "hu": ("Nincs csatlakoztatott Facebook-oldal.", "A Meta csak oldalakra enged posztolni az appoknak. Hozz létre egy oldalt (ingyenes), nyomd meg újra a Csatlakozást, és jelöld be. Addig segített megosztás működik."),
    "ru": ("Страница Facebook не подключена.", "Meta разрешает приложениям публиковать только на Страницах. Создайте Страницу (бесплатно), снова нажмите «Подключить» и отметьте её. До этого используется публикация с помощью."),
    "ar": ("لا توجد صفحة Facebook مرتبطة.", "تسمح Meta للتطبيقات بالنشر على الصفحات فقط. أنشئ صفحة (مجانًا)، ثم اضغط على ربط مرة أخرى واخترها. حتى ذلك الحين تُستخدم المشاركة بمساعدة."),
    "zh": ("没有连接任何 Facebook 主页。", "Meta 只允许应用发布到主页。请创建一个主页（免费），再次点击“连接”并勾选它。在此之前使用辅助分享。"),
    "ja": ("Facebook ページが接続されていません。", "Meta はアプリからの投稿をページにだけ許可しています。ページを作成し（無料）、もう一度「接続」を押して選んでください。それまではサポート付きの共有を使います。"),
    "pl": ("Żadna strona na Facebooku nie jest połączona.", "Meta pozwala aplikacjom publikować tylko na stronach. Utwórz stronę (za darmo), naciśnij ponownie Połącz i zaznacz ją. Do tego czasu działa udostępnianie z pomocą."),
}


def no_page() -> ClipShiftError:
    from . import config

    return ClipShiftError(*(_NO_PAGE.get(str(config.get("ui_language") or "en")) or _NO_PAGE["en"]), code="no_page")


def _read(r, what: str) -> dict:
    try:
        d = r.json()
    except ValueError:
        d = {}
    if r.status_code < 400 and not (isinstance(d, dict) and d.get("error")):
        return d if isinstance(d, dict) else {}
    e = d.get("error") if isinstance(d, dict) else None
    e = e if isinstance(e, dict) else {"message": PF._ig_debug(r) or str(e or r.status_code)}
    code, sub = e.get("code"), e.get("error_subcode")
    hint = {190: "The sign-in expired or was revoked: connect Facebook again in Settings.",
            10: "The connection has no permission for this: connect Facebook again and allow everything.",
            200: "The connection has no permission for this: connect Facebook again and allow everything."}.get(code)
    raise PF.api_error("facebook", f"Facebook refused the {what}: {e.get('message') or r.status_code}.", hint,
                       f"{code}:{sub}" if sub else str(code if code is not None else r.status_code), r.status_code)


def _url(path: str) -> str:
    return f"{PF.fb_api()}/{PF.FB_VERSION}/{path}"


def _get(path: str, token: str, what: str, **params) -> dict:
    return _read(PF._http().get(_url(path), timeout=30, params={**params, "access_token": token}), what)


def _token() -> dict:
    tok = PF.load_token("facebook") or {}
    if not tok.get("access_token"):
        raise no_page()
    if float(tok.get("expires_at") or 0) and float(tok["expires_at"]) < time.time():
        PF.note_problem("facebook", "signed_out", "The Facebook sign-in expired.")
        raise PF.api_error("facebook", "The Facebook sign-in expired.", "Connect Facebook again in Settings.", "190", 401)
    return tok


def pages(token: str) -> list[dict]:
    """The Pages this access may post to (each with its own Page token)."""
    found: dict[str, dict] = {}
    for edge in ("me/accounts", "me/assigned_pages"):
        try:
            rows = _get(edge, token, "check", fields="id,name,access_token,tasks,picture{url}", limit="100").get("data")
        except ClipShiftError:
            continue
        for p in rows or []:
            if p.get("id") and p.get("access_token") and ("tasks" not in p or "CREATE_CONTENT" in (p.get("tasks") or [])):
                found.setdefault(str(p["id"]), p)
    return list(found.values())


def connect(token: str, expires_in: float = 0) -> dict:
    """Keep the Page the person shared at the sign-in (the one used before, else the first)."""
    perms = {p.get("permission") for p in _get("me/permissions", token, "check").get("data") or []
             if p.get("status") == "granted"}
    found = pages(token) if "pages_manage_posts" in perms else []
    if not found:
        raise no_page()
    old = (PF.load_token("facebook") or {}).get("user_id")
    page = next((p for p in found if str(p["id"]) == old), found[0])
    PF.save_token("facebook", {
        "access_token": page["access_token"], "user_token": token, "graph": "facebook", "official": True,
        "user_id": str(page["id"]), "account": page.get("name"), "handle": page.get("name"), "saved_at": time.time(),
        "connected_at": time.time(), "expires_at": time.time() + expires_in if expires_in > 0 else 0,
        "scope": ",".join(sorted(x for x in perms if x))})
    PF.note_problem("facebook", None)
    PF.save_avatar("facebook", ((page.get("picture") or {}).get("data") or {}).get("url"))
    return PF.status("facebook")


# ===================================================================== posting, step by step (multipost writes each down)


def start_reel() -> str:
    tok = _token()
    d = _read(PF._http().post(_url(f"{tok['user_id']}/video_reels"), timeout=60,
                              data={"upload_phase": "start", "access_token": tok["access_token"]}), "upload")
    if not d.get("video_id"):
        raise PF.api_error("facebook", "Facebook didn't create the upload.", "SharkyClips tries again.", "no_id", 500)
    return str(d["video_id"])


def send_reel(file: Path, video: str) -> None:
    tok = _token()
    with open(file, "rb") as f:
        r = PF._http().post(f"{PF.ig_upload_api()}/video-upload/{PF.FB_VERSION}/{video}", timeout=600, data=f, headers={
            "Authorization": f"OAuth {tok['access_token']}", "offset": "0", "file_size": str(file.stat().st_size),
            "Content-Type": "application/octet-stream"})
    _read(r, "upload")


def finish_reel(video: str, text: str, ai_label: bool = False) -> None:
    tok = _token()
    data = {"upload_phase": "finish", "video_id": video, "video_state": "PUBLISHED", "description": text,
            "access_token": tok["access_token"]}
    if ai_label:
        data["is_ai_generated"] = "true"
    _read(PF._http().post(_url(f"{tok['user_id']}/video_reels"), timeout=60, data=data), "post")


def post_video(file: Path, text: str) -> str:
    tok = _token()
    with open(file, "rb") as f:
        r = PF._http().post(_url(f"{tok['user_id']}/videos"), timeout=900, files={"source": (file.name, f, "video/mp4")},
                            data={"description": text, "published": "true", "access_token": tok["access_token"]})
    vid = _read(r, "post").get("id")
    if not vid:
        raise PF.api_error("facebook", "Facebook didn't confirm the post.", "Look at your Page before you share it again.",
                           "no_id", 400)
    return str(vid)


def state(video: str) -> dict:
    """{"out": live on the Page, "failed": text or None, "url"}"""
    tok = _token()
    d = _get(video, tok["access_token"], "check", fields="status,permalink_url")
    st = d.get("status") or {}
    pub = st.get("publishing_phase") or {}
    bad = next(((st.get(k) or {}).get("error") for k in ("processing_phase", "publishing_phase") if (st.get(k) or {}).get("error")), None)
    failed = st.get("video_status") in ("error", "expired", "upload_failed") or bad
    url = str(d.get("permalink_url") or "")
    return {"out": pub.get("publish_status") == "published" or pub.get("status") in ("complete", "completed"),
            "failed": ((bad or {}).get("message") if isinstance(bad, dict) else None) or ("Facebook couldn't use the video" if failed else None),
            "url": "https://www.facebook.com" + url if url.startswith("/") else url or f"https://www.facebook.com/reel/{video}"}


def recent() -> list[dict]:
    tok = _token()
    return list(_get(f"{tok['user_id']}/videos", tok["access_token"], "check",
                     fields="id,description,created_time,permalink_url", limit="10").get("data") or [])
