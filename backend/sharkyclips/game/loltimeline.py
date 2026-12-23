"""The match timeline's LoL layer (1.2.93): EVERY event of a match file in video time, each marked as
yours, your team's or the enemy's - the clip events (lolmatch.player_events) only keep yours.

    kind   kill | death | multikill (n 2-5) | ace | baron | dragon | first_blood
    side   me (you did it / took part / died) | ally | enemy | other (no roster: older match files)

A kill is the killer's: your kill = "me", an ally's kill = "ally", an enemy's kill = "enemy" (also
when it was an ally who died). Your death is kind "death", side "me". The team of the other players
comes from the match file's roster (1.2.93 recorder); match files made before have only your own
team: then an ace / objective still knows its team, a kill by someone else is "other".
"""

from __future__ import annotations

KINDS = ("kill", "death", "multikill", "ace", "baron", "dragon", "first_blood")
MULTI_KILLS_WINDOW = 30.0  # a multikill's first kill: the killer's kills this long before it


def _base(name) -> str:
    return str(name or "").split("#", 1)[0].strip()


def match_events(match: dict, video_start_wall: float, duration: float) -> list[dict]:
    """All events of one match file inside the video: [{t, kind, side, mine, who, champion, n?,
    start?, steal?}] sorted by t (video seconds)."""
    g0 = match.get("game_start_wall")
    if not g0:
        return []
    me = {str(x).casefold() for x in match.get("player_names") or [] if x}
    if match.get("player"):
        p = str(match["player"]).casefold()
        me |= {p, p.split("#", 1)[0]}
    my_team = str(match.get("team") or "").upper() or None
    my_champ = match.get("champion")
    roster = {str(k).casefold(): v for k, v in (match.get("roster") or {}).items() if isinstance(v, dict)}

    def is_me(name) -> bool:
        n = str(name or "").strip().casefold()
        return bool(n) and (n in me or n.split("#", 1)[0] in me)

    def team_of(name) -> str | None:
        if is_me(name):
            return my_team
        r = roster.get(_base(name).casefold())
        return (str(r.get("team") or "").upper() or None) if r else None

    def champ_of(name) -> str | None:
        if is_me(name):
            return my_champ
        r = roster.get(_base(name).casefold())
        return r.get("champion") if r else None

    def side_of(name) -> str:
        if is_me(name):
            return "me"
        tm = team_of(name)
        if tm and my_team:
            return "ally" if tm == my_team else "enemy"
        return "other"

    def vt(game_t: float) -> float:
        return float(g0) + game_t - float(video_start_wall)

    out: list[dict] = []
    kills_by: dict[str, list[float]] = {}
    raw = sorted((e for e in match.get("events") or [] if isinstance(e, dict)), key=lambda e: float(e.get("EventTime") or 0))

    def add(game_t: float, kind: str, side: str, who: str | None, champion: str | None, **extra) -> None:
        t = vt(game_t)
        if not (0 <= t <= duration):
            return
        e = {"t": round(t, 2), "kind": kind, "side": side, "mine": side == "me",
             "who": who or None, "champion": champion or None, "game_time": round(game_t, 2)}
        e.update({k: v for k, v in extra.items() if v is not None})
        out.append(e)

    for e in raw:
        name = e.get("EventName")
        gt = float(e.get("EventTime") or 0)
        assisters = e.get("Assisters") or []
        if name == "ChampionKill":
            killer, victim = e.get("KillerName"), e.get("VictimName")
            kills_by.setdefault(_base(killer).casefold(), []).append(gt)
            if is_me(victim):
                add(gt, "death", "me", _base(killer), champ_of(killer), victim=_base(victim))
            else:
                side = "me" if (is_me(killer) or any(is_me(a) for a in assisters)) else side_of(killer)
                add(gt, "kill", side, _base(killer), champ_of(killer), victim=_base(victim),
                    assist=True if (not is_me(killer) and side == "me") else None)
        elif name == "Multikill":
            killer = e.get("KillerName")
            n = max(2, min(5, int(e.get("KillStreak") or 2)))
            mine = [k for k in kills_by.get(_base(killer).casefold(), []) if gt - MULTI_KILLS_WINDOW <= k <= gt + 0.5]
            first = mine[-n] if len(mine) >= n else (mine[0] if mine else gt)
            add(gt, "multikill", side_of(killer), _base(killer), champ_of(killer), n=n, start=round(vt(first), 2))
        elif name == "FirstBlood":
            rec = e.get("Recipient")
            add(gt, "first_blood", side_of(rec), _base(rec), champ_of(rec))
        elif name == "Ace":
            team = str(e.get("AcingTeam") or "").upper()
            acer = e.get("Acer")
            if is_me(acer):
                side = "me"
            elif team and my_team:
                side = "ally" if team == my_team else "enemy"
            else:
                side = side_of(acer)
            add(gt, "ace", side, _base(acer), champ_of(acer))
        elif name in ("BaronKill", "DragonKill"):
            killer = e.get("KillerName")
            side = "me" if (is_me(killer) or any(is_me(a) for a in assisters)) else side_of(killer)
            add(gt, "baron" if name == "BaronKill" else "dragon", side, _base(killer), champ_of(killer),
                steal=True if str(e.get("Stolen") or "").lower() == "true" else None,
                dragon=e.get("DragonType") or None)
    # one event per moment for the killer: a multikill shows instead of its last single kill
    multis = [x for x in out if x["kind"] == "multikill"]
    if multis:
        out = [x for x in out if not (x["kind"] == "kill" and any(
            m["who"] == x["who"] and abs(m["t"] - x["t"]) <= 0.6 for m in multis))]
    return sorted(out, key=lambda x: (x["t"], KINDS.index(x["kind"])))
