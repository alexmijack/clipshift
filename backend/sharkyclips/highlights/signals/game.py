"""Game events read from the screen (and optional sound clips) as a highlight signal.

Kills, multikills, objectives, deaths and result screens become reason events (codes like
"lol_pentakill", "df_multikill" with value "3") and lift the hype curve around them: a ramp
during the build-up before the event, full strength over the event itself (all kills of a
multikill), a short tail after. Bigger events lift more (pentakill >> double kill).

The span of each event also goes into meta["spans"]: the candidate picker extends a clip so
the whole event fits, with build-up before it.

Skipped (weight re-normalized away) when the game isn't one with a HUD preset, the user chose
"Other", or OCR isn't installed.
"""

from __future__ import annotations

import numpy as np

from .base import ReasonEvent, Signal, SignalResult, SignalUnavailable, register

BUILD_UP = 6.0  # seconds before an event that are lifted (ramping up)
TAIL = 3.0  # seconds after
MIN_STRENGTH_FOR_SPAN = 0.3  # small events (an assist) don't force clip boundaries


@register
class GameSignal(Signal):
    name = "game"
    version = 1

    def check(self, ctx) -> None:
        from ...game import SCANNABLE, lolmatch, ocr, resolve

        info = resolve(ctx.project)
        ctx.game_info = info
        ctx.live_match = None
        if info["game"] in ("lol", None) and info["choice"] in ("auto", "lol"):
            # 1.2.89: the game's own match events (exact), no screen reading needed
            ctx.live_match = lolmatch.ensure(ctx.project)
            if ctx.live_match is not None:
                return
        if not info["game"]:
            if info["choice"] == "other":
                raise SignalUnavailable("game set to Other")
            raise SignalUnavailable(f"game not recognized ({info['why']})")
        if info["game"] not in SCANNABLE:
            raise SignalUnavailable(f"no HUD scanner for {info['game']} (game profile without HUD rules)")
        if not ocr.installed():
            raise SignalUnavailable("OCR not installed (python -m pip install rapidocr)")
        if ctx.project.source_path is None:
            raise SignalUnavailable("no video file")

    def compute(self, ctx) -> SignalResult:
        from ... import game
        from ...ui import time_progress

        info = ctx.game_info
        live = getattr(ctx, "live_match", None)
        if live is not None:
            gid, sc, sound_info = "lol", {"stats": {}}, {}
            events = [dict(e) for e in live["events"]]
        else:
            gid = info["game"]
            with time_progress() as prog:
                task = prog.add_task("Reading the game HUD", total=ctx.duration)  # job stage "reading_hud"
                sc = game.scan(ctx.project, gid, on_progress=lambda d, _total: prog.update(task, completed=d))
            try:
                hits, sound_info = game.sound_matches(ctx.project, gid)
            except Exception as exc:  # a broken reference clip must not stop the analysis
                hits, sound_info = [], {"error": str(exc)}
            events = game.combine(gid, sc, hits)

        n = ctx.n
        scores = np.zeros(n)
        spans = []
        for e in events:
            s = float(e["strength"])
            a, b = float(e["start"]), float(e["end"])
            # 1.2.53: a game profile sets its own build-up / reaction time per event
            pre, post = max(1.0, float(e.get("pre", BUILD_UP))), max(1.0, float(e.get("post", TAIL)))
            lo, hi = max(0, int(a - pre)), min(n - 1, int(np.ceil(b + post)))
            for i in range(lo, hi + 1):
                if i < a:
                    w = 0.45 + 0.55 * (1 - (a - i) / pre)
                elif i <= b + 1:
                    w = 1.0
                else:
                    w = max(0.0, 1 - (i - b - 1) / post)
                scores[i] = max(scores[i], s * w)
            if s >= MIN_STRENGTH_FOR_SPAN:
                spans.append([round(a, 2), round(b, 2), round(s, 3)])

        reasons = []
        for e in events:
            # df_multikill: how many kills; LoL: the champion ("Quadra kill · Yasuo").
            value = e.get("value") if e["code"] == "df_multikill" else e.get("champion")
            reasons.append(ReasonEvent(float(e["t"]), e["code"], value, float(e["strength"])))
        return SignalResult(self.name, scores, reasons, {
            "game": gid, "detected_by": "LoL match data" if live is not None else info["why"],
            "events": len(events), "spans": spans,
            "champion": live.get("champion") if live is not None else game.champion_name(sc),
            **({"live": {"confidence": live["confidence"], "clues": live.get("clues"),
                         "matches": [m["file"] for m in live.get("matches") or []]}} if live is not None else {}),
            "scan": {k: sc["stats"].get(k) for k in ("decoder", "seconds", "speed", "ocr_calls")},
            "sounds": len(sound_info.get("clips", [])),
        })
