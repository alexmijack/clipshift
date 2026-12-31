"""API of the editing tools (1.2.4): edit plans for the live preview, manual clips, the
music library, the brand kit and the word lists. Included by app.py (before its /api 404)."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from .. import config, languages
from .. import clips as clips_mod
from ..clips import ClipOptions, Facecam
from ..edit import brand, fillers, manual, music, profanity
from ..edit import plan as plan_mod
from ..errors import ClipShiftError
from ..procs import no_window
from . import state

router = APIRouter()


def _app():
    from . import app as appmod  # lazy: app.py imports this module

    return appmod


# ------------------------------------------------------------------ live preview


@router.post("/api/projects/{project_id}/candidates/{cid}/plan")
def api_plan(project_id: str, cid: str, body: dict | None = None) -> dict:
    """What the render would do to this clip (cuts, bleeps, zoom, music), in source time,
    for the live preview. body: {"options": {...}, "edit": {...}} override the saved ones."""
    body = body or {}
    A = _app()
    project = A._project(project_id)
    review = state.load_review(project)
    cand = A._cand(project, cid)
    if "edit" in body:
        review = {**review, "edits": {**review["edits"], cid: state.clean_edit(body["edit"]) or {}}}
    if "music" in body:  # None = the AI's suggestion, "" = no music, else a song
        m = dict(review["music"])
        if body["music"] is None:
            m.pop(cid, None)
        else:
            m[cid] = str(body["music"])
        review = {**review, "music": m}
    eff = state.effective_cand(cand, review)
    opts = ClipOptions.from_dict({**review["options"], **(body.get("options") or {})})
    fps = max(1, round(min(60.0, float(project.load_meta().get("fps") or 30))))
    plan = plan_mod.build(project, eff, opts, vertical=body.get("frame") != "wide", fps=fps)
    out = plan.to_dict()
    out["clip_id"] = cid
    out["suggestion"] = music.suggest(eff, project.load_meta().get("mode"))
    # plan.brand is now a list of active presets; return first for backward compat
    out["brand_preset"] = plan.brand[0] if isinstance(plan.brand, list) and plan.brand else plan.brand
    if body.get("frame") != "wide":
        fc = body["facecam"] if "facecam" in body else review.get("facecam")
        w, h = _source_size(project)
        out["geometry"] = clips_mod.preview_geometry(opts.layout, w, h, Facecam.from_dict(fc))
        out["safe_zones"] = safe_zones()
        out["graphics"] = clips_mod.preview_graphics(plan, opts, Facecam.from_dict(fc), w, h)
        out["text"] = text_geometry(opts, Facecam.from_dict(fc))  # 1.2.93
        if body.get("samples"):  # the render's zoom at these source times (preview check)
            lay = out["geometry"]["layout"]
            out["samples"] = [clips_mod.picture_at(plan, lay, float(t)) for t in list(body["samples"])[:200]]
            if out["graphics"]:  # 1.2.58: what the renderer draws at these moments (preview check)
                for s in out["samples"]:
                    s["gfx"] = clips_mod.graphics_at(out["graphics"], s["tm"])
    return out


def live_gaps(opts: ClipOptions, plan, layout: str) -> list[str]:
    """The render parts the live preview leaves out (the rest - cut, zoom, captions, hook / banner,
    graphics, bleeps, cuts and speed-ups - it shows the way the renderer makes them)."""
    fx = getattr(plan, "fx", None)
    gaps = []
    if getattr(plan, "music", None) is not None:
        gaps.append("music")
    # 1.2.102: the slow-motion replay plays in the live preview too (live_view "replays"); a meme freeze doesn't
    if fx is not None and any(i.kind == "freeze" for i in getattr(fx, "inserts", None) or []):
        gaps.append("freeze")
    if fx is not None and getattr(fx, "bubbles", None):
        gaps.append("bubbles")
    if getattr(plan, "dub", None) is not None:
        gaps.append("dub")
    if opts.track == "auto" and layout == "crop":
        gaps.append("track")
    if opts.hook_flash:
        gaps.append("flash")
    if getattr(plan, "intro_s", 0) or getattr(plan, "outro_s", 0):
        gaps.append("intro")
    return gaps


def live_view(project, cid: str) -> dict:
    """1.2.93 live preview of a clip that has no video yet: the render plan made with the very options
    the clip is rendered with when it's shared (platforms_api._render_options: Easy's choices or
    Pro's), plus where the renderer puts the captions, hook and banner. One source: the preview cuts
    the picture with the plan's geometry (previewMath.ts = clips.split_rects) and bleeps the plan's
    own bleep_src. Reads only: never starts a render or any other job (test_live_preview.py)."""
    from .platforms_api import _render_options

    A = _app()
    review = state.load_review(project)
    cand = state.effective_cand(A._cand(project, cid), review)
    opts_d, hook = _render_options(project, cand)
    opts = ClipOptions.from_dict({**opts_d, "hook_text": hook})
    fps = max(1, round(min(60.0, float(project.load_meta().get("fps") or 30))))
    plan = plan_mod.build(project, cand, opts, vertical=True, fps=fps)
    out = plan.to_dict()
    out["clip_id"] = cid
    # plan.brand is now a list of active presets; return first for backward compat
    out["brand_preset"] = plan.brand[0] if isinstance(plan.brand, list) and plan.brand else plan.brand
    fc_d = review.get("facecam")
    fc = Facecam.from_dict(fc_d)
    w, h = _source_size(project)
    out["geometry"] = clips_mod.preview_geometry(opts.layout, w, h, fc)
    out["graphics"] = clips_mod.preview_graphics(plan, opts, fc, w, h)
    out["text"] = text_geometry(opts, fc)
    layout = out["text"]["layout"]
    from .easy import _lang

    lang = _lang(project)
    if opts.subtitle_lang and opts.subtitle_lang != lang:
        out_gap = ["translate"]
    else:
        out_gap = []
    # the hook text the renderer burns in (clips.clip_text): yours, else the clip's publish hook, else its
    # first sentence; an empty text here would leave the hook out of the preview only
    hook_shown = opts.hook_text or (cand.get("publish") or {}).get("hook_text") or clips_mod.first_sentence(cand.get("text") or "")
    out["live"] = {"options": opts.to_dict(), "hook": hook_shown if opts.hook and not opts.banner else "",
                   "banner": opts.banner, "facecam": fc_d, "gaps": live_gaps(opts, plan, layout) + out_gap,
                   "language": lang, "replay": replay_info(project, cand, opts, plan),
                   "question": question_info(project, cand, opts, plan, bool(hook_shown) and opts.hook)}
    out["replays"] = live_replays(plan)
    return out


def question_info(project, cand: dict, opts: ClipOptions, plan, hook: bool) -> dict:
    """1.2.109 the Edit sheet's "Question at the end": on, its text, and from which moment of the recording the live
    preview shows it (the same window the renderer uses; None = the clip is too short)."""
    from .. import easy as E
    from .. import question

    prefs = E.clip_prefs(E.load(project), cand["id"])
    fxp = plan.fx
    w = question.window(plan.out_duration + (fxp.extra if fxp is not None else 0.0), hook=hook and not opts.banner)
    src = None
    if w is not None:
        t = w[0]
        if fxp is not None:  # the last moment of the cut clip that is still before it
            lo, hi = 0.0, plan.out_duration
            for _ in range(30):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if fxp.final(mid) < w[0] else (lo, mid)
            t = hi
        src = round(_src_at(plan, t), 3)
    return {"on": question.is_on(prefs), "pref": prefs["question"], "text": opts.question, "own": bool(prefs["question_text"]),
            "from": src, "ai": _app().llm_available()}


def replay_info(project, cand: dict, opts: ClipOptions, plan) -> dict:
    """1.2.102 the Edit sheet's "Slow-motion replay" switch: on (this clip gets one), possible (the clip has
    a big moment: pentakill, ace, a steal, a 3+ multikill, a clutch...), what moment, and the clip's own pref."""
    from .. import easy as E
    from ..edit import fx as fx_mod

    ev = fx_mod.replay_event(cand, plan)
    pref = E.clip_prefs(E.load(project), cand["id"]).get("replay")
    on = getattr(opts, "replay", "off") == "auto"
    made = any(i.kind == "replay" for i in (plan.fx.inserts if plan.fx is not None else []))
    return {"on": on, "possible": ev is not None, "code": ev["code"] if ev else None, "pref": pref,
            "in_clip": made, "no_room": on and ev is not None and not made}


def _src_at(plan, out_t: float) -> float:
    """Output time (after cuts) -> source time (the inverse of EditPlan.to_out)."""
    for (a, b), off in zip(plan.keep, plan._offsets, strict=False):
        if out_t <= off + (b - a) + 1e-6:
            return a + max(0.0, out_t - off)
    return plan.end


def live_replays(plan) -> list[dict]:
    """The replays as the live preview plays them: at source time `at` it jumps back to `src` and plays to
    `src_end` at `rate`, then goes on from `at` (the render splices the same part in, edit/fx.py)."""
    from ..edit import fx as fx_mod

    if plan.fx is None:
        return []
    return [{"at": round(_src_at(plan, i.at), 3), "src": i.src, "src_end": i.src_end, "rate": fx_mod.REPLAY_SPEED,
             "dur": i.dur} for i in plan.fx.inserts if i.kind == "replay"]


def text_geometry(opts: ClipOptions, fc) -> dict:
    """Where the plain 9:16 render puts captions, hook and banner (clips.render_geometry with the
    Shorts safe zone when it's on), for the live preview: the same numbers ass_for() uses."""
    spec = clips_mod.with_safe_zone(clips_mod.OutputSpec(), opts)
    layout, geo = clips_mod.render_geometry(spec, opts, fc)
    cap_y = geo.cap_y if geo.cap_y is not None else (clips_mod.SPLIT_TOP if layout == "split" else 1390)
    hook_y = geo.hook_y if geo.hook_y is not None else (120 if layout != "fit" else 330)
    return {"layout": layout, "cap_x": geo.cap_x, "cap_y": cap_y, "hook_y": hook_y,
            "banner_y": clips_mod.banner_y(geo, layout), "scale": geo.scale,
            "margin_l": geo.margin_l, "margin_r": geo.margin_r, "question_y": clips_mod.question_y(geo, layout, opts)}


@router.get("/api/projects/{project_id}/candidates/{cid}/live")
def api_live(project_id: str, cid: str) -> dict:
    return live_view(_app()._project(project_id), cid)


def safe_zones() -> dict:
    """The platforms' own buttons / title areas on a 1080x1920 canvas (top, right, bottom, left):
    the same numbers the export presets keep captions out of (export.PRESETS), for the preview's
    platform overlay (1.2.45)."""
    from ..export import PRESETS

    return {k: list(PRESETS[p].safe) for k, p in (("shorts", "youtube_shorts"), ("tiktok", "tiktok"),
                                                   ("reels", "instagram_reels"))}


# ------------------------------------------------------------------ final preview (1.2.45)

FINAL_SIZE = (540, 960)


def _final_dir(project) -> "Any":
    return project.cache_dir / "final"


def _final_state(project, cid: str) -> dict:
    from ..project import read_json

    p = _final_dir(project) / f"{cid}.json"
    d = read_json(p) if p.is_file() else {}
    f = _final_dir(project) / f"{cid}.mp4"
    return {**(d if isinstance(d, dict) else {}), "ready": f.is_file() and bool(d)}


def submit_final_preview(project_id: str, cid: str, options: dict | None, hook: str | None):
    """The file that would go to the platforms, small (540x960): render_clip itself - the same
    plan, cuts, captions, sound mix, bleeps and bleep check as the clip / export - only the last
    scale differs. Its bleep moments come back with it (preview check)."""
    from ..clips import OutputSpec, render_clip
    from ..project import write_json_atomic

    A = _app()
    project = A._project(project_id)

    def run(job):
        review = state.load_review(project)
        cand = state.effective_cand(A._cand(project, cid), review)
        opts_d = {**review["options"], **(options or {})}
        hk = hook if hook is not None else review["hooks"].get(cid, cand.get("default_hook") or "")
        opts = ClipOptions.from_dict({**opts_d, "hook_text": hk})
        if opts.loop:
            from .retention import polish_loop

            polish_loop(project, cand, opts)
        if opts.memes != "off":
            from .retention import polish_memes

            polish_memes(project, cand, opts)
        out = _final_dir(project)
        out.mkdir(parents=True, exist_ok=True)
        dest = out / f"{cid}.mp4"
        tmp = out / f"{cid}.part.mp4"
        spec = OutputSpec(width=FINAL_SIZE[0], height=FINAL_SIZE[1], audio_k=160)
        A.jobs.update(job, stage="rendering", progress=0.0)
        res = render_clip(project, cand, opts, Facecam.from_dict(review.get("facecam")), tmp,
                          on_progress=lambda s: A.jobs.update(job, progress=min(1.0, s / max(cand["duration"], 0.1))),
                          spec=spec, on_stage=lambda n: A.jobs.update(job, stage=n, progress=None))
        tmp.replace(dest)
        fps = max(1, round(min(60.0, float(project.load_meta().get("fps") or 30))))
        plan = plan_mod.build(project, cand, opts, vertical=True, fps=fps)  # after the check: its widened bleeps
        info = {"at": state.now_iso(), "fingerprint": plan.fingerprint(), "duration": round(plan.out_duration, 3),
                "bleeps": [[round(a, 4), round(b, 4)] for a, b in plan.bleeps],
                "bleep_src": [[round(a, 4), round(b, 4)] for a, b in plan.bleep_src],
                "bleep_mode": plan.bleep_mode, "size": res.size_bytes,
                "bleep_report": (res.info or {}).get("bleep_report")}
        write_json_atomic(out / f"{cid}.json", info)
        return {"clip_id": cid, **info}

    return A.jobs.submit("final_preview", "gpu", project_id, {"clip_id": cid, "title": cid}, run,
                         key=f"final_preview:{project_id}:{cid}")


@router.post("/api/projects/{project_id}/candidates/{cid}/final-preview")
def api_final_preview(project_id: str, cid: str, body: dict | None = None) -> dict:
    body = body or {}
    job = submit_final_preview(project_id, cid, body.get("options"), body.get("hook"))
    return {"job": job.to_dict()}


@router.get("/api/projects/{project_id}/candidates/{cid}/final-preview")
def api_final_preview_state(project_id: str, cid: str) -> dict:
    return _final_state(_app()._project(project_id), cid)


@router.get("/api/projects/{project_id}/candidates/{cid}/final-preview.mp4")
def api_final_preview_file(project_id: str, cid: str):
    project = _app()._project(project_id)
    f = _final_dir(project) / f"{cid}.mp4"
    if not f.is_file():
        raise ClipShiftError("Make the final preview first.")
    return FileResponse(f, media_type="video/mp4", headers={"Cache-Control": "no-store"})


_SIZES: dict[tuple[str, float], tuple[int, int]] = {}


def _source_size(project) -> tuple[int, int]:
    """The picture size the renderer works with (clips.source_size, cached per file)."""
    meta = project.load_meta()
    src = project.source_path
    if src is None:
        return int(meta.get("width") or 1920), int(meta.get("height") or 1080)
    key = (str(src), src.stat().st_mtime)
    if key not in _SIZES:
        w, h, _ = clips_mod.source_size(src, meta)
        _SIZES[key] = (w, h)
    return _SIZES[key]


# ------------------------------------------------------------------ manual clips


@router.post("/api/projects/{project_id}/candidates")
def api_manual_add(project_id: str, body: dict) -> dict:
    """A clip marked by hand (I/O). It gets the AI analysis like the others."""
    A = _app()
    project = A._project(project_id)
    if not (project.dir / "highlights.json").is_file():
        raise ClipShiftError("Find the highlights first; manual clips are added next to them.")
    try:
        start, end = float(body["start"]), float(body["end"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ClipShiftError("Mark an in point (I) and an out point (O) first.") from exc
    cand = manual.add(project, start, end)
    job = None
    if A.llm_available() and config.get("auto_analyze") is not False:
        lang = None  # 1.2.99: the project's language now, never the old analysis' one
        job = A.submit_analyze(project.id, lang=lang, ranks=[cand["rank"]]).to_dict()
    return {"candidate": state.candidate_view(cand), "job": job}


@router.delete("/api/projects/{project_id}/candidates/{cid}")
def api_manual_delete(project_id: str, cid: str) -> dict:
    project = _app()._project(project_id)
    if not manual.remove(project, cid):
        raise ClipShiftError("Only clips you marked yourself can be removed.")
    review = state.load_review(project)
    state.save_review(project, {"accepted": [c for c in review["accepted"] if c != cid],
                                "rejected": [c for c in review["rejected"] if c != cid]})
    return {"removed": True}


# ------------------------------------------------------------------ music library


def _music_view() -> dict:
    return {"folder": str(music.folder()), "tracks": music.library(), "moods": list(music.MOODS),
            "credit_template": str(config.get("music_credit") or "Music: {title} by {artist}"),
            "credit_enabled": config.get("music_credit_enabled") is not False}


@router.get("/api/music")
def api_music() -> dict:
    return _music_view()


@router.put("/api/music/settings")
def api_music_settings(body: dict) -> dict:
    changes: dict[str, Any] = {}
    if "credit_template" in body:
        tpl = " ".join(str(body["credit_template"] or "").split())[:160]
        changes["music_credit"] = tpl or None
    if "credit_enabled" in body:
        changes["music_credit_enabled"] = bool(body["credit_enabled"])
    if changes:
        config.update(**changes)
    return _music_view()


def submit_music_analysis():
    A = _app()

    def run(job):
        def progress(i: int, n: int, name: str) -> None:
            A.jobs.update(job, stage="analyzing_music", progress=i / max(n, 1), detail={"name": name})

        return music.analyze_pending(progress)

    # CPU work in the downloads lane: it never waits for a long render batch. Governed like any job.
    return A.jobs.submit("music", "io", None, {}, run, key="music")


@router.put("/api/music/upload")
async def api_music_upload(request: Request, filename: str) -> dict:
    dest = music.upload_target(filename)
    part = dest.with_name("." + dest.name + ".part")
    size = 0
    try:
        with open(part, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > music.MAX_BYTES:
                    raise ClipShiftError("This file is larger than 200 MB.")
                f.write(chunk)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    if size == 0:
        part.unlink(missing_ok=True)
        raise ClipShiftError("The uploaded file is empty.")
    part.replace(dest)
    t = music.finish_upload(dest)
    submit_music_analysis()
    return t


@router.post("/api/music/analyze")
def api_music_analyze() -> dict:
    return submit_music_analysis().to_dict()


@router.put("/api/music/{name}")
def api_music_update(name: str, body: dict) -> dict:
    return music.update(name, body)


@router.delete("/api/music/{name}")
def api_music_delete(name: str) -> dict:
    return {"removed": music.delete(name)}


@router.get("/api/music/{name}/audio")
def api_music_audio(name: str):
    path = music.path_of(name)
    if path is None:
        raise ClipShiftError("This song isn't in the music folder any more.")
    return FileResponse(path)


@router.post("/api/music/open")
def api_music_open(request: Request) -> dict:
    """Open the music folder in Explorer / Finder (only from this computer)."""
    if not _app()._is_local(request):
        raise ClipShiftError("The folder can only be opened on the computer running ClipShift.")
    path = str(music.folder())
    opener = {"win32": "explorer", "darwin": "open"}.get(sys.platform, "xdg-open")
    subprocess.Popen([opener, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **no_window())  # noqa: S603
    return {"ok": True, "folder": path}


# ------------------------------------------------------------------ brand kit


def _brand_view() -> dict:
    data = brand.load()
    return {**data, "positions": list(brand.POSITIONS)}


@router.get("/api/brand")
def api_brand() -> dict:
    return _brand_view()


@router.put("/api/brand")
def api_brand_put(body: dict) -> dict:
    presets = body.get("presets")
    if not isinstance(presets, list):
        raise ClipShiftError("Send the list of brand presets.")
    # Support both old 'active' (single string) and new 'active_ids' (array)
    active_ids = body.get("active_ids")
    if active_ids is None:
        # Backward compat: single active
        active = body.get("active")
        active_ids = [active] if active else []
    # brand.save will generate IDs for new presets; use returned data for active_ids
    saved = brand.save(presets, active_ids)
    # If no active_ids provided and we have presets, default to first
    if not saved["active_ids"] and saved["presets"]:
        saved["active_ids"] = [saved["presets"][0]["id"]]
    return saved


@router.get("/api/brand/channel")
def api_brand_channel() -> dict:
    """Brand kit > Channel text: channel hashtags, tag names and the socials block."""
    return _channel_view()


@router.put("/api/brand/channel")
def api_brand_channel_put(body: dict) -> dict:
    brand.save_channel_text(body or {})
    return _channel_view()


def _channel_view() -> dict:

    from .. import languages

    lang = languages.content_language()
    return {**brand.channel_text(), "default_headings": brand.SOCIAL_HEADINGS,
            "preview": brand.socials_block(lang), "preview_lang": lang}


# ------------------------------------------------------------------ My style (titles / descriptions)


def _style_view() -> dict:
    from ..titles import style

    g = style.glossary()
    return {"profile": style.load(), "exists": style.exists(), "glossary": g,
            "builtin_corrections": style.BUILTIN_CORRECTIONS, "games": _style_games(),
            "folder": str(style.folder())}


def _style_games() -> list[dict]:
    from ..titles import banks

    return [{"id": gid, "name": banks.get(gid).get("name") or gid} for gid in banks.ids() if gid != banks.GENERIC]


@router.get("/api/brand/style")
def api_brand_style() -> dict:
    """Brand kit > My style: the creator's example titles / descriptions and the gamer glossary."""
    return _style_view()


@router.put("/api/brand/style")
def api_brand_style_put(body: dict) -> dict:
    from ..titles import style

    body = body or {}
    if isinstance(body.get("profile"), dict):
        style.save(body["profile"])
    if isinstance(body.get("glossary"), dict):
        style.save_glossary(body["glossary"])
    return _style_view()


@router.post("/api/brand/style/sample")
def api_brand_style_sample() -> dict:
    """Start My style from the generic sample (only when there is no profile yet)."""
    from ..titles import style

    if style.exists() and style.load()["examples"]:
        raise ClipShiftError("There is a style profile already.")
    style.load_sample()
    return _style_view()


# ------------------------------------------------------------------ game banks (titles / hashtags / tags)


@router.get("/api/studio/games")
def api_games() -> dict:
    from ..titles import banks

    return {"games": [_game_view(g) for g in banks.ids()]}


def _game_view(gid: str) -> dict:
    from ..titles import banks

    bank = banks.get(gid)
    if gid != banks.GENERIC:  # show the game's own events / moments, not the generic fallback ones
        own = banks.merge(banks._builtin(gid), banks._user_all().get(gid) or {})
        bank = {**bank, "events": own.get("events", {}), "moments": own.get("moments", {})}
    return {"id": gid, "name": bank.get("name") or "", "custom": banks.is_custom(gid),
            "builtin": gid in banks.BUILTIN, "bank": {k: v for k, v in bank.items() if not k.startswith("_")}}


@router.put("/api/studio/games/{gid}")
def api_game_put(gid: str, body: dict) -> dict:
    from ..titles import banks

    data = body.get("bank") if isinstance(body, dict) else None
    errs = banks.validate(data)
    if errs:
        raise ClipShiftError("This game bank can't be saved.", " ".join(errs[:4]))
    try:
        banks.save_user(gid, data)
    except ValueError as exc:
        raise ClipShiftError("Use a short id: lowercase letters, numbers and _.") from exc
    return _game_view(gid)


@router.delete("/api/studio/games/{gid}")
def api_game_reset(gid: str) -> dict:
    """Back to the built-in bank (a game the user added is removed)."""
    from ..titles import banks

    banks.save_user(gid, None)
    return {"games": [_game_view(g) for g in banks.ids()]}


@router.put("/api/brand/{pid}/logo")
async def api_brand_logo(pid: str, request: Request, filename: str = "logo.png") -> dict:
    data = await request.body()
    brand.store_logo(pid, data, filename)
    return _brand_view()


@router.delete("/api/brand/{pid}/logo")
def api_brand_logo_delete(pid: str) -> dict:
    brand.remove_logo(pid)
    return _brand_view()


@router.get("/api/brand/{pid}/logo")
def api_brand_logo_file(pid: str):
    path = brand.logo_path(brand.get(pid))
    if path is None:
        raise ClipShiftError("This preset has no logo.")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


# 1.2.116 ad insert: one video per preset, played N times at start / middle / end
@router.put("/api/brand/{pid}/ad")
async def api_brand_ad(pid: str, request: Request, filename: str = "ad.mp4") -> dict:
    data = await request.body()
    brand.store_ad(pid, data, filename)
    return _brand_view()


@router.delete("/api/brand/{pid}/ad")
def api_brand_ad_delete(pid: str) -> dict:
    brand.remove_ad(pid)
    return _brand_view()


@router.get("/api/brand/{pid}/ad")
def api_brand_ad_file(pid: str):
    path = brand.ad_path(brand.get(pid))
    if path is None:
        raise ClipShiftError("This preset has no ad video.")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


# 1.2.116 retention video: stacked above / below the clip, muted, loops to the clip's length
@router.put("/api/brand/{pid}/retention")
async def api_brand_retention(pid: str, request: Request, filename: str = "retention.mp4") -> dict:
    data = await request.body()
    brand.store_retention(pid, data, filename)
    return _brand_view()


@router.delete("/api/brand/{pid}/retention")
def api_brand_retention_delete(pid: str) -> dict:
    brand.remove_retention(pid)
    return _brand_view()


@router.get("/api/brand/{pid}/retention")
def api_brand_retention_file(pid: str):
    path = brand.retention_path(brand.get(pid))
    if path is None:
        raise ClipShiftError("This preset has no retention video.")
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


# ------------------------------------------------------------------ license (1.2.114)


@router.get("/api/license")
def api_license() -> dict:
    """Current license tier and features. Owner always gets Pro. An account token close to its
    end is renewed in the background; the answer always comes from the local sealed record."""
    from .. import license as license_mod

    try:
        license_mod.refresh_account_if_due()
    except Exception:  # noqa: BLE001 - a renewal problem never breaks the license card
        pass
    return license_mod.get_license()


@router.post("/api/license/activate")
def api_license_activate(body: dict) -> dict:
    """Activate a Pro license key (old keys from Paddle, Robokassa or manual issuance)."""
    from .. import license as license_mod

    key = body.get("license_key")
    email = body.get("email")
    if not key or not email:
        raise ClipShiftError("Send license_key and email.")
    return license_mod.activate_license(key, email, "pro", None, "manual")


@router.post("/api/license/request-code")
def api_license_request_code(body: dict) -> dict:
    """Email a 6-digit sign-in code (1.2.125 account sign-in)."""
    from .. import license as license_mod

    return license_mod.request_login_code(str(body.get("email") or ""))


@router.post("/api/license/verify")
def api_license_verify(body: dict) -> dict:
    """Sign in with the emailed code; stores a PC-bound signed token (valid offline up to 30 days)."""
    from .. import license as license_mod

    return license_mod.verify_login_code(
        str(body.get("email") or ""), str(body.get("code") or ""),
        str(body.get("device_name") or "") or None,
    )


@router.post("/api/license/deactivate")
def api_license_deactivate() -> dict:
    """Sign out on this PC and go back to Free."""
    from .. import license as license_mod

    return license_mod.account_signout()


# ------------------------------------------------------------------ word lists


def _lists_view() -> dict:
    custom_p = config.get("profanity_lists") or {}
    custom_f = config.get("filler_lists") or {}
    out: dict[str, Any] = {"profanity": {}, "fillers": {},
                           "silence_ms": {k: plan_mod.silence_ms(k) for k in ("light", "strong")},
                           "silence_default_ms": plan_mod.CUT_DEFAULT_MS}
    for code in languages.codes():
        out["profanity"][code] = {"words": profanity.word_list(code), "default": profanity.DEFAULTS.get(code, []),
                                  "custom": isinstance(custom_p.get(code), list)}
        out["fillers"][code] = {**fillers.lists(code), "default": fillers.DEFAULTS.get(code, {"sure": [], "maybe": []}),
                                "custom": isinstance(custom_f.get(code), dict)}
    out["learned"] = _learned_view()
    return out


def _learned_view() -> dict:
    """Swears learned from manual bleeps / unbleeps (edit/swearlearn.py), per language."""
    from ..edit import swearlearn

    out: dict[str, Any] = {}
    for code in languages.codes():
        add, ign = swearlearn.words(code, "add"), swearlearn.words(code, "ignore")
        if add or ign:
            def row(k: str, v: dict) -> dict:
                return {"word": k, "n": int(v.get("n", 0)), "spk": dict(v.get("spk") or {}), "last": v.get("last")}

            out[code] = {"add": sorted((row(k, v) for k, v in add.items()), key=lambda r: -r["n"]),
                         "ignore": sorted((row(k, v) for k, v in ign.items()), key=lambda r: -r["n"])}
    return out


@router.delete("/api/wordlists/learned")
def api_learned_delete(lang: str, word: str, kind: str = "add") -> dict:
    from ..edit import swearlearn

    languages.require(lang)
    if kind not in ("add", "ignore"):
        raise ClipShiftError("Unknown list.")
    swearlearn.remove(lang, word, kind)
    return _lists_view()


def _words(v) -> list[str]:
    out: list[str] = []
    for w in v if isinstance(v, list) else []:
        w = " ".join(str(w).split())[:60]
        if w and w not in out:
            out.append(w)
    return out[:500]


@router.get("/api/wordlists")
def api_wordlists() -> dict:
    return _lists_view()


@router.put("/api/wordlists")
def api_wordlists_put(body: dict) -> dict:
    changes: dict[str, Any] = {}
    if isinstance(body.get("profanity"), dict):
        cur = dict(config.get("profanity_lists") or {})
        for code, words in body["profanity"].items():
            languages.require(code)
            if words is None:  # back to the built-in list
                cur.pop(code, None)
            else:
                cur[code] = _words(words)
        changes["profanity_lists"] = cur
    if isinstance(body.get("fillers"), dict):
        cur = dict(config.get("filler_lists") or {})
        for code, val in body["fillers"].items():
            languages.require(code)
            if val is None:
                cur.pop(code, None)
            elif isinstance(val, dict):
                cur[code] = {"sure": _words(val.get("sure")), "maybe": _words(val.get("maybe"))}
        changes["filler_lists"] = cur
    if isinstance(body.get("silence_ms"), dict):
        cur = dict(config.get("cut_silence_ms") or {})
        for k in ("light", "strong"):
            if k in body["silence_ms"]:
                cur[k] = int(max(150, min(5000, int(body["silence_ms"][k]))))
        changes["cut_silence_ms"] = cur
    if changes:
        config.update(**changes)
    return _lists_view()


def music_credit_for(clip_info: dict | None) -> str | None:
    """Credit line for a rendered clip / export that used a song (when the setting is on)."""
    m = (clip_info or {}).get("music")
    if not m or config.get("music_credit_enabled") is False:
        return None
    return music.credit_line(m)


__all__ = ["router", "music_credit_for", "submit_music_analysis"]
