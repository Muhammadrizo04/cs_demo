"""Match statistics, 2D replay and radar images for the match page (all from the demo itself).

stats(path)        -> per-player table (K/D/A, ADR, HS%, KAST, rating), rounds, kills with positions,
                      clutches, duels, opening kills. Cached as cache/<demo>.stats.json.
replay(path, n)    -> positions of every player 8 times a second for round n, plus kills, grenades, bomb.
radar(map)         -> the map's radar picture + overview numbers, taken from CS2's own pak01_dir.vpk.
"""
import json
import re
import struct
import threading
from collections import defaultdict
from pathlib import Path

import core

TICK = core.TICK
VERSION = 2
RADAR_DIR = core.CACHE / "radar"
GRENADE_HURT = ("hegrenade", "inferno", "molotov", "incgrenade")
NOT_GUNS = ("hegrenade", "flashbang", "smokegrenade", "molotov", "incgrenade", "decoy", "c4", "knife", "taser")


def _num(x, default=0.0):
    try:
        x = float(x)
        return default if x != x else x
    except (TypeError, ValueError):
        return default


def _sid(x):
    s = str(x or "")
    return "" if s in ("0", "None", "nan") else s.split(".")[0]


def round_finder(rounds):
    starts = [rd["freeze_end"] - 21 * TICK for rd in rounds]

    def find(tick):
        n = None
        for i, s in enumerate(starts):
            if tick >= s:
                n = i
        return n
    return find


# ----------------------------------------------------------------------------- stats
_STATS_LOCK = threading.Lock()


def stats(path, force=False):
    with _STATS_LOCK:
        return _stats_cached(path, force)


def _stats_cached(path, force):
    a = core.analyze(path)
    cache = core.CACHE / (Path(a["demo"]).stem + ".stats.json")
    if cache.exists() and not force:
        d = json.loads(cache.read_text(encoding="utf-8"))
        if d.get("v") == VERSION:
            return d
    d = _stats(a)
    cache.write_text(json.dumps(core.clean_nan(d), ensure_ascii=False), encoding="utf-8")
    return d


def _stats(a):
    from demoparser2 import DemoParser
    p = DemoParser(a["demo"])
    rounds = a["rounds"]
    find = round_finder(rounds)
    side_of = []  # per round: steamid -> "CT"/"T"
    for rd in rounds:
        m = {s: "CT" for s in rd["ct"]}
        m.update({s: "T" for s in rd["t"]})
        side_of.append(m)
    team = {pl["steamid"]: pl["team"] for pl in a["players"]}
    name = {pl["steamid"]: pl["name"] for pl in a["players"]}
    nr = len(rounds)

    def ev(n, **kw):
        try:
            return p.parse_event(n, **kw).sort_values("tick").to_dict("records")
        except Exception:  # noqa: BLE001  (event missing from this demo)
            return []

    deaths = [r for r in ev("player_death", player=["X", "Y", "team_num"], other=["is_warmup_period"])
              if not r.get("is_warmup_period") and find(int(r["tick"])) is not None]
    hurts = ev("player_hurt", player=["team_num"])
    fires = ev("weapon_fire")
    blinds = ev("player_blind")
    planted = ev("bomb_planted", player=["X", "Y"])
    defused = ev("bomb_defused")
    exploded = ev("bomb_exploded")
    rend = [r for r in ev("round_end") if r.get("winner") == r.get("winner") and r.get("winner") is not None]

    P = {sid: {"steamid": sid, "name": name[sid], "team": team[sid], "k": 0, "d": 0, "a": 0, "hs": 0, "dmg": 0,
               "util_dmg": 0, "fk": 0, "fd": 0, "fk_t": 0, "fk_ct": 0, "fd_t": 0, "fd_ct": 0, "trade_k": 0,
               "traded_d": 0, "flash_a": 0, "flashed": 0, "shots": 0, "hits": 0, "kast_r": 0, "multi": [0, 0, 0, 0, 0, 0],
               "clutch_w": 0, "clutch_p": 0, "wallbang": 0, "noscope": 0, "smoke": 0, "awp_k": 0, "survived": 0,
               "rounds": 0, "plants": 0, "defuses": 0, "weapons": defaultdict(int)}
         for sid in team}
    for rd in rounds:
        for s in rd["ct"] + rd["t"]:
            if s in P:
                P[s]["rounds"] += 1

    # round results
    R = []
    for i, rd in enumerate(rounds):
        end = next((e for e in rend if rd["freeze_end"] < int(e["tick"]) and (i + 1 >= nr or int(e["tick"]) <= rounds[i + 1]["freeze_end"])), None)
        win = str((end or {}).get("winner") or rd.get("winner") or "").upper()
        win = "CT" if win in ("CT", "3") else ("T" if win in ("T", "2") else "")
        a_side = "CT" if set(rd["ct"]) & {s for s, t in team.items() if t == "a"} else "T"
        R.append({"n": rd["number"], "winner": win, "win_team": ("a" if win == a_side else "b") if win else "",
                  "a_side": a_side, "reason": (end or {}).get("reason") or "", "start": rd["freeze_end"],
                  "end": rd.get("end_tick"), "kills": [], "plant": None, "defuse": False, "explode": False})
    sa = sb = 0
    for r in R:
        sa += r["win_team"] == "a"
        sb += r["win_team"] == "b"
        r["score"] = [sa, sb]

    # kills
    K = []
    per_round = defaultdict(list)
    for r in deaths:
        tick = int(r["tick"])
        ri = find(tick)
        att, vic, ast = _sid(r.get("attacker_steamid")), _sid(r.get("user_steamid")), _sid(r.get("assister_steamid"))
        sides = side_of[ri]
        tk = bool(att) and att != vic and sides.get(att) == sides.get(vic)
        k = {"i": len(K), "tick": tick, "round": ri + 1, "t": round((tick - rounds[ri]["freeze_end"]) / TICK, 1),
             "att": att if att != vic else "", "vic": vic, "ast": ast, "flash_ast": bool(r.get("assistedflash")),
             "weapon": (r.get("weapon") or "").replace("weapon_", ""), "hs": bool(r.get("headshot")),
             "wall": bool(r.get("penetrated")), "noscope": bool(r.get("noscope")), "smoke": bool(r.get("thrusmoke")),
             "blind": bool(r.get("attackerblind")), "tk": tk, "att_side": sides.get(att, ""), "vic_side": sides.get(vic, ""),
             "ax": round(_num(r.get("attacker_X")), 1), "ay": round(_num(r.get("attacker_Y")), 1),
             "vx": round(_num(r.get("user_X")), 1), "vy": round(_num(r.get("user_Y")), 1)}
        K.append(k)
        per_round[ri].append(k)
        R[ri]["kills"].append(k["i"])

    duels = defaultdict(lambda: defaultdict(int))
    clutches, openings = [], []
    for ri, ks in per_round.items():
        rd, sides, res = rounds[ri], side_of[ri], R[ri]
        alive = {"CT": set(rd["ct"]), "T": set(rd["t"])}
        did = defaultdict(set)  # steamid -> {"k","a","s","t"}
        count = defaultdict(int)
        clutch = {}
        first = True
        for j, k in enumerate(ks):
            att, vic = k["att"], k["vic"]
            if vic in P:
                P[vic]["d"] += 1
            alive.get(sides.get(vic), set()).discard(vic)
            if att and not k["tk"] and att in P:
                pl = P[att]
                pl["k"] += 1
                pl["hs"] += k["hs"]
                pl["wallbang"] += k["wall"]
                pl["noscope"] += k["noscope"]
                pl["smoke"] += k["smoke"]
                pl["awp_k"] += k["weapon"] in ("awp", "ssg08")
                pl["weapons"][k["weapon"]] += 1
                count[att] += 1
                did[att].add("k")
                duels[att][vic] += 1
                if first:
                    first = False
                    side = k["att_side"].lower()
                    pl["fk"] += 1
                    pl[f"fk_{side}"] += 1
                    if vic in P:
                        P[vic]["fd"] += 1
                        P[vic][f"fd_{k['vic_side'].lower()}"] += 1
                    openings.append({"round": ri + 1, "kill": k["i"], "won": res["winner"] == k["att_side"]})
                # trade: the victim had killed one of att's teammates within the last 5 s
                for prev in reversed(ks[:j]):
                    if k["tick"] - prev["tick"] > 5 * TICK:
                        break
                    if prev["att"] == vic and not prev["tk"] and sides.get(prev["vic"]) == sides.get(att):
                        pl["trade_k"] += 1
                        if prev["vic"] in P:
                            P[prev["vic"]]["traded_d"] += 1
                        did[prev["vic"]].add("t")
                        k["trade"] = True
                        break
            if k["ast"] and k["ast"] in P and sides.get(k["ast"]) != sides.get(vic):
                P[k["ast"]]["a"] += 1
                P[k["ast"]]["flash_a"] += k["flash_ast"]
                did[k["ast"]].add("a")
            for side, other in (("CT", "T"), ("T", "CT")):
                if side not in clutch and len(alive[side]) == 1 and alive[other]:
                    sid = next(iter(alive[side]))
                    clutch[side] = {"round": ri + 1, "steamid": sid, "vs": len(alive[other]), "side": side,
                                    "tick": k["tick"], "kills": 0}
            for c in clutch.values():
                if att == c["steamid"] and k["tick"] > c["tick"] and not k["tk"]:
                    c["kills"] += 1
        for side, c in clutch.items():
            c["won"] = res["winner"] == side
            clutches.append(c)
            if c["steamid"] in P:
                P[c["steamid"]]["clutch_p"] += 1
                P[c["steamid"]]["clutch_w"] += c["won"]
        for s in alive["CT"] | alive["T"]:
            did[s].add("s")
        for s in rd["ct"] + rd["t"]:
            if s in P:
                if did[s]:
                    P[s]["kast_r"] += 1
                if "s" in did[s]:
                    P[s]["survived"] += 1
        for s, n in count.items():
            P[s]["multi"][min(n, 5)] += 1
    # rounds with no deaths at all still count for survival / KAST
    for ri, rd in enumerate(rounds):
        if ri not in per_round:
            for s in rd["ct"] + rd["t"]:
                if s in P:
                    P[s]["kast_r"] += 1
                    P[s]["survived"] += 1

    # damage (capped by the hp the victim still had), utility damage
    hp = {}
    for r in hurts:
        tick = int(r["tick"])
        ri = find(tick)
        if ri is None:
            continue
        att, vic = _sid(r.get("attacker_steamid")), _sid(r.get("user_steamid"))
        key = (ri, vic)
        before = hp.get(key, 100)
        real = min(int(_num(r.get("dmg_health"))), before)
        hp[key] = int(_num(r.get("health")))
        sides = side_of[ri]
        if not att or att == vic or att not in P or sides.get(att) == sides.get(vic):
            continue
        P[att]["dmg"] += real
        w = (r.get("weapon") or "").replace("weapon_", "")
        if w in GRENADE_HURT:
            P[att]["util_dmg"] += real
        elif w not in NOT_GUNS:
            P[att]["hits"] += 1
    for r in fires:
        s = _sid(r.get("user_steamid"))
        w = (r.get("weapon") or "").replace("weapon_", "")
        if s in P and w not in NOT_GUNS and find(int(r["tick"])) is not None:
            P[s]["shots"] += 1
    for r in blinds:
        ri = find(int(r["tick"]))
        att, vic = _sid(r.get("attacker_steamid")), _sid(r.get("user_steamid"))
        if ri is not None and att in P and side_of[ri].get(att) != side_of[ri].get(vic) and _num(r.get("blind_duration")) >= 1.0:
            P[att]["flashed"] += 1
    for r in planted:
        ri = find(int(r["tick"]))
        if ri is not None:
            s = _sid(r.get("user_steamid"))
            R[ri]["plant"] = {"tick": int(r["tick"]), "by": s, "site": "A" if _site_a(r, a["map"]) else "B",
                              "x": round(_num(r.get("user_X")), 1), "y": round(_num(r.get("user_Y")), 1)}
            if s in P:
                P[s]["plants"] += 1
    for r in defused:
        ri = find(int(r["tick"]))
        if ri is not None:
            R[ri]["defuse"] = True
            s = _sid(r.get("user_steamid"))
            if s in P:
                P[s]["defuses"] += 1
    for r in exploded:
        ri = find(int(r["tick"]))
        if ri is not None:
            R[ri]["explode"] = True

    # money / equipment a few seconds after the freeze time (buy type per team)
    try:
        ticks = [rd["freeze_end"] + 3 * TICK for rd in rounds]
        eq = p.parse_ticks(["current_equip_value", "balance"], ticks=ticks).to_dict("records")
        by = defaultdict(list)
        for e in eq:
            by[int(e["tick"])].append(e)
        for i, rd in enumerate(rounds):
            rows = by.get(ticks[i], [])
            for tm in ("a", "b"):
                ids = {s for s, t in team.items() if t == tm}
                mine = [r for r in rows if _sid(r.get("steamid")) in ids]
                val = sum(int(_num(r.get("current_equip_value"))) for r in mine)
                cash = sum(int(_num(r.get("balance"))) for r in mine)
                R[i][f"equip_{tm}"] = val
                R[i][f"cash_{tm}"] = cash
                R[i][f"buy_{tm}"] = buy_type(i, nr, val / max(1, len(mine)))
    except Exception:  # noqa: BLE001
        pass

    players = []
    for s, pl in P.items():
        n = max(1, pl["rounds"])
        pl["weapons"] = dict(sorted(pl["weapons"].items(), key=lambda x: -x[1]))
        kpr, dpr, apr = pl["k"] / n, pl["d"] / n, pl["a"] / n
        kast = 100 * pl["kast_r"] / n
        adr = pl["dmg"] / n
        impact = 2.13 * kpr + 0.42 * apr - 0.41
        pl.update({
            "kd": round(pl["k"] / max(1, pl["d"]), 2), "diff": pl["k"] - pl["d"], "kpr": round(kpr, 2),
            "dpr": round(dpr, 2), "adr": round(adr, 1), "hsp": round(100 * pl["hs"] / max(1, pl["k"])),
            "kast": round(kast), "impact": round(impact, 2),
            # community approximation of HLTV Rating 2.0 (the real formula is not public)
            "rating": round(0.0073 * kast + 0.3591 * kpr - 0.5329 * dpr + 0.2372 * impact + 0.0032 * adr + 0.1587, 2),
            "acc": round(100 * pl["hits"] / max(1, pl["shots"])),
        })
        players.append(pl)
    players.sort(key=lambda x: -x["rating"])
    return {"v": VERSION, "map": a["map"], "teams": a["teams"], "players": players, "rounds": R, "kills": K,
            "clutches": clutches, "openings": openings,
            "duels": {k: dict(v) for k, v in duels.items()}, "radar": radar_meta(a["map"])}


def buy_type(i, nr, avg):
    if i == 0 or (nr > 12 and i == 12):
        return "pistol"
    if avg < 1500:
        return "eco"
    if avg < 3500:
        return "force"
    return "full"


def _site_a(r, mp):
    """bomb_planted only gives a site entity id; pick the closer of the overview's two bomb icons."""
    m = radar_meta(mp)
    if not m or "bombA_x" not in m:
        return int(_num(r.get("site"))) % 2 == 0
    x, y = to_radar(m, _num(r.get("user_X")), _num(r.get("user_Y")))
    da = (x / 1024 - m["bombA_x"]) ** 2 + (y / 1024 - m["bombA_y"]) ** 2
    db = (x / 1024 - m["bombB_x"]) ** 2 + (y / 1024 - m["bombB_y"]) ** 2
    return da <= db


def to_radar(m, x, y):
    return (x - m["pos_x"]) / m["scale"], (m["pos_y"] - y) / m["scale"]


# ----------------------------------------------------------------------------- 2D replay
_REPLAY = {}
_REPLAY_LOCK = threading.Lock()
STEP = 8  # ticks between frames = 8 frames a second


def replay(path, n):
    a = core.analyze(path)
    key = (a["demo"], int(n))
    with _REPLAY_LOCK:
        if key in _REPLAY:
            return _REPLAY[key]
    d = _replay(a, int(n))
    with _REPLAY_LOCK:
        if len(_REPLAY) > 40:
            _REPLAY.clear()
        _REPLAY[key] = d
    return d


def _replay(a, n):
    from demoparser2 import DemoParser
    rounds = a["rounds"]
    rd = rounds[n - 1]
    st = stats(a["demo"])
    t0 = rd["freeze_end"] - 2 * TICK
    nxt = rounds[n]["freeze_end"] - 15 * TICK if n < len(rounds) else None
    t1 = (rd.get("end_tick") or (t0 + 115 * TICK)) + 4 * TICK
    if nxt:
        t1 = min(t1, nxt)
    ticks = list(range(t0, t1 + 1, STEP))
    p = DemoParser(a["demo"])
    df = p.parse_ticks(["X", "Y", "Z", "yaw", "health", "is_alive", "active_weapon_name", "has_defuser",
                        "armor_value"], ticks=ticks)
    side = {s: "CT" for s in rd["ct"]}
    side.update({s: "T" for s in rd["t"]})
    names = {pl["steamid"]: pl["name"] for pl in a["players"]}
    idx = {t: i for i, t in enumerate(ticks)}
    frames = {s: [None] * len(ticks) for s in side}
    weapons = []
    widx = {}
    for r in df.to_dict("records"):
        s = _sid(r.get("steamid"))
        i = idx.get(int(r["tick"]))
        if s not in frames or i is None or not r.get("is_alive"):
            continue
        w = r.get("active_weapon_name") or ""
        if w not in widx:
            widx[w] = len(weapons)
            weapons.append(w)
        frames[s][i] = [round(_num(r["X"])), round(_num(r["Y"])), round(_num(r.get("Z"))), round(_num(r.get("yaw"))),
                        int(_num(r.get("health"))), widx[w]]
    # grenades in flight (position every frame) and where they went off
    gren = []
    try:
        g = p.parse_grenades()
        g = g[(g["tick"] >= t0) & (g["tick"] <= t1) & (g["tick"] % STEP == t0 % STEP)].dropna(subset=["x"])
        for eid, grp in g.groupby("grenade_entity_id"):
            grp = grp.sort_values("tick")
            gren.append({"type": str(grp["grenade_type"].iloc[0]).replace("C", "", 1).replace("Projectile", "").replace("Grenade", "").lower(),
                         "by": _sid(grp["steamid"].iloc[0]),
                         "path": [[idx[int(t)], round(x), round(y)] for t, x, y in zip(grp["tick"], grp["x"], grp["y"]) if int(t) in idx]})
    except Exception:  # noqa: BLE001
        pass
    effects = []
    for evn, kind, life in (("smokegrenade_detonate", "smoke", 18), ("inferno_startburn", "fire", 7),
                            ("flashbang_detonate", "flash", 0.4), ("hegrenade_detonate", "he", 0.6)):
        try:
            for r in p.parse_event(evn).to_dict("records"):
                t = int(r["tick"])
                if t0 <= t <= t1:
                    effects.append({"kind": kind, "f": (t - t0) / STEP, "len": life * TICK / STEP,
                                    "x": round(_num(r.get("x"))), "y": round(_num(r.get("y"))), "by": _sid(r.get("user_steamid"))})
        except Exception:  # noqa: BLE001
            pass
    kills = [dict(k, f=(k["tick"] - t0) / STEP) for k in st["kills"] if k["round"] == n]
    r = st["rounds"][n - 1]
    bomb = dict(r["plant"], f=(r["plant"]["tick"] - t0) / STEP) if r.get("plant") else None
    return {"round": n, "map": a["map"], "t0": t0, "step": STEP, "rate": TICK / STEP, "frames": frames,
            "freeze_f": (rd["freeze_end"] - t0) / STEP,
            "players": [{"steamid": s, "name": names.get(s, s), "side": sd} for s, sd in side.items()],
            "weapons": weapons, "kills": kills, "grenades": gren, "effects": effects, "bomb": bomb,
            "winner": r["winner"], "reason": r["reason"], "radar": radar_meta(a["map"])}


# ----------------------------------------------------------------------------- radar from the game files
_VPK = None


def _pak():
    global _VPK
    if _VPK is None:
        import vpk
        _VPK = vpk.open(str(core.CS2_DIR / "game" / "csgo" / "pak01_dir.vpk"))
    return _VPK


def radar_meta(mp):
    if not mp:
        return None
    RADAR_DIR.mkdir(parents=True, exist_ok=True)
    f = RADAR_DIR / f"{mp}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8")) or None
    m = None
    try:
        txt = _pak()[f"resource/overviews/{mp}.txt"].read().decode("utf-8", "ignore")
        vals = dict(re.findall(r'"(\w+)"\s+"(-?[\d.]+)"', txt))
        m = {k: float(v) for k, v in vals.items()}
        m["map"] = mp
        m["lower"] = f"panorama/images/overheadmaps/{mp}_lower_radar_psd.vtex_c" in _pak()
        sec = re.search(r'"lower"\s*\{[^}]*"AltitudeMax"\s+"(-?[\d.]+)"', txt)
        if sec:
            m["lower_below"] = float(sec.group(1))
    except Exception:  # noqa: BLE001  (workshop map or no CS2 files)
        m = None
    f.write_text(json.dumps(m), encoding="utf-8")
    return m


def radar_png(name):
    """name like de_mirage or de_nuke_lower -> path to a PNG decoded from the game's .vtex_c."""
    if not re.fullmatch(r"[a-z0-9_]+", name):
        return None
    RADAR_DIR.mkdir(parents=True, exist_ok=True)
    out = RADAR_DIR / f"{name}.png"
    if out.exists():
        return out
    try:
        data = _pak()[f"panorama/images/overheadmaps/{name}_radar_psd.vtex_c"].read()
    except Exception:  # noqa: BLE001
        return None
    img = decode_vtex(data)
    if img is None:
        return None
    img.save(out)
    return out


def decode_vtex(b):
    """Source 2 texture -> PIL image. Handles the formats CS2 uses for radar pictures."""
    from PIL import Image
    boff, bcnt = struct.unpack_from("<II", b, 8)
    pos = 8 + boff
    d = None
    data_end = 0
    for i in range(bcnt):
        t, off, size = struct.unpack_from("<4sII", b, pos + i * 12)
        start = pos + i * 12 + 4 + off
        data_end = max(data_end, start + size)
        if t == b"DATA":
            d = start
    if d is None:
        return None
    w, h = struct.unpack_from("<HH", b, d + 20)
    fmt, mips = struct.unpack_from("<BB", b, d + 26)
    eo, ec = struct.unpack_from("<II", b, d + 32)
    sizes = None
    for j in range(ec):
        e = d + 32 + eo + j * 12
        typ, off2, sz = struct.unpack_from("<III", b, e)
        if typ == 4:  # compressed mips (LZ4)
            q = e + 4 + off2
            _, mo, mc = struct.unpack_from("<III", b, q)
            sizes = struct.unpack_from(f"<{mc}I", b, q + 4 + mo)
    body = b[data_end:]
    bpp = {4: 4, 28: 4}.get(fmt)
    if bpp is None:
        return None
    if sizes:  # mips are stored smallest first; the full-size one is last
        raw = _lz4(body[sum(sizes[:-1]):sum(sizes)], w * h * bpp)
    else:
        raw = body[len(body) - w * h * bpp:]
    return Image.frombytes("RGBA", (w, h), raw, "raw", "BGRA" if fmt == 28 else "RGBA")


def _lz4(src, out_size):
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        tok = src[i]
        i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                x = src[i]
                i += 1
                lit += x
                if x != 255:
                    break
        dst += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                x = src[i]
                i += 1
                ml += x
                if x != 255:
                    break
        ml += 4
        s = len(dst) - off
        if off >= ml:
            dst += dst[s:s + ml]
        else:
            for k in range(ml):
                dst.append(dst[s + k])
    return bytes(dst[:out_size])
