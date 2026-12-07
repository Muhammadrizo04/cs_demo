"""Super montaj: template montages built from kills collected across all your matches.

A template (templates/templates.json) is a song plus a list of moments. Every moment has a rule
preset (RULES below) that rates a kill as best / good / ok. The kills are cut so that each kill
lands exactly on its moment in the song; the moments are found on the song's beats (find_beats),
and can be moved by hand on the page.
"""
import json
import re
import subprocess
import threading
import time
from pathlib import Path

import core

TEMPLATES_FILE = core.ROOT / "templates" / "templates.json"
TDIR = core.CACHE / "templates"          # per-template user choices (song, start, pace, beats)
TDIR.mkdir(parents=True, exist_ok=True)
TICK = core.TICK

# ----------------------------------------------------------------------------- kill rules
GROUPS = {
    "pistol": {"cz75a", "deagle", "elite", "fiveseven", "glock", "hkp2000", "p250", "revolver", "tec9", "usp_silencer"},
    "rifle": {"ak47", "aug", "famas", "galilar", "m4a1", "m4a1_silencer", "sg556"},
    "m4": {"m4a1", "m4a1_silencer"},
    "usp": {"usp_silencer", "hkp2000"},
}
NAMES = {"awp": "AWP", "ssg08": "SSG 08", "deagle": "Deagle", "revolver": "R8", "pistol": "Pistolet",
         "ak47": "AK-47", "m4": "M4A4 / M4A1-S", "rifle": "Avtomat", "usp": "USP-S / P2000", "glock": "Glock",
         "hkp2000": "P2000", "g3sg1": "G3SG1", "scar20": "SCAR-20"}


def C(w, hs=False, tap=False):
    return {"w": w, "hs": hs, "tap": tap}


# preset -> tier -> list of conditions (any one is enough)
RULES = {
    "sniper": {"best": [C("awp"), C("ssg08", hs=True)], "good": [C("ssg08", tap=True)], "ok": [C("ssg08")]},
    "scout": {"best": [C("ssg08"), C("awp", hs=True)], "good": [C("awp")], "ok": [C("g3sg1", hs=True), C("scar20", hs=True)]},
    "deagle": {"best": [C("deagle"), C("revolver", tap=True)], "good": [C("revolver")],
               "ok": [C("pistol", hs=True), C("pistol", tap=True)]},
    "deagle_hs": {"best": [C("deagle", hs=True), C("revolver", hs=True, tap=True)], "good": [C("revolver", hs=True)],
                  "ok": [C("pistol", hs=True, tap=True)]},
    "ak": {"best": [C("ak47")], "good": [C("m4")], "ok": [C("rifle")]},
    "m4": {"best": [C("m4")], "good": [C("ak47")], "ok": [C("rifle")]},
    "rifle_hs": {"best": [C("rifle", hs=True)], "good": [C("ak47"), C("m4")], "ok": [C("rifle")]},
    "pistol_tap": {"best": [C("pistol", hs=True, tap=True)], "good": [C("pistol", hs=True), C("pistol", tap=True)],
                   "ok": [C("pistol")]},
    "usp": {"best": [C("usp", hs=True)], "good": [C("hkp2000"), C("glock", hs=True)], "ok": [C("pistol")]},
}
# scoped sniper kills judged by the aim data (compute_aim): quick scope + flick + enemy in view
SPECIAL = {"awp_flick": {"best": "AWP/SSG: tez scope + flick, dushman scope'da ko'rinadi",
                         "good": "AWP/SSG: scope bilan, dushman scope'da ko'rinadi",
                         "ok": "AWP/SSG: scope bilan"}}
TIERS = ("best", "good", "ok")
TIER_N = {"best": 3, "good": 2, "ok": 1}


def cond_ok(k, c):
    w = k["weapon"]
    if c["w"] in GROUPS:
        if w not in GROUPS[c["w"]]:
            return False
    elif w != c["w"]:
        return False
    if c["hs"] and not k.get("headshot"):
        return False
    if c["tap"] and not k.get("one_tap"):
        return False
    return True


def tier(k, preset):
    if preset == "awp_flick":
        if k["weapon"] not in ("awp", "ssg08") or k.get("noscope"):
            return 0
        if k.get("aim_ok") and (k.get("qs") or 9) <= 0.9 and (k.get("flick") or 0) >= 2.0:
            return 3
        if k.get("aim_ok"):
            return 2
        return 1
    for t in TIERS:
        if any(cond_ok(k, c) for c in RULES[preset][t]):
            return TIER_N[t]
    return 0


def rule_text(preset):
    if preset in SPECIAL:
        return SPECIAL[preset]
    return _rule_text(preset)


def _rule_text(preset):
    def one(c):
        return NAMES.get(c["w"], c["w"]) + (" · HS" if c["hs"] else "") + (" · 1 o'q" if c["tap"] else "")
    return {t: " / ".join(one(c) for c in RULES[preset][t]) for t in TIERS}


# ----------------------------------------------------------------------------- templates
def templates():
    data = json.loads(TEMPLATES_FILE.read_text(encoding="utf-8"))["templates"]
    for t in data:
        t["moments"] = list(t["moment_list"]) if t.get("moment_list") else spread(t["slots"])
    return data


def spread(slots):
    """[[preset, n], ...] -> one preset per moment, each preset spread evenly over the whole song."""
    total = sum(n for _, n in slots)
    marks = []
    for p, n in slots:
        marks += [((i + 0.5) / n, p) for i in range(n)]
    marks.sort(key=lambda x: x[0])
    return [p for _, p in marks][:total]


def user_cfg(tid):
    f = TDIR / f"{tid}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save_user_cfg(tid, cfg):
    (TDIR / f"{tid}.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def song_for(t):
    if t.get("song_file") and (core.MUSIC_DIR / t["song_file"]).exists():  # the template's own music
        return core.MUSIC_DIR / t["song_file"]
    cfg = user_cfg(t["id"])
    if cfg.get("song") and (core.MUSIC_DIR / cfg["song"]).exists():
        return core.MUSIC_DIR / cfg["song"]
    want = norm(t["name"])
    if not want:
        return None
    files = [f for f in sorted(core.MUSIC_DIR.iterdir()) if f.suffix.lower() in (".mp3", ".wav", ".ogg", ".m4a", ".flac")]
    for f in files:  # exact name first ("STAY" must not take "Stay With Me")
        if norm(f.stem) == want:
            return f
    others = {norm(x["name"]) for x in templates()} - {want}
    for f in files:  # "Billie Jean (slowed).mp3" still fits, but not another template's own song
        if want in norm(f.stem) and norm(f.stem) not in others:
            return f
    return None


# ----------------------------------------------------------------------------- kill pool
EXTRA = {"busy": None, "done": 0, "total": 0}
EXTRA_LOCK = threading.Lock()


def _faceit_dates():
    f = core.CACHE / "faceit_matches.json"
    if not f.exists():
        return {}
    return {m["match_id"]: m.get("started_at") for m in json.loads(f.read_text(encoding="utf-8"))}


BAD_FILE = core.CACHE / "templates" / "bad_demos.json"


def bad_demos():
    """Matches CS2 could not play: the ones left out here, and the ones batch.py gave up on."""
    bad = set(json.loads(BAD_FILE.read_text(encoding="utf-8"))) if BAD_FILE.exists() else set()
    failed = core.ROOT / "videos" / "failed.json"
    if failed.exists():
        bad |= set(json.loads(failed.read_text(encoding="utf-8")))
    return bad


def mark_bad(demo):
    BAD_FILE.parent.mkdir(parents=True, exist_ok=True)
    BAD_FILE.write_text(json.dumps(sorted(bad_demos() | {Path(demo).name}), indent=1), encoding="utf-8")


def _analyses():
    out = []
    bad = bad_demos()
    for d in core.list_demos():
        if not d.get("analyzed") or d.get("error") or Path(d["path"]).name in bad:
            continue
        c = core.cache_file(d["path"])
        if c.exists():
            out.append((d, c))
    return out


def _extra_file(a, sid):
    return core.CACHE / f"{Path(core.demo_key(a['demo'])).stem}.shots_{sid}.json"


def compute_extra(a, sid):
    """One-tap flag and positions for every kill of this player (parsed once per demo, kept on disk)."""
    f = _extra_file(a, sid)
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    from demoparser2 import DemoParser
    p = DemoParser(str(a["demo"]))
    fires = p.parse_event("weapon_fire")
    fires = fires[fires["user_steamid"].astype(str) == sid]["tick"].astype(int).tolist()
    hurt = p.parse_event("player_hurt")
    hurt = hurt[hurt["attacker_steamid"].astype(str) == sid]
    hurt_rows = [(int(r["tick"]), str(r["user_steamid"])) for r in hurt[["tick", "user_steamid"]].to_dict("records")]
    try:
        pos = p.parse_event("player_death", player=["X", "Y"])
        pos = {int(r["tick"]): r for r in pos.to_dict("records")}
    except Exception:  # noqa: BLE001
        pos = {}
    rounds = sorted(a["rounds"], key=lambda r: r["freeze_end"])
    out = {}
    for k in a["kills"]:
        if k["attacker_steamid"] != sid:
            continue
        t = k["tick"]
        rstart = next((r["freeze_end"] - 20 * TICK for r in reversed(rounds) if r["freeze_end"] - 20 * TICK <= t), 0)
        hits = sum(1 for ht, v in hurt_rows if v == k["victim_steamid"] and rstart <= ht <= t)
        shots = sum(1 for ft in fires if t - TICK <= ft <= t)
        r = pos.get(t) or {}
        out[str(k["id"])] = {"one_tap": hits <= 1 and shots <= 1, "hits": hits, "shots": shots,
                             "ax": r.get("attacker_X"), "ay": r.get("attacker_Y"),
                             "vx": r.get("user_X"), "vy": r.get("user_Y")}
    f.write_text(json.dumps(out), encoding="utf-8")
    return out


def _aim_file(a, sid):
    return core.CACHE / f"{Path(core.demo_key(a['demo'])).stem}.aim_{sid}.json"


def _angle(r, v):
    """Degrees between where the attacker looks and the victim's upper body."""
    import math
    yaw, pitch = math.radians(r["yaw"]), math.radians(r["pitch"])
    d = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), -math.sin(pitch))
    t = (v["X"] - r["X"], v["Y"] - r["Y"], (v["Z"] + 52) - (r["Z"] + 62))
    n = math.sqrt(sum(x * x for x in t)) or 1.0
    c = sum(a * b / n for a, b in zip(d, t))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def compute_aim(a, sid):
    """For each of the player's kills: the shot tick, when the scope came up, and a 'freeze' tick where the
    enemy is already in view but the crosshair is not on him yet (used by teaser templates)."""
    f = _aim_file(a, sid)
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    from demoparser2 import DemoParser
    p = DemoParser(str(a["demo"]))
    fires = p.parse_event("weapon_fire")
    fires = sorted(int(t) for t in fires[fires["user_steamid"].astype(str) == sid]["tick"])
    mine = [k for k in a["kills"] if k["attacker_steamid"] == sid and not k.get("teamkill")]
    want = set()
    for k in mine:
        want.update(range(k["tick"] - int(2.5 * TICK), k["tick"] + 1, 2))
    rows = {}
    if want:
        df = p.parse_ticks(["X", "Y", "Z", "yaw", "pitch", "is_scoped"], ticks=sorted(want))
        for r in df.to_dict("records"):
            rows.setdefault(int(r["tick"]), {})[str(r["steamid"])] = r
    out = {}
    for k in mine:
        kt, vic = k["tick"], k["victim_steamid"]
        fire = max((t for t in fires if kt - TICK <= t <= kt), default=kt - 6)
        ticks = [t for t in range(kt - int(2.5 * TICK), kt + 1, 2) if t in rows and sid in rows[t] and vic in rows[t]]
        ang = {t: _angle(rows[t][sid], rows[t][vic]) for t in ticks if t <= fire}
        scoped = {t: bool(rows[t][sid].get("is_scoped")) for t in ticks}
        scope_in = None
        before = [t for t in ticks if t <= fire - 2]  # at the shot tick itself the AWP already unscopes
        if before and scoped.get(max(before)):
            scope_in = fire
            for t in sorted(before, reverse=True):
                if not scoped[t]:
                    break
                scope_in = t
        lo = (scope_in + int(0.12 * TICK)) if scope_in else fire - int(0.6 * TICK)
        cand = [t for t in ang if lo <= t <= fire - 5 and 1.2 <= ang[t] <= 9.0]
        freeze = max(cand) if cand else max(lo, fire - int(0.25 * TICK))
        a_f = ang.get(freeze, ang.get(min(ang, key=lambda t: abs(t - freeze))) if ang else 99.0)
        flick = max((ang[t] for t in ang if scope_in and t >= scope_in), default=0.0)
        out[str(k["id"])] = {"fire": fire, "scope_in": scope_in, "freeze": freeze,
                             "qs": round((fire - scope_in) / TICK, 2) if scope_in else None,
                             "flick": round(flick, 1), "freeze_angle": round(a_f, 1),
                             "aim_ok": bool(scope_in) and a_f <= 9.0}
    f.write_text(json.dumps(out), encoding="utf-8")
    return out


def ensure_extras_bg():
    """Parse the missing one-tap data in the background (a few seconds per demo)."""
    if EXTRA["busy"] is not None:
        return

    def work():
        sid = core.load_settings()["my_steamid"]
        todo = []
        for d, c in _analyses():
            a = json.loads(c.read_text(encoding="utf-8"))
            if Path(a["demo"]).exists() and not (_extra_file(a, sid).exists() and _aim_file(a, sid).exists()):
                todo.append(a)
        EXTRA.update(total=len(todo), done=0)
        for a in todo:
            EXTRA["busy"] = Path(a["demo"]).name
            try:
                compute_extra(a, sid)
            except Exception:  # noqa: BLE001 - a broken demo: no one-tap data for it
                _extra_file(a, sid).write_text("{}", encoding="utf-8")
            try:
                compute_aim(a, sid)
            except Exception:  # noqa: BLE001
                _aim_file(a, sid).write_text("{}", encoding="utf-8")
            EXTRA["done"] += 1
        EXTRA["busy"] = None

    with EXTRA_LOCK:
        if EXTRA["busy"] is None:
            EXTRA["busy"] = "..."
            threading.Thread(target=work, daemon=True).start()


def kill_pool():
    sid = core.load_settings()["my_steamid"]
    dates = _faceit_dates()
    pool = []
    for d, c in _analyses():
        a = json.loads(c.read_text(encoding="utf-8"))
        if not Path(a["demo"]).exists():
            continue
        ef = _extra_file(a, sid)
        extra = json.loads(ef.read_text(encoding="utf-8")) if ef.exists() else {}
        af = _aim_file(a, sid)
        aim = json.loads(af.read_text(encoding="utf-8")) if af.exists() else {}
        when = dates.get(d.get("faceit_id")) or a.get("date") or d["mtime"]
        mp = (a.get("map") or "").replace("de_", "").title()
        score = f"{a['summary'].get('score_me')}:{a['summary'].get('score_op')}"
        for k in a["kills"]:
            if k["attacker_steamid"] != sid or k.get("teamkill"):
                continue
            x = extra.get(str(k["id"]), {})
            am = aim.get(str(k["id"]), {})
            pool.append({"key": f"{Path(core.demo_key(a['demo'])).stem}:{k['id']}", "demo": a["demo"],
                         "map": mp, "score": score, "when": when, "round": k["round"], "tick": k["tick"],
                         "time": k.get("time"), "weapon": k["weapon"], "headshot": k["headshot"],
                         "wallbang": k.get("wallbang"), "noscope": k.get("noscope"), "smoke": k.get("smoke"),
                         "one_tap": x.get("one_tap"), "victim": k["victim"], "kill_id": k["id"],
                         "fire": am.get("fire"), "freeze": am.get("freeze"), "qs": am.get("qs"),
                         "flick": am.get("flick"), "aim_ok": am.get("aim_ok")})
    pool.sort(key=lambda k: -k["when"])
    return pool


def auto_pick(t, pool, keep=None):
    """Fill every moment with the best unused kill. Scarce moments are filled first.
    keep: {moment index: kill key} chosen by hand, kept as they are."""
    keep = {int(i): v for i, v in (keep or {}).items()}
    by_key = {k["key"]: k for k in pool}
    used = {v for v in keep.values() if v in by_key}
    picks = {i: v for i, v in keep.items() if v in by_key}
    cand = {i: sorted((k for k in pool if tier(k, p) > 0), key=lambda k: (-tier(k, p), -k["when"]))
            for i, p in enumerate(t["moments"])}
    order = sorted((i for i in range(len(t["moments"])) if i not in picks),
                   key=lambda i: (max([tier(k, t["moments"][i]) for k in cand[i]] or [0]), len(cand[i])))
    per_demo = {}
    for v in picks.values():
        per_demo[by_key[v]["demo"]] = per_demo.get(by_key[v]["demo"], 0) + 1
    p_of = t["moments"]
    for i in order:
        free = [k for k in cand[i] if k["key"] not in used]
        if not free:
            continue
        # best tier first; among equals, spread over many matches (like a real montage), newest first
        k = min(free, key=lambda k: (-tier(k, p_of[i]), per_demo.get(k["demo"], 0), -k["when"]))
        picks[i] = k["key"]
        used.add(k["key"])
        per_demo[k["demo"]] = per_demo.get(k["demo"], 0) + 1
    return picks


def summary(t, pool):
    picks = auto_pick(t, pool, user_cfg(t["id"]).get("picks"))
    by_key = {k["key"]: k for k in pool}
    tiers = [tier(by_key[picks[i]], p) if i in picks else 0 for i, p in enumerate(t["moments"])]
    song = song_for(t)
    return {"id": t["id"], "name": t["name"], "moments": len(t["moments"]), "missing": tiers.count(0),
            "best": tiers.count(3), "good": tiers.count(2), "ok": tiers.count(1),
            "song": song.name if song else None,
            "matches": len({by_key[v]["demo"] for v in picks.values()}),
            "presets": sorted({p for p in t["moments"]})}


def detail(tid):
    t = next(x for x in templates() if x["id"] == tid)
    pool = kill_pool()
    cfg = user_cfg(tid)
    picks = auto_pick(t, pool, cfg.get("picks"))
    by_key = {k["key"]: k for k in pool}
    moments = []
    for i, p in enumerate(t["moments"]):
        cands = sorted((dict(k, tier=tier(k, p)) for k in pool if tier(k, p) > 0),
                       key=lambda k: (-k["tier"], -k["when"]))
        cur = by_key.get(picks.get(i))
        moments.append({"preset": p, "rules": rule_text(p), "pick": dict(cur, tier=tier(cur, p)) if cur else None,
                        "manual": str(i) in (cfg.get("picks") or {}),
                        "candidates": cands[:400]})
    song = song_for(t)
    beats = get_beats(t) if song else None
    vid = core.ROOT / "templates" / "csdemo" / f"{tid}.mp4"
    tl = t.get("timeline") or {}
    return {"id": tid, "name": t["name"], "pace": cfg.get("pace", t["pace"]), "start": cfg.get("start", 0.0),
            "fixed": bool(t.get("song_file") and tl), "video": f"/media/tplvideo/{tid}.mp4" if vid.exists() else None,
            "shots": tl.get("shots"), "teasers": len(tl.get("teasers") or []),
            "song": song.name if song else None, "beats": beats, "moments": moments,
            "song_len": core.probe_duration(song) if song else 0}


# ----------------------------------------------------------------------------- beats
def _pcm(song, sr=22050):
    import numpy as np
    out = subprocess.run([core.ffmpeg_bin(), "-v", "error", "-i", str(song), "-ac", "1", "-ar", str(sr),
                          "-f", "f32le", "-"], capture_output=True, check=True, creationflags=0x08000000)
    return np.frombuffer(out.stdout, dtype=np.float32), sr


def onset_envelope(song):
    """Spectral flux, one value per 256 samples (~11.6 ms). Cached per song file."""
    import numpy as np
    f = TDIR / f"onset_{norm(song.stem)}_{int(song.stat().st_mtime)}.npy"
    if f.exists():
        return np.load(f), 22050 / 256
    x, sr = _pcm(song)
    n, hop = 1024, 256
    frames = 1 + (len(x) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    win = np.hanning(n).astype(np.float32)
    env = np.empty(frames, dtype=np.float32)
    prev = None
    for s in range(0, frames, 4096):  # in blocks, to keep memory small
        spec = np.log1p(10 * np.abs(np.fft.rfft(x[idx[s:s + 4096]] * win, axis=1)))
        d = np.diff(spec, axis=0, prepend=spec[:1] if prev is None else prev[None, :])
        env[s:s + len(spec)] = np.maximum(d, 0).sum(axis=1)
        prev = spec[-1]
    env = np.convolve(env, np.ones(3) / 3, mode="same")
    env = (env - env.mean()) / (env.std() + 1e-9)
    np.save(f, env)
    return env, sr / hop


def find_beats(song, n, start=0.0, pace=1.0):
    """n kill moments on the song's strongest hits, about `pace` seconds apart, from `start` on."""
    import numpy as np
    env, rate = onset_envelope(song)
    peaks = np.where((env[1:-1] > env[:-2]) & (env[1:-1] >= env[2:]) & (env[1:-1] > 0.5))[0] + 1
    times, strength = peaks / rate, env[peaks]
    out, prev = [], None
    for i in range(n):
        lo, hi = (start + 0.3, start + 0.3 + 1.6 * pace) if prev is None else (prev + 0.6 * pace, prev + 1.6 * pace)
        m = (times >= lo) & (times <= hi)
        if m.any():
            # strongest hit, slightly favouring the one nearest the expected spot
            want = start + 0.3 + pace * 0.5 if prev is None else prev + pace
            score = strength[m] - 0.6 * np.abs(times[m] - want) / pace
            t = float(times[m][int(np.argmax(score))])
        else:
            t = (prev if prev is not None else start) + pace
        out.append(round(t, 3))
        prev = t
    return out


def find_drop(song):
    """Where the song gets loud (the drop / chorus): the biggest jump of the 6 s average loudness."""
    import numpy as np
    f = TDIR / f"drop_{norm(song.stem)}_{int(song.stat().st_mtime)}.json"
    if f.exists():
        return json.loads(f.read_text())
    x, sr = _pcm(song)
    w = sr // 10
    n = len(x) // w
    db = 20 * np.log10(np.sqrt((x[:n * w].reshape(n, w) ** 2).mean(1)) + 1e-6)
    best, at = -1e9, 20.0
    for i in range(120, max(121, int(n * 0.6))):  # not in the first 12 s
        d = float(db[i:i + 60].mean() - db[i - 60:i].mean())
        if d > best:
            best, at = d, i / 10
    # snap to the strongest hit within 0.4 s
    env, rate = onset_envelope(song)
    a, b = int((at - 0.4) * rate), int((at + 0.4) * rate)
    at = round((a + int(np.argmax(env[a:b]))) / rate, 3) if b > a else at
    f.write_text(json.dumps(at))
    return at


def teaser_plan(t):
    """Teaser style: (music start, drop). Before the drop each kill is shown up to the moment the
    crosshair reaches the enemy and freezes there; from the drop the same kills play out on the beat."""
    cfg = user_cfg(t["id"])
    song = song_for(t)
    drop = float(cfg.get("drop") or t.get("drop") or find_drop(song))
    start = cfg.get("start")
    start = float(start) if start not in (None, 0, 0.0) else max(0.0, drop - float(t.get("intro", 16.0)))
    return start, drop


def get_beats(t):
    if t.get("timeline"):  # the template's own timing: kill i lands on shots[i]
        tl = t["timeline"]
        return [round(x + float(tl.get("song_start", 0)), 3) for x in tl["shots"]]
    cfg = user_cfg(t["id"])
    song = song_for(t)
    n = len(t["moments"])
    teaser = t.get("style") == "teaser"
    first = teaser_plan(t)[1] + 1.2 if teaser else float(cfg.get("start", 0.0))
    key = f"{song.name}|{int(song.stat().st_mtime)}|{first}|{cfg.get('pace', t['pace'])}|{n}|{teaser}"
    if cfg.get("beats") and len(cfg["beats"]) == n and (cfg.get("beats_key") == key or cfg.get("beats_manual")):
        return cfg["beats"]
    beats = find_beats(song, n, first, float(cfg.get("pace", t["pace"])))
    cfg.update(beats=beats, beats_key=key, beats_manual=False)
    save_user_cfg(t["id"], cfg)
    return beats


# ----------------------------------------------------------------------------- video
LEAD_MAX, LEAD_FIRST, TAIL_LAST = 1.6, 1.8, 2.4
SHOT_EARLY = 0.1  # the shot shows on screen ~0.1 s before the kill tick: put the shot on the beat


TEASE_GAP = 0.3    # a teaser stops this long before the shot: the crosshair is not on the enemy yet
TEASE_PLAY = 1.7   # at most this much of a teaser plays before it freezes
LEAD_PAYOFF = 2.6  # after the drop a teased kill may show this much before the shot


def layout(beats, fps, first_cut=None, lead_max=LEAD_MAX):
    """Cut points so that kill i lands on beats[i]. Returns music start and per clip (dur, kill offset) in frames."""
    cuts = [max(0.0, beats[0] - LEAD_FIRST) if first_cut is None else first_cut]
    for i in range(1, len(beats)):
        cuts.append(beats[i] - min(lead_max, 0.55 * (beats[i] - beats[i - 1])))
    cuts.append(beats[-1] + TAIL_LAST)
    fr = [round(c * fps) for c in cuts]
    clips = []
    for i in range(len(beats)):
        clips.append({"frames": fr[i + 1] - fr[i], "kill": round(beats[i] * fps) - fr[i]})
    return cuts[0], clips


def teaser_layout(song, start, drop, n, fps):
    """n teaser slots between the music start and the drop, cut on the song's hits."""
    import numpy as np
    env, rate = onset_envelope(song)
    peaks = np.where((env[1:-1] > env[:-2]) & (env[1:-1] >= env[2:]) & (env[1:-1] > 0.3))[0] + 1
    times = peaks / rate
    cuts = [start]
    for i in range(1, n):
        want = start + (drop - start) * i / n
        near = times[(times > cuts[-1] + 1.0) & (times < drop - 1.0 * (n - i)) & (np.abs(times - want) < 0.6)]
        cuts.append(float(near[np.argmin(np.abs(near - want))]) if len(near) else want)
    cuts.append(drop)
    fr = [round(c * fps) for c in cuts]
    return [fr[i + 1] - fr[i] for i in range(n)]


class DemoFailed(RuntimeError):
    def __init__(self, demo, err):
        super().__init__(str(err))
        self.demo = demo


def run(job, req, log, st):
    """A match CS2 cannot record (crash, demo will not load) is left out and its moments get other kills."""
    for attempt in range(4):
        try:
            return _run(job, req, log, st)
        except DemoFailed as e:
            mark_bad(e.demo)
            log(f"{Path(e.demo).name} yozilmadi ({e}). Bu match chiqarib tashlandi, o'rniga boshqa killar olinadi.")
    raise RuntimeError("Bir necha match yozilmadi, montaj to'xtatildi")


def shot_tick(k):
    return k.get("fire") or k["tick"] - int(SHOT_EARLY * TICK)


SLOW_PART = 0.9  # the last kill: this much right after the shot plays at half speed
VIS_LEAD = 0.1  # measured: the recording shows a tick ~0.1 s earlier than (tick - start) / TICK says


def freeze_tick(k):
    """Teaser stop: scoped in, enemy in the scope, crosshair not on him yet, 0.16-0.38 s before the shot
    (a freeze nearer to the shot catches the muzzle flash, a farther one is often before the scope-in)."""
    f = shot_tick(k)
    hi, lo = f - 10, f - 24
    if k.get("qs"):
        lo = max(lo, f - int(k["qs"] * TICK) + 8)  # the scope overlay is already up
    z = k.get("freeze") or hi
    return max(min(z, hi), min(lo, hi))


def timeline_plan(tl, fps):
    """From a sample's timing (seconds of the video): teaser slots and kill clips, all in frames."""
    fr = lambda x: round(x * fps)
    starts = [a for a, _ in tl["teasers"]] + [tl["drop"]]
    teases = [{"frames": fr(starts[i + 1]) - fr(a), "play": fz - a} for i, (a, fz) in enumerate(tl["teasers"])]
    shots = tl["shots"]
    cuts = [tl["drop"]]
    for j in range(1, len(shots)):
        cuts.append(shots[j] - min(float(tl.get("lead", 1.3)), 0.62 * (shots[j] - shots[j - 1])))
    cuts.append(tl["end"])
    clips = [{"frames": fr(cuts[j + 1]) - fr(cuts[j]), "kill": fr(shots[j]) - fr(cuts[j])} for j in range(len(shots))]
    return teases, clips


def _run(job, req, log, st):
    """req: {"template": id, "settings": {...}}; picks and beats come from the saved template choices."""
    t = next(x for x in templates() if x["id"] == req["template"])
    song = song_for(t)
    if not song:
        raise RuntimeError(f"Qo'shiq topilmadi: music\\ papkasiga \"{t['name']}\" nomli qo'shiq qo'ying")
    pool = kill_pool()
    by_key = {k["key"]: k for k in pool}
    picks = auto_pick(t, pool, user_cfg(t["id"]).get("picks"))
    missing = [i for i in range(len(t["moments"])) if i not in picks]
    if len(missing) > max(2, len(t["moments"]) // 10):
        raise RuntimeError(f"{len(missing)} ta momentga mos kill yo'q: {', '.join(str(i + 1) for i in missing)}")
    if missing:  # a few short: any unused headshot kill of yours fills the gap
        used = set(picks.values())
        spare = sorted((k for k in pool if k["key"] not in used), key=lambda k: (-k["headshot"], -k["when"]))
        for i, k in zip(missing, spare):
            picks[i] = k["key"]
        log(f"{len(missing)} ta momentga mos kill topilmadi, boshqa headshot killar qo'yildi.")
    fps = int(st["fps"])
    teaser = t.get("style") == "teaser"
    teases = []
    tl = t.get("timeline")
    if tl:
        m0 = float(tl["song_start"])
        teases, clips = timeline_plan(tl, fps)
        log(f"{t['name']}: {len(teases)} ta tizer, {len(clips)} ta kill namunadagi vaqtlar bo'yicha.")
    elif teaser:
        beats = get_beats(t)
        m0, drop = teaser_plan(t)
        nt = min(len(beats), max(3, round((drop - m0) / 2.1)))
        teases = teaser_layout(song, m0, drop, nt, fps)
        _, clips = layout(beats, fps, first_cut=drop, lead_max=LEAD_PAYOFF)
        log(f"Tizer: {nt} ta kill {m0:.1f}-{drop:.1f} s da to'xtab ko'rsatiladi, keyin hammasi ritmda.")
    else:
        beats = get_beats(t)
        m0, clips = layout(beats, fps)
    me = st["my_steamid"]
    log(f"{t['name']}: {len(clips)} ta moment, {len({by_key[picks[i]]['demo'] for i in picks})} ta matchdan.")

    # 1) record (or reuse cached recordings of) every kill, one CS2 run per match
    segs_by_demo = {}
    for i, c in enumerate(clips):
        k = by_key[picks[i]]
        pre, post = c["kill"] / fps, (c["frames"] - c["kill"]) / fps
        st0 = shot_tick(k) - int((pre + 0.4) * TICK)
        if i < len(teases):
            play = teases[i]["play"] if isinstance(teases[i], dict) else min(TEASE_PLAY, 0.6 * teases[i] / fps)
            st0 = min(st0, freeze_tick(k) - int((play + 0.4) * TICK))
        s = {"steamid": me, "start": st0, "end": max(shot_tick(k), k["tick"]) + int((post + 0.4) * TICK),
             "kills": [k["tick"]], "kill_ids": [k["kill_id"]], "card": None, "round": k["round"], "moment": i,
             "ktick": k["tick"], "pre": pre, "shot": shot_tick(k), "freeze": freeze_tick(k)}
        segs_by_demo.setdefault(k["demo"], []).append(s)
    job_dir = core.REC_DIR / job["id"]
    job_dir.mkdir(parents=True, exist_ok=True)
    done = 0
    for n, (demo, segs) in enumerate(segs_by_demo.items(), 1):
        segs.sort(key=lambda s: s["start"])
        for j, s in enumerate(segs):
            s["id"] = f"m{s['moment'] + 1:02d}"
            s["account_id"] = int(me) - core.STEAM64_BASE
        core.spec_slots(Path(demo), segs)
        log(f"Match {n}/{len(segs_by_demo)}: {Path(demo).name}, {len(segs)} ta kill.")
        (job_dir / f"d{n}").mkdir(exist_ok=True)
        try:
            core.record(Path(demo), segs, dict(st, reuse_any_look=True), job_dir / f"d{n}", log)
        except RuntimeError as e:
            raise DemoFailed(demo, e) from e
        done += len(segs)
        job["progress"] = 5 + int(60 * done / len(clips))
    segs = {s["moment"]: s for ss in segs_by_demo.values() for s in ss}

    # 2) cut every clip to its exact length, kill on the beat
    parts = []
    if tl and t.get("song_file") and st.get("template_duck_shots", True):
        # the template's own gunshots are turned down in its music, so our game sound carries the shots
        st = dict(st, template_game_volume=float(st.get("template_game_volume_own", 1.5)))
    for i, tz in enumerate(teases):  # teasers: play up to just before the shot, then hold that frame
        s = segs[i]
        base = s.get("offset") or 0.0
        frames = tz["frames"] if isinstance(tz, dict) else tz
        play = tz["play"] if isinstance(tz, dict) else min(TEASE_PLAY, 0.6 * frames / fps)
        ss = base + (s["freeze"] - s["start"]) / TICK - VIS_LEAD - play
        out = job_dir / f"tease_{i + 1:02d}.mp4"
        cut_clip(s, ss, frames, fps, st, out, hold_from=play)
        parts.append(out)
    for i, c in enumerate(clips):
        s = segs[i]
        base = s.get("offset") or 0.0
        ss = base + (s["shot"] - s["start"]) / TICK - VIS_LEAD - c["kill"] / fps
        out = job_dir / f"clip_{i + 1:02d}.mp4"
        last = i == len(clips) - 1
        slow = last and (tl.get("slow_last", False) if tl else True)
        frames = c["frames"]
        if slow and tl:  # the song is fixed: the slowed part replaces the clip's tail instead of adding to it
            frames -= round(min(SLOW_PART, (c["frames"] - c["kill"]) / fps / 2) * fps)
        cut_clip(s, ss, frames, fps, st, out, slow=slow, kill_at=c["kill"] / fps)
        parts.append(out)
        job["progress"] = 65 + int(30 * (i + 1) / len(clips))
    # 3) join and lay the song under it
    name = core.safe_name(req.get("title") or t["name"])
    final = core.OUT_DIR / f"{name}_{job['id']}.mp4"
    duck = None
    if tl and t.get("song_file") and st.get("template_duck_shots", True):
        duck = [float(x) for x in tl["shots"]]
    join_with_song(parts, song, m0, st, final, job_dir, duck=duck)
    meta = {"title": req.get("title") or t["name"], "mode": "template", "tags": ["Super montaj", t["name"]],
            "map": "", "score": "", "created": time.time(), "duration": round(core.probe_duration(final), 1),
            "template": t["id"], "kills": [picks[i] for i in sorted(picks)]}
    final.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    job.update(output=final.name, progress=100, state="done")
    log(f"Tayyor: output\\{final.name}")


def cut_clip(s, ss, frames, fps, st, out, slow=False, kill_at=0.0, hold_from=None):
    """One moment: `frames` frames from `ss` seconds into the recording, game sound quieter.
    The last moment plays its kill in slow motion (it has no next beat to wait for)."""
    ff = core.ffmpeg_bin()
    w, h = core.RESOLUTIONS[st["resolution"]]
    dur = frames / fps
    vertical = st["orientation"] == "vertical"
    scale = f"scale=-2:1920,crop=1080:1920" if vertical else f"scale={w}:{h}:flags=lanczos"
    gv = float(st.get("template_game_volume", 0.55))
    inputs = ["-ss", f"{max(0.0, ss):.3f}", "-i", s["video"]]
    inputs += ["-ss", f"{max(0.0, ss):.3f}", "-i", s["audio"]] if s.get("audio") else \
        ["-f", "lavfi", "-t", f"{dur + 2:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    if hold_from is not None:  # freeze on the last played frame, game sound stops with it
        v = (f"[0:v]trim=0:{hold_from:.3f},setpts=PTS-STARTPTS,"
             f"tpad=stop_mode=clone:stop_duration={dur - hold_from + 0.2:.3f},{scale},fps={fps},setsar=1")
        au = f"[1:a]aresample=48000,atrim=0:{hold_from:.3f},afade=t=out:st={max(0.0, hold_from - 0.08):.3f}:d=0.08,volume={gv:.2f}"
    elif slow:
        a, b = kill_at, min(dur, kill_at + SLOW_PART)  # the shot stays on its beat, then slows down
        v = (f"[0:v]split=3[x0][x1][x2];[x0]trim=0:{a:.3f},setpts=PTS-STARTPTS[v0];"
             f"[x1]trim={a:.3f}:{b:.3f},setpts=2*(PTS-STARTPTS)[v1];[x2]trim={b:.3f}:{dur:.3f},setpts=PTS-STARTPTS[v2];"
             f"[v0][v1][v2]concat=n=3:v=1:a=0,{scale},fps={fps},setsar=1")
        au = (f"[1:a]aresample=48000,asplit=3[y0][y1][y2];[y0]atrim=0:{a:.3f},asetpts=PTS-STARTPTS[a0];"
              f"[y1]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,atempo=0.5[a1];[y2]atrim={b:.3f}:{dur:.3f},asetpts=PTS-STARTPTS[a2];"
              f"[a0][a1][a2]concat=n=3:v=0:a=1,volume={gv:.2f}")
        frames += round((b - a) * fps)
        dur = frames / fps
    else:
        v = f"[0:v]{scale},fps={fps},setsar=1"
        au = f"[1:a]aresample=48000,volume={gv:.2f}"
    fc = [v + "[vb]", au + f",apad,atrim=0:{dur:.4f}[aout]"]
    last = "vb"
    if st.get("watermark"):
        wm = core.make_watermark(st, out.parent / "watermark.png", scale=(1.0 if vertical else h / 1080))
        if wm:
            inputs += ["-i", str(wm)]
            fc.append(f"[2:v]format=rgba,colorchannelmixer=aa=0.85[wm];[vb][wm]overlay=x=W-w-{int(30 * h / 1080)}:y={int(30 * h / 1080)}[vw]")
            last = "vw"
    fc.append(f"[{last}]format=yuv420p[vout]")
    bitrate = {"720p": 10, "1080p": 20, "1440p": 34}[st["resolution"]]
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(fc),
                    "-map", "[vout]", "-map", "[aout]", "-frames:v", str(frames),
                    "-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-b:v", f"{bitrate}M",
                    "-maxrate", f"{bitrate * 3 // 2}M", "-bufsize", f"{bitrate * 2}M", "-r", str(fps),
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(out)],
                   check=True, creationflags=0x08000000)


def join_with_song(parts, song, m0, st, final, job_dir, duck=None):
    ff = core.ffmpeg_bin()
    lst = job_dir / "parts.txt"
    lst.write_text("".join(f"file '{Path(p).as_posix()}'\n" for p in parts), encoding="utf-8")
    joined = job_dir / "joined.mp4"
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", str(joined)], check=True, creationflags=0x08000000)
    dur = core.probe_duration(joined)
    mv = float(st.get("template_music_volume", 1.0))
    dk = ""
    if duck:  # music cut from a template video has that video's own gunshots: turn them down, ours play instead
        cond = "+".join(f"between(t,{x - 0.02:.3f},{x + 0.26:.3f})" for x in duck)
        dk = f"volume='if({cond},{float(st.get('template_duck_gain', 0.4)):.2f},1)':eval=frame,"
    fc = (f"[1:a]atrim=start={m0:.3f},asetpts=PTS-STARTPTS,aresample=48000,{dk}volume={mv:.2f},"
          f"afade=t=out:st={max(0.0, dur - 1.5):.2f}:d=1.5[m];[0:a][m]amix=inputs=2:duration=first:normalize=0,"
          f"alimiter=limit=0.95:attack=2:release=60[a]")
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(joined), "-i", str(song),
                    "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", str(final)], check=True, creationflags=0x08000000)
    joined.unlink(missing_ok=True)


def update(tid, body):
    """Changes from the page: song, start, pace, beats (by hand), picks (moment -> kill key)."""
    t = next(x for x in templates() if x["id"] == tid)
    cfg = user_cfg(tid)
    if "song" in body:
        cfg["song"] = body["song"] or None
        cfg.pop("beats", None)
    for k in ("start", "pace", "drop"):
        if k in body:
            cfg[k] = float(body[k])
            cfg["beats_manual"] = False
    if body.get("beats"):
        b = sorted(float(x) for x in body["beats"])
        if len(b) != len(t["moments"]):
            raise RuntimeError(f"{len(t['moments'])} ta vaqt kerak, {len(b)} ta berildi")
        cfg.update(beats=b, beats_manual=True)
    if body.get("auto_beats"):
        cfg["beats_manual"] = False
        cfg.pop("beats", None)
    if "pick" in body:  # {"moment": i, "key": kill key or null}
        picks = cfg.get("picks") or {}
        i = str(int(body["pick"]["moment"]))
        key = body["pick"].get("key")
        for m, v in list(picks.items()):  # one kill is used once
            if v == key:
                picks.pop(m)
        if key:
            picks[i] = key
        else:
            picks.pop(i, None)
        cfg["picks"] = picks
    if body.get("reset_picks"):
        cfg["picks"] = {}
    save_user_cfg(tid, cfg)
    return detail(tid)


def overview():
    ensure_extras_bg()
    pool = kill_pool()
    return {"templates": [summary(t, pool) for t in templates()], "extra": dict(EXTRA), "kills": len(pool)}
