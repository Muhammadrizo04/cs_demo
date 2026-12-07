"""csdemo studio core: demo analysis, HLAE recording and ffmpeg rendering.

Used by server.py (the local settings page). Everything runs on this PC:
CS2 + HLAE record the clips, ffmpeg (RTX NVENC) builds the final video.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import re
from pathlib import Path

if os.name == "nt":
    # The server runs under pythonw (no console), so every ffmpeg/ffprobe call would pop up its own
    # black console window. Start child console programs hidden by default. GUI programs
    # (HLAE, CS2) are not affected by CREATE_NO_WINDOW.
    _Popen = subprocess.Popen

    class _HiddenPopen(_Popen):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
            super().__init__(*args, **kwargs)

    subprocess.Popen = _HiddenPopen

ROOT = Path(__file__).resolve().parent.parent          # the csdemo folder
sys.path.insert(0, str(ROOT))
import local_config  # noqa: E402  (config.json: Steam ID, nick, CS2 folder)

CFG = local_config.CONFIG
STUDIO = Path(__file__).resolve().parent
CACHE = ROOT / "cache"
REC_DIR = ROOT / "recordings"
OUT_DIR = ROOT / "output"
MUSIC_DIR = ROOT / "music"
BRAND_DIR = ROOT / "branding"
HLAE_DIR = ROOT / "tools" / "hlae"
CS2_DIR = local_config.CS2_DIR
SETTINGS_FILE = ROOT / "studio_settings.json"
TICK = 64
STEAM64_BASE = 76561197960265728
FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

for d in (CACHE, REC_DIR, OUT_DIR, MUSIC_DIR, BRAND_DIR):
    d.mkdir(exist_ok=True)

# ----------------------------------------------------------------------------- presets
SMOKE_PRESETS = {
    "default": None,
    "red": (255, 40, 40), "green": (40, 220, 70), "blue": (50, 70, 255),
    "teal": (20, 210, 200), "pink": (255, 60, 200), "purple": (150, 60, 255),
    "gold": (255, 190, 40), "white": (255, 255, 255),
}
SKY_PRESETS = {
    "default": None,
    "sunset": (255, 120, 60, 255), "night": (40, 50, 110, 255), "pink": (255, 110, 200, 255),
    "purple": (140, 70, 255, 255), "aqua": (60, 220, 255, 255), "gold": (255, 200, 90, 255),
    "blood": (200, 20, 30, 255),
}
DEFAULT_SETTINGS = {
    "my_steamid": CFG["steamid64"],      # from config.json
    "brand_name": CFG["brand_name"] or CFG["player_name"].upper(),
    "brand_logo": "",                    # file name in branding/
    "resolution": "1080p", "fps": 60, "orientation": "horizontal",
    "hud": "full", "xray": False, "voice": False,
    "smoke": "default", "smoke_custom": "#ff3cc8",
    "sky": "default", "sky_custom": "#ff7a3c",
    "music": "", "music_start": 0.0, "game_volume": 0.9, "music_volume": 0.38,
    "player_card": True, "watermark": True, "slowmo": False,
    "voice_mode": "pov", "rec_version": 2,
    "enemy_pov": "off", "intro": False, "lang": "uz", "skins": False, "cut_gaps": True, "faceit_nick": CFG["faceit_nick"] or CFG["player_name"],
}
RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080), "1440p": (2560, 1440)}


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            s.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return s


def save_settings(new):
    s = load_settings()
    s.update({k: v for k, v in new.items() if k in DEFAULT_SETTINGS})
    SETTINGS_FILE.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")
    return s


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ----------------------------------------------------------------------------- tools
def ffmpeg_bin(name="ffmpeg"):
    exe = shutil.which(name)
    if exe:
        return exe
    found = sorted(Path(os.environ.get("LOCALAPPDATA", "")).glob(
        f"Microsoft/WinGet/Packages/Gyan.FFmpeg*/**/bin/{name}.exe"))
    if found:
        return str(found[-1])
    local = HLAE_DIR / "ffmpeg" / "bin" / f"{name}.exe"
    if local.exists():
        return str(local)
    raise RuntimeError(f"{name} topilmadi")


def ensure_ffmpeg_for_hlae():
    target = HLAE_DIR / "ffmpeg" / "bin" / "ffmpeg.exe"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ffmpeg_bin(), target)


def probe_duration(path):
    out = subprocess.run([ffmpeg_bin("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


# ----------------------------------------------------------------------------- demos
DEMO_DIR = ROOT / "demos"
DEMO_DIR.mkdir(exist_ok=True)
PACKED = (".dem.zst", ".dem.gz", ".dem.bz2")


def demo_folders():
    """Where demos are looked for: our folders, CS2's own replays folder, and Downloads."""
    dl = [Path(os.environ.get("USERPROFILE", "")) / "Downloads", *(Path(d) for d in CFG.get("extra_demo_dirs", []))]
    return [ROOT, DEMO_DIR, CS2_DIR / "game" / "csgo" / "replays", *dl]


def is_demo(p):
    return p.is_file() and (p.suffix == ".dem" or any(p.name.endswith(x) for x in PACKED))


def demo_key(p):
    name = Path(p).name
    for x in PACKED:
        if name.endswith(x):
            return name[: -len(x) + 4]
    return name


def cache_file(p):
    return CACHE / (Path(demo_key(p)).stem + ".analysis.json")


def list_demos():
    seen, out = {}, []
    for folder in demo_folders():
        if not folder.exists():
            continue
        for p in folder.iterdir():
            if not is_demo(p):
                continue
            key = demo_key(p)
            # prefer the unpacked .dem when both exist
            if key in seen and seen[key].suffix == ".dem":
                continue
            seen[key] = p
    for key, p in seen.items():
        fid = re.match(r"(1-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", key)
        item = {"path": str(p), "name": key, "size_mb": round(p.stat().st_size / 1e6),
                "faceit_id": fid.group(1) if fid else None,
                "mtime": p.stat().st_mtime, "folder": str(p.parent), "analyzed": False}
        c = cache_file(p)
        if c.exists():
            try:
                full = json.loads(c.read_text(encoding="utf-8"))
                summ = full.get("summary", {})
                me = load_settings()["my_steamid"]
                if "kills" in full and summ.get("me") != me:  # SteamID changed in settings: recount
                    summ = make_summary(full, me)
                item.update(summ)
                item["analyzed"] = "map" in summ or "error" in summ
            except Exception:
                pass
        out.append(item)
    out.sort(key=lambda d: d.get("date") or d["mtime"], reverse=True)
    return out


def ensure_dem(path):
    p = Path(path)
    for x in PACKED:
        if p.name.endswith(x):
            out = DEMO_DIR / demo_key(p) if p.parent != DEMO_DIR and p.parent != ROOT else p.with_name(demo_key(p))
            if not out.exists():
                tmp = out.with_suffix(".part")
                with open(p, "rb") as f, open(tmp, "wb") as o:
                    if x == ".dem.zst":
                        import zstandard
                        zstandard.ZstdDecompressor().copy_stream(f, o)
                    elif x == ".dem.gz":
                        import gzip
                        shutil.copyfileobj(gzip.open(f), o)
                    else:
                        import bz2
                        shutil.copyfileobj(bz2.open(f), o)
                tmp.replace(out)
            drop_packed(p, out)
            return out
    return p


def drop_packed(packed, dem):
    """The packed download (.dem.zst/.gz/.bz2) in the demos folder is not needed once the .dem is unpacked."""
    try:
        if packed.parent.resolve() == DEMO_DIR.resolve() and dem.exists() and dem.stat().st_size > 0:
            with open(dem, "rb") as f:
                if f.read(8).startswith(b"PBDEMS2"):  # a complete CS2 demo header
                    packed.unlink(missing_ok=True)
    except OSError:
        pass


def cleanup_packed():
    """Delete packed demos in the demos folder that already have their unpacked .dem next to them."""
    for p in DEMO_DIR.iterdir():
        for x in PACKED:
            if p.name.endswith(x):
                drop_packed(p, p.with_name(demo_key(p)))


def match_source(server_name, header):
    s = (server_name or "").lower()
    if "faceit" in s:
        return "faceit"
    if "valve" in s:
        return "premier" if "premier" in s else "valve"
    return "other"


def make_summary(a, me):
    """Short info for the matches list, seen from the user's side."""
    pl = next((p for p in a["players"] if p["steamid"] == me), None)
    mine = pl["team"] if pl else "a"
    other = "b" if mine == "a" else "a"
    my, op = a["teams"][mine]["score"], a["teams"][other]["score"]
    hl = [h for h in a["highlights"] if h["steamid"] == me]
    return {
        "me": me, "map": a["map"], "source": a.get("source", "other"), "date": a.get("date"),
        "score_me": my, "score_op": op, "result": "win" if my > op else "loss" if my < op else "draw",
        "my_team": a["teams"][mine]["name"], "op_team": a["teams"][other]["name"],
        "me_in": bool(pl), "kills": pl["kills"] if pl else None, "deaths": pl["deaths"] if pl else None,
        "highlights": len(hl), "tags": sorted({t for h in hl for t in h["tags"]})[:4],
    }


_ANALYZER = {"busy": None, "queue": []}


def background_analyze():
    """Analyze every demo that has no cache yet, one at a time, so the list fills in by itself."""
    def run():
        while True:
            todo = [d for d in list_demos() if not d["analyzed"]]
            if not todo:
                _ANALYZER["busy"] = None
                time.sleep(20)
                continue
            d = todo[0]
            _ANALYZER["busy"] = d["name"]
            try:
                analyze(d["path"])
            except Exception as e:  # noqa: BLE001
                bad = cache_file(d["path"])
                bad.write_text(json.dumps({"summary": {"error": str(e)[:200]}}), encoding="utf-8")
    threading.Thread(target=run, daemon=True).start()


def hl_title(h, lang=None):
    """Highlight name shown in the page and burned into the video intro, in the Studio language.
    An ace is just "ACE" in every language."""
    lang = lang or load_settings().get("lang", "uz")
    n, tags = h.get("kills", 0), h.get("tags", [])
    clutch = next((t for t in tags if "clutch" in t), None)
    if n >= 5:
        return "ACE"
    if clutch:
        return "Clutch " + clutch.split()[0]
    if any(t.startswith("Pistol") for t in tags):
        return "Пистолетный раунд" if lang == "ru" else "Pistol raund"
    return f"{n} убийства за раунд" if lang == "ru" else f"{n} ta kill bir raundda"


TEXTS = {  # words that end up inside videos (titles, intros)
    "all_kills": {"uz": "barcha killar", "ru": "все убийства"},
}


def tr(key, lang=None):
    lang = lang or load_settings().get("lang", "uz")
    return TEXTS[key].get(lang) or TEXTS[key]["uz"]


def analyze(path, force=False):
    a = _analyze(path, force)
    lang = load_settings().get("lang", "uz")
    for h in a.get("highlights", []):
        h["title"] = hl_title(h, lang)
    return a


def _analyze(path, force=False):
    from demoparser2 import DemoParser

    src_mtime = Path(path).stat().st_mtime
    cache = cache_file(path)
    if cache.exists() and not force:
        cached = json.loads(cache.read_text(encoding="utf-8"))
        if "kills" in cached and "summary" in cached and Path(cached["demo"]).exists() \
                and cached.get("rounds") and "uids" in cached["rounds"][0]:
            return cached
    demo = ensure_dem(path)

    p = DemoParser(str(demo))
    header = p.parse_header()
    deaths = p.parse_event("player_death", player=["team_num"],
                           other=["total_rounds_played", "is_warmup_period"])
    freeze = sorted(int(t) for t in p.parse_event("round_freeze_end")["tick"])
    try:
        starts = sorted(int(t) for t in p.parse_event("round_announce_match_start")["tick"])
    except Exception:
        starts = []
    match_start = starts[-1] if starts else 0
    freeze = [t for t in freeze if t >= match_start] or freeze
    round_end = p.parse_event("round_end").to_dict("records")

    # who is on which side at each round start (teams swap at half time)
    roster = p.parse_ticks(["team_num", "team_clan_name", "user_id"], ticks=freeze)
    by_tick = {}
    for r in roster.to_dict("records"):
        by_tick.setdefault(int(r["tick"]), []).append(r)

    rounds = []
    for i, ft in enumerate(freeze):
        players = [r for r in by_tick.get(ft, []) if r["team_num"] in (2, 3, 2.0, 3.0)]
        rounds.append({
            "number": i + 1, "freeze_end": ft,
            "ct": [str(r["steamid"]) for r in players if r["team_num"] == 3],
            "t": [str(r["steamid"]) for r in players if r["team_num"] == 2],
            "clan": {int(r["team_num"]): r.get("team_clan_name") or "" for r in players},
            # player slots, so recording does not have to parse the whole demo again
            "uids": {str(r["steamid"]): int(r["user_id"]) for r in players if r.get("user_id") == r.get("user_id")},
        })
    for i, rd in enumerate(rounds):
        nxt = rounds[i + 1]["freeze_end"] if i + 1 < len(rounds) else 10 ** 9
        ends = [e for e in round_end if rd["freeze_end"] < int(e["tick"]) <= nxt]
        rd["end_tick"] = int(ends[0]["tick"]) if ends else None
        rd["winner"] = (ends[0].get("winner") if ends else None)

    def round_of(tick):
        n = None
        for rd in rounds:
            if tick >= rd["freeze_end"] - 20 * TICK:
                n = rd
        return n

    # players
    players = {}
    for rd in rounds:
        for side in ("ct", "t"):
            for sid in rd[side]:
                players.setdefault(sid, {"steamid": sid, "kills": 0, "deaths": 0, "hs": 0})
    names = {}
    kills = []
    for r in deaths.sort_values("tick").to_dict("records"):
        if r.get("is_warmup_period"):
            continue
        tick = int(r["tick"])
        if tick < match_start:
            continue
        att, vic = str(r.get("attacker_steamid") or ""), str(r.get("user_steamid") or "")
        if r.get("user_name"):
            names[vic] = r["user_name"]
        if vic in players:
            players[vic]["deaths"] += 1
        if not att or att in ("0", "None") or att == vic:
            continue
        names[att] = r.get("attacker_name")
        team_kill = r.get("attacker_team_num") == r.get("user_team_num")
        rd = round_of(tick)
        if not rd:
            continue
        k = {
            "id": len(kills), "tick": tick, "round": rd["number"],
            "time": round((tick - rd["freeze_end"]) / TICK, 1),
            "attacker": r.get("attacker_name"), "attacker_steamid": att,
            "victim": r.get("user_name"), "victim_steamid": vic,
            "weapon": (r.get("weapon") or "").replace("weapon_", ""),
            "headshot": bool(r.get("headshot")), "teamkill": bool(team_kill),
            "wallbang": bool(r.get("penetrated")), "noscope": bool(r.get("noscope")),
            "smoke": bool(r.get("thrusmoke")), "blind": bool(r.get("attackerblind")),
        }
        kills.append(k)
        if not team_kill and att in players:
            players[att]["kills"] += 1
            players[att]["hs"] += int(k["headshot"])

    # team names + final score from the first round's sides
    first = rounds[0] if rounds else {"ct": [], "t": [], "clan": {}}
    team_a, team_b = set(first["ct"]), set(first["t"])
    clan_a = first["clan"].get(3) or "Team A"
    clan_b = first["clan"].get(2) or "Team B"
    score = {"a": 0, "b": 0}
    for rd in rounds:
        if not rd["winner"]:
            continue
        a_side = "CT" if team_a & set(rd["ct"]) else "T"
        win = str(rd["winner"]).upper()
        win = "CT" if win in ("CT", "3") else "T"
        score["a" if win == a_side else "b"] += 1
    for sid, pl in players.items():
        pl["name"] = names.get(sid, sid)
        pl["team"] = "a" if sid in team_a else "b"
        pl["account_id"] = int(sid) - STEAM64_BASE if sid.isdigit() else None

    result = {
        "demo": str(demo), "map": header.get("map_name"),
        "server": header.get("server_name"),
        "teams": {"a": {"name": clan_a.replace("team_", ""), "score": score["a"]},
                  "b": {"name": clan_b.replace("team_", ""), "score": score["b"]}},
        "rounds": [{k: v for k, v in rd.items() if k != "clan"} for rd in rounds],
        "players": sorted(players.values(), key=lambda x: (-x["kills"], x["name"] or "")),
        "kills": kills,
    }
    result["highlights"] = find_highlights(result)
    result["source"] = match_source(header.get("server_name"), header)
    result["date"] = src_mtime
    result["summary"] = make_summary(result, load_settings()["my_steamid"])
    result = clean_nan(result)
    cache.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def clean_nan(o):
    """pandas gives NaN for missing names; NaN is not valid JSON for the browser."""
    if isinstance(o, float) and o != o:
        return None
    if isinstance(o, dict):
        return {k: clean_nan(v) for k, v in o.items()}
    if isinstance(o, list):
        return [clean_nan(v) for v in o]
    return o


def kill_chunks(ticks, pre=3.5, post=2.5, max_gap=8.0):
    """Windows around kills; long quiet stretches between kills are cut out."""
    chunks = []
    for t in sorted(ticks):
        a, b = t - int(pre * TICK), t + int(post * TICK)
        if chunks and t - (chunks[-1][1] - int(post * TICK)) <= max_gap * TICK:
            chunks[-1][1] = b
        else:
            chunks.append([max(a, 0), b])
    return chunks


def find_highlights(a):
    """Suggested moments for every player: 3K/4K/Ace, clutches, pistol-round multikills."""
    rounds = {rd["number"]: rd for rd in a["rounds"]}
    out = []
    by = {}
    for k in a["kills"]:
        if not k["teamkill"]:
            by.setdefault((k["round"], k["attacker_steamid"]), []).append(k)

    clutches = {}
    for rd in a["rounds"]:
        alive = {"ct": set(rd["ct"]), "t": set(rd["t"])}
        side_of = {s: "ct" for s in rd["ct"]} | {s: "t" for s in rd["t"]}
        rk = [k for k in a["kills"] if k["round"] == rd["number"]]
        for k in rk:
            vs = side_of.get(k["victim_steamid"])
            if vs:
                alive[vs].discard(k["victim_steamid"])
            for side, other in (("ct", "t"), ("t", "ct")):
                if len(alive[side]) == 1 and len(alive[other]) >= 2 and rd["number"] not in clutches:
                    (sid,) = tuple(alive[side])
                    clutches[rd["number"]] = {"steamid": sid, "vs": len(alive[other]),
                                              "side": side, "tick": k["tick"]}
        c = clutches.get(rd["number"])
        if c:
            win = str(rd.get("winner") or "").upper()
            won = (win in ("CT", "3") and c["side"] == "ct") or (win in ("T", "TERRORIST", "2") and c["side"] == "t")
            if not won:
                clutches.pop(rd["number"])

    half = max(1, (len(a["rounds"]) + 1) // 2)
    pistol = {1, 13 if len(a["rounds"]) > 13 else half + 1}
    names = {p["steamid"]: p["name"] for p in a["players"]}

    for (rnd, sid), ks in by.items():
        n = len(ks)
        tags = []
        if n >= 5:
            tags.append("Ace")
        elif n >= 3:
            tags.append(f"{n}K")
        c = clutches.get(rnd)
        is_clutch = c and c["steamid"] == sid and sum(1 for k in ks if k["tick"] >= c["tick"]) >= 1
        if is_clutch:
            tags.append(f"1v{c['vs']} clutch")
        if rnd in pistol and n >= 3:
            tags.append("Pistol" + ("-ace" if n >= 5 else f" {n}K"))
        if not tags:
            continue
        hs = sum(k["headshot"] for k in ks)
        chunks = kill_chunks([k["tick"] for k in ks])
        start, end = chunks[0][0], chunks[-1][1]
        play = sum(b - a for a, b in chunks)
        title = ""  # set per language by hl_title() when the analysis is handed out
        out.append({
            "id": f"r{rnd:02d}_{sid[-5:]}", "round": rnd, "steamid": sid, "player": names.get(sid, sid),
            "tags": tags, "title": title, "kills": n, "headshots": hs,
            "kill_ids": [k["id"] for k in ks], "start_tick": max(start, 0), "end_tick": end,
            "chunks": chunks, "duration": round(play / TICK, 1),
            "weapons": sorted({k["weapon"] for k in ks}),
            "score": n * 10 + (15 if is_clutch else 0) + hs,
        })
    out.sort(key=lambda h: (h["round"], -h["score"]))
    return out


# ----------------------------------------------------------------------------- segments
def build_segments(a, mode, items, steamid, keep_gaps=False):
    """Turn a user selection into recording segments.

    mode 'highlights': items = highlight ids, one segment (and one card) each.
    mode 'kills': items = kill ids, merged into segments around each kill.
    """
    kills = {k["id"]: k for k in a["kills"]}
    players = {p["steamid"]: p for p in a["players"]}
    segs = []
    if mode == "highlights":
        hl = {h["id"]: h for h in a["highlights"]}
        for hid in items:
            h = hl[hid]
            kt = [kills[i]["tick"] for i in h["kill_ids"]]
            chunks = [[h["chunks"][0][0], h["chunks"][-1][1]]] if keep_gaps else h["chunks"]
            for j, (a0, b0) in enumerate(chunks):
                segs.append({"steamid": h["steamid"], "start": a0, "end": b0,
                             "kills": [t for t in kt if a0 <= t <= b0],
                             "card": {"name": h["player"], "tags": h["tags"]} if j == 0 else None,
                             "round": h["round"]})
    elif mode == "kills":
        sel = sorted((kills[i] for i in items), key=lambda k: k["tick"])
        for k in sel:
            s, e = k["tick"] - int(2.5 * TICK), k["tick"] + int(1.2 * TICK)
            last = segs[-1] if segs else None
            if last and last["steamid"] == k["attacker_steamid"] and last["round"] == k["round"] \
                    and s - last["end"] < 2 * TICK:
                last["end"] = e
                last["kills"].append(k["tick"])
            else:
                segs.append({"steamid": k["attacker_steamid"], "start": s, "end": e, "kills": [k["tick"]],
                             "card": None, "round": k["round"]})
        if segs:
            pl = players.get(segs[0]["steamid"], {})
            n = len(sel)
            segs[0]["card"] = {"name": pl.get("name", ""), "tags": [f"{n} kill", a["map"].replace("de_", "").title()]}
    elif mode in ("round", "game"):
        # the player's POV from round start until their death (+2 s), or the round end if they survived
        rounds = {rd["number"]: rd for rd in a["rounds"]}
        wanted = [rd["number"] for rd in a["rounds"]] if mode == "game" else [int(r) for r in items]
        for rn in wanted:
            rd = rounds.get(rn)
            if not rd or steamid not in rd["ct"] + rd["t"]:
                continue
            death = next((k["tick"] for k in a["kills"] if k["round"] == rn and k["victim_steamid"] == steamid), None)
            end = death + 2 * TICK if death else (rd["end_tick"] or rd["freeze_end"] + 115 * TICK) + TICK
            rk = [k for k in a["kills"] if k["round"] == rn and k["attacker_steamid"] == steamid and not k["teamkill"]]
            segs.append({"steamid": steamid, "start": rd["freeze_end"] - 2 * TICK, "end": end,
                         "kills": [k["tick"] for k in rk], "kill_ids": [k["id"] for k in rk],
                         "card": None, "round": rn})
        if segs:
            pl = players.get(steamid, {})
            tags = [f"Raund {segs[0]['round']}"] if mode == "round" and len(segs) == 1 else [f"{len(segs)} raund"]
            segs[0]["card"] = {"name": pl.get("name", ""), "tags": tags}

    for s in segs:
        if "kill_ids" not in s:
            s["kill_ids"] = [k["id"] for k in a["kills"] if k["tick"] in s["kills"]
                             and k["attacker_steamid"] == s["steamid"]]
    for i, s in enumerate(segs):
        s["id"] = f"s{i + 1:02d}"
        s["account_id"] = int(s["steamid"]) - STEAM64_BASE
    if mode in ("kills", "highlights"):
        extend_tails(a, segs)
        # a longer tail may now run into the next clip of the same player: merge them
        merged = []
        for s in segs:
            p = merged[-1] if merged else None
            if p and p["steamid"] == s["steamid"] and s["start"] <= p["end"] + TICK // 2:
                p["end"] = max(p["end"], s["end"])
                p["kills"] += s["kills"]
                p["kill_ids"] += s.get("kill_ids", [])
            else:
                merged.append(s)
        segs = merged
        for i, s in enumerate(segs):
            s["id"] = f"s{i + 1:02d}"
    return segs


def extend_tails(a, segs, base_post=2.0, knife_hold=3.0, look=5.0):
    """Let each clip breathe after its last kill: at least `base_post` s, and if the player pulls
    out the knife within `look` s (to inspect/spin it with F), keep `knife_hold` s of that."""
    from demoparser2 import DemoParser
    todo = [s for s in segs if s.get("kills") and not s.get("pov")]
    if not todo:
        return
    # weapons after every kill of these players, parsed once per demo and kept on disk
    by = {}
    for sid in {s["steamid"] for s in todo}:
        f = CACHE / f"{Path(demo_key(a['demo'])).stem}.weapons_{sid}.json"
        if f.exists():
            data = json.loads(f.read_text(encoding="utf-8"))
        else:
            kt = [k["tick"] for k in a["kills"] if k["attacker_steamid"] == sid]
            ticks = sorted({t for k in kt for t in range(k, k + int(look * TICK), 8)})
            data = {}
            if ticks:
                df = DemoParser(str(a["demo"])).parse_ticks(["active_weapon_name"], ticks=ticks)
                data = {str(int(r["tick"])): str(r.get("active_weapon_name") or "")
                        for r in df.to_dict("records") if str(r["steamid"]) == sid}
            f.write_text(json.dumps(data), encoding="utf-8")
        for t, w in data.items():
            by[(sid, int(t))] = w
    deaths = {(k["victim_steamid"], k["round"]): k["tick"] for k in a["kills"]}
    for s in todo:
        last = max(s["kills"])
        end = max(s["end"], last + int(base_post * TICK))
        for t in range(last, last + int(look * TICK), 8):
            w = by.get((s["steamid"], t), "")
            if "knife" in w or "bayonet" in w or "karambit" in w or "dagger" in w:
                end = max(end, t + int(knife_hold * TICK))
                break
        died = deaths.get((s["steamid"], s["round"]))
        if died and died > last:
            end = min(end, died + TICK)  # do not run on after the player himself dies
        s["end"] = end


def add_effects(a, segs, effects, global_slowmo):
    """effects: {kill_id: {"slowmo": bool, "shake": bool}} chosen per kill on the page."""
    kills = {k["id"]: k for k in a["kills"]}
    for s in segs:
        s["fx"] = []
        for kid in s.get("kill_ids", []):
            e = effects.get(str(kid)) or effects.get(kid) or {}
            slow = global_slowmo or e.get("slowmo")
            if slow or e.get("shake"):
                s["fx"].append({"t": (kills[kid]["tick"] - s["start"]) / TICK,
                                "slowmo": bool(slow), "shake": bool(e.get("shake"))})


def add_enemy_pov(a, segs, mode, before=2.0, after=0.5):
    """Victim's view of each kill. mode 'each' = right after the clip with the kill, 'end' = all at the end."""
    if mode not in ("each", "end"):
        return segs
    kills = {k["id"]: k for k in a["kills"]}
    out, tail = [], []
    for s in segs:
        out.append(s)
        povs = []
        for kid in s.get("kill_ids", []):
            k = kills[kid]
            if not str(k.get("victim_steamid") or "").isdigit():
                continue  # bot or disconnected player: no view to show
            povs.append({"steamid": k["victim_steamid"], "start": k["tick"] - int(before * TICK),
                         "end": k["tick"] + int(after * TICK), "kills": [], "kill_ids": [], "card": None,
                         "round": k["round"], "pov": True, "label": f"{k['victim']} nigohi"})
        (out if mode == "each" else tail).extend(povs)
    out += tail
    for i, s in enumerate(out):
        s["id"] = f"s{i + 1:02d}"
        s["account_id"] = int(s["steamid"]) - STEAM64_BASE
    return out


def spec_slots(demo, segs):
    # fast path: slots and teams per round are stored in the analysis (no full demo parse)
    c = cache_file(demo)
    a = json.loads(c.read_text(encoding="utf-8")) if c.exists() else {}
    rounds = a.get("rounds") or []
    if rounds and "uids" in rounds[0]:
        for s in segs:
            rd = None
            for r in rounds:
                if s["start"] >= r["freeze_end"] - 25 * TICK:
                    rd = r
            rd = rd or rounds[0]
            uids = rd["uids"]
            uid = uids.get(s["steamid"])
            s["slot"] = uid + 1 if uid is not None else None
            mine = rd["ct"] if s["steamid"] in rd["ct"] else rd["t"]
            other = rd["t"] if mine is rd["ct"] else rd["ct"]
            s["voice_team"] = sum(1 << uids[x] for x in mine if x in uids and uids[x] < 32)
            s["voice_enemy"] = sum(1 << uids[x] for x in other if x in uids and uids[x] < 32)
        if all(s["slot"] is not None for s in segs):
            return
    from demoparser2 import DemoParser
    df = DemoParser(str(demo)).parse_ticks(["user_id", "team_num"], ticks=sorted({s["start"] for s in segs}))
    rows = df.to_dict("records")
    look = {(int(r["tick"]), str(r["steamid"])): int(r["user_id"]) for r in rows}
    for s in segs:
        uid = look.get((s["start"], s["steamid"]))
        s["slot"] = uid + 1 if uid is not None else None
        # voice masks for tv_listen_voice_indices: one bit per player slot (user_id)
        here = [r for r in rows if int(r["tick"]) == s["start"] and r.get("team_num") in (2, 3)]
        team = next((r["team_num"] for r in here if str(r["steamid"]) == s["steamid"]), None)
        s["voice_team"] = sum(1 << int(r["user_id"]) for r in here if r["team_num"] == team and int(r["user_id"]) < 32)
        s["voice_enemy"] = sum(1 << int(r["user_id"]) for r in here if r["team_num"] != team and int(r["user_id"]) < 32)


# ----------------------------------------------------------------------------- recording
LEAD = 3 * TICK


def q(path):
    return '"' + str(path).replace("\\", "/") + '"'


def game_cfg(demo, segs, st, job_dir, pass_no, last_pass):
    fps = int(st["fps"])
    hud = st["hud"]
    lines = ["// generated by csdemo studio"]
    if st.get("skins") and DT2_DLL.exists():
        # DemoTools2 applies the skins saved in DemoTools2.cfg (chosen once on the Skins page)
        lines += [f'mirv_loadlibrary "{DT2_DLL.as_posix()}"', "engine_no_focus_sleep 0"]
    lines += [
        "sv_cheats 1", "volume 0.6", "snd_mute_losefocus 0", "r_show_build_info 0",
        f"cl_drawhud {0 if hud == 'none' else 1}",
        f"cl_draw_only_deathnotices {1 if hud == 'killfeed' else 0}",
        f"spec_show_xray {1 if st['xray'] else 0}",
        f"tv_listen_voice_indices {-1 if st['voice'] else 0}",
        f"tv_listen_voice_indices_h {-1 if st['voice'] else 0}",
        "cl_trueview_show_status 0",        # hides the "TrueView: disabled (old demo)" notice
        "spec_show_bindings 0",             # hides the spectator key hints at the bottom
        "mirv_streams record screen enabled 1",
        # p4 instead of p7: the capture is only an intermediate file, the final encode happens in render
        'mirv_streams settings add ffmpeg studioNvenc "-c:v h264_nvenc -preset p4 -rc vbr '
        '-cq 17 -b:v 0 -pix_fmt yuv420p {QUOTE}{AFX_OUTPUT_FILE}{QUOTE}"',
        "mirv_streams record screen settings studioNvenc",
        "mirv_streams record startMovieWav 1",
        # host_framerate is only switched on while a clip records (see below); between clips,
        # e.g. the skins warm-up, the demo plays at normal real-time speed
        f"mirv_streams record fps {fps}", "host_framerate 0",
        f"mirv_streams record name {q(job_dir / 'rec')}",
        "mirv_cmd clear",
    ]
    # HUD cvars are re-applied after the demo has loaded, otherwise the map load resets them
    after_load = ["demoui", "cl_trueview_show_status 0", "spec_show_bindings 0",
                  f"cl_drawhud {0 if hud == 'none' else 1}",
                  f"cl_draw_only_deathnotices {1 if hud == 'killfeed' else 0}"]
    smoke = SMOKE_PRESETS.get(st["smoke"]) if st["smoke"] != "custom" else hex_rgb(st["smoke_custom"])
    if smoke:
        after_load += [f"mirv_colors smokes t {smoke[0]} {smoke[1]} {smoke[2]}",
                       f"mirv_colors smokes ct {smoke[0]} {smoke[1]} {smoke[2]}"]
    sky = SKY_PRESETS.get(st["sky"]) if st["sky"] != "custom" else (*hex_rgb(st["sky_custom"]), 255)
    if sky:
        after_load.append(f"mirv_sky color {sky[0]} {sky[1]} {sky[2]} {sky[3]}")
    skins = bool(st.get("skins") and DT2_DLL.exists())
    # with skins, start earlier so the gun materials have time to build before recording begins
    # (tested: 8 s was not enough for gun finishes, 25 s of normal playback was)
    first_lead = 25 * TICK if skins else LEAD
    lead = 10 * TICK if skins else LEAD  # knife/glove finishes need a few seconds after each jump
    noseek = bool(st.get("noseek"))

    def jump(at, target):
        # CS2 crashes when seeking in some demos recorded on an older game build; there we
        # fast-forward instead (demo_timescale) and drop back to normal speed before the clip
        if not noseek:
            return [f"mirv_cmd addAtTick {at} demo_gototick {target}"]
        if target - at < 3 * TICK:
            return []
        return [f"mirv_cmd addAtTick {at} demo_timescale 12", f"mirv_cmd addAtTick {target} demo_timescale 1"]

    lines += jump(64, max(65, segs[0]["start"] - first_lead))
    for c in after_load:
        lines.append(f"mirv_cmd addAtTick 66 {c}")
    for i, s in enumerate(segs):
        a, e = s["start"], s["end"]
        if skins:
            lines += [f"mirv_cmd addAtTick {a - 100} regenerate_weapon_skins",
                      f"mirv_cmd addAtTick {a - 20} regenerate_weapon_skins"]
        lines += [
            f"// {s['id']}",
            f"mirv_cmd addAtTick {a - 48} spec_lock_to_accountid {s['account_id']}",
            f"mirv_cmd addAtTick {a - 40} spec_player {s['slot']}",
            f"mirv_cmd addAtTick {a - 32} spec_mode 2",
            f"mirv_cmd addAtTick {a - 16} spec_player {s['slot']}",
            *voice_cmds(s, st, a - 30),
            f"mirv_cmd addAtTick {a - 2} host_framerate {fps}",
            f"mirv_cmd addAtTick {a} mirv_streams record take {s['id']}",
            f"mirv_cmd addAtTick {a} mirv_streams record start",
            f"mirv_cmd addAtTick {e} mirv_streams record end",
            f"mirv_cmd addAtTick {e + 1} host_framerate 0",
        ]
        if i + 1 < len(segs):
            nxt = segs[i + 1]["start"] - lead
            if nxt > e + 8:  # otherwise the next clip is close enough to just keep playing
                lines += jump(e + 4, nxt)
        else:
            lines.append(f"mirv_cmd addAtTick {e + 64} quit")
    lines.append(f"playdemo {q(demo)}")
    return "\n".join(lines) + "\n"


VOICE_MODES = ("pov", "both", "enemies", "team")


def voice_cmds(s, st, at):
    """Whose voice chat is heard in this clip.
    pov = the team of whoever is on screen, both = everyone,
    enemies / team = relative to the user, whatever the camera shows."""
    if not st.get("voice"):
        return []
    mode = st.get("voice_mode", "pov")
    if mode == "both" or "voice_team" not in s:
        return [f"mirv_cmd addAtTick {at} tv_listen_voice_indices -1", f"mirv_cmd addAtTick {at} tv_listen_voice_indices_h -1"]
    own = s["steamid"] == load_settings()["my_steamid"]
    if mode == "pov":
        mask = s["voice_team"]
    elif mode == "team":
        mask = s["voice_team"] if own else s["voice_enemy"]
    else:  # enemies
        mask = s["voice_enemy"] if own else s["voice_team"]
    return [f"mirv_cmd addAtTick {at} tv_listen_voice_indices {mask}", f"mirv_cmd addAtTick {at} tv_listen_voice_indices_h 0"]


def split_passes(segs):
    passes = []
    for s in segs:
        for p in passes:
            if s["start"] - LEAD > p[-1]["end"] + 8:
                p.append(s)
                break
        else:
            passes.append([s])
    return passes


def cs2_running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq cs2.exe", "/NH"], capture_output=True, text=True)
    return "cs2.exe" in out.stdout.lower()


REC_PROGRESS = None  # optional callback(done_parts, total_parts) while CS2 records
STALL_MIN = 10  # minutes without a new part before a CS2 run counts as stuck
REC_CACHE = REC_DIR / "cache"
REC_KEYS = ("rec_version", "noseek", "resolution", "fps", "hud", "xray", "voice", "voice_mode", "smoke", "smoke_custom", "sky", "sky_custom", "skins")


def _rec_key(st):
    import hashlib
    return hashlib.md5(json.dumps({k: st.get(k) for k in REC_KEYS}, sort_keys=True).encode()).hexdigest()[:10]


def _cache_index(demo):
    f = REC_CACHE / Path(demo).stem / "index.json"
    return f, (json.loads(f.read_text(encoding="utf-8")) if f.exists() else [])


def use_cache(demo, segs, st):
    """Point segments at earlier recordings that already cover them (same player, same look).
    Returns the segments that still have to be recorded."""
    _, idx = _cache_index(demo)
    key, todo = _rec_key(st), []
    for s in segs:
        fits = [e for e in idx if e["steamid"] == s["steamid"] and e["start"] <= s["start"] and e["end"] >= s["end"]
                and Path(e["video"]).exists()]
        hit = next((e for e in fits if e["key"] == key), None)
        if not hit and st.get("reuse_any_look") and fits:
            # Super montaj: a recording made earlier with other look settings (sky, smoke, HUD) beats
            # opening CS2 again for a one-second clip
            hit = fits[-1]
        if hit:
            s.update(video=hit["video"], audio=hit.get("audio"),
                     offset=(s["start"] - hit["start"]) / TICK, cut=(s["end"] - s["start"]) / TICK)
        else:
            todo.append(s)
    return todo


def remember(demo, segs, st):
    """Move fresh recordings into the cache so later videos of the same match reuse them."""
    f, idx = _cache_index(demo)
    f.parent.mkdir(parents=True, exist_ok=True)
    key = _rec_key(st)
    for s in segs:
        if s.get("offset") is not None or not s.get("video"):
            continue
        base = f"{s['steamid']}_{s['start']}_{s['end']}_{key}"
        v = f.parent / f"{base}.mp4"
        shutil.move(s["video"], v)
        a = None
        if s.get("audio"):
            a = f.parent / f"{base}.wav"
            shutil.move(s["audio"], a)
        s["video"], s["audio"] = str(v), (str(a) if a else None)
        idx.append({"key": key, "steamid": s["steamid"], "start": s["start"], "end": s["end"],
                    "video": str(v), "audio": str(a) if a else None})
    f.write_text(json.dumps(idx), encoding="utf-8")


def record(demo, segs, st, job_dir, log, cache=True):
    if cache:
        all_segs, segs = segs, use_cache(demo, segs, st)
        if len(segs) < len(all_segs):
            log(f"{len(all_segs) - len(segs)} ta bo'lak oldingi yozuvdan olinadi.")
        if not segs:
            return
    ensure_ffmpeg_for_hlae()
    while cs2_running():  # another recording (or the user) has the game open: wait for it
        time.sleep(10)
    w, h = RESOLUTIONS[st["resolution"]]
    # the user's own clips and the enemy-POV clips go in separate CS2 runs, so the skin setup can differ
    own = sorted((s for s in segs if s["steamid"] == load_settings()["my_steamid"]), key=lambda s: s["start"])
    other = sorted((s for s in segs if s["steamid"] != load_settings()["my_steamid"]), key=lambda s: s["start"])
    passes = split_passes(own) + split_passes(other)
    skins_on = bool(st.get("skins") and DT2_DLL.exists())
    cfg_dir = CS2_DIR / "game" / "csgo" / "cfg"
    for n, p in enumerate(passes, 1):
        if skins_on:
            mine_only = any(s["steamid"] != load_settings()["my_steamid"] for s in p)
            skins_for_everyone(demo, on=not mine_only)
        name = f"csdemo_studio_{n}"
        (cfg_dir / f"{name}.cfg").write_text(game_cfg(demo, p, st, job_dir, n, n == len(passes)), encoding="utf-8")
        cmd = [str(HLAE_DIR / "HLAE.exe"), "-customLoader", "-noGui", "-autoStart",
               "-hookDllPath", str(HLAE_DIR / "x64" / "AfxHookSource2.dll"),
               "-programPath", str(CS2_DIR / "game" / "bin" / "win64" / "cs2.exe"),
               "-cmdLine", f"-steam -insecure -novid -console -condebug -sw -w {w} -h {h} +exec {name}"]
        kind = "[pov] dushman nigohi" if any(s["steamid"] != load_settings()["my_steamid"] for s in p) else "[killar] killar"
        log(f"CS2 ochilmoqda ({n}/{len(passes)}): {kind}, {len(p)} ta bo'lak yoziladi. O'yin oynasiga tegmang.")
        for attempt in range(3):  # the first start after Steam/PC start can hang: try again before giving up
            subprocess.Popen(cmd, cwd=str(HLAE_DIR))
            t0 = time.time()
            while not cs2_running() and time.time() - t0 < 180:
                time.sleep(2)
            if cs2_running():
                break
            for exe in ("HLAE.exe", "cs2.exe"):
                subprocess.run(["taskkill", "/F", "/IM", exe], capture_output=True)
            if attempt < 2:
                log(f"CS2 ochilmadi, qayta urinib ko'rilmoqda ({attempt + 2}/3)...")
                time.sleep(5)
        else:
            raise RuntimeError("CS2 3 marta urinishda ham ochilmadi. Steam ochiqmi?")
        ids = [s["id"] for s in p]
        last, seen = time.time(), -1
        while cs2_running():
            time.sleep(3)
            # a take folder appears when a part starts recording; count the ones already finished
            started = sum(1 for i in ids if any((job_dir / "rec").glob(f"{i}*")))
            if started != seen:
                last, seen = time.time(), started
            elif time.time() - last > STALL_MIN * 60:
                # CS2 sits in the menu (demo did not load) or froze: close it, the parts left are retried
                log(f"CS2 {STALL_MIN} daqiqa davomida hech narsa yozmadi, yopilmoqda.")
                subprocess.run(["taskkill", "/F", "/IM", "cs2.exe"], capture_output=True)
                time.sleep(5)
                break
            if REC_PROGRESS:
                try:
                    REC_PROGRESS(max(0, started - 1), len(ids))
                except Exception:
                    pass
        if REC_PROGRESS:
            try:
                REC_PROGRESS(len(ids), len(ids))
            except Exception:
                pass
        log(f"{n}/{len(passes)} yozib bo'lindi.")
    if skins_on:
        skins_for_everyone(demo, on=False)  # leave the skin file as the user set it
    missing = [s for s in segs if not sorted((job_dir / "rec").glob(f"{s['id']}*"))]
    if missing and not st.get("noseek"):
        # most likely CS2 crashed while seeking (older demo build): fast-forward instead of seeking
        log(f"CS2 yopilib qoldi ({len(missing)} ta bo'lak yozilmadi). Sakramasdan, tezlatib qayta yozilmoqda.")
        record(demo, missing, dict(st, noseek=True), job_dir, log, cache=False)
        missing = [s for s in segs if not sorted((job_dir / "rec").glob(f"{s['id']}*"))]
    if missing and st.get("skins") and not st.get("_no_skin_retry"):
        # older demos can crash CS2 when DemoTools2 swaps skins: record those parts again without skins
        log(f"CS2 yopilib qoldi ({len(missing)} ta bo'lak yozilmadi). Skinlarsiz qayta yozilmoqda.")
        st2 = dict(st, skins=False, _no_skin_retry=True)
        record(demo, missing, st2, job_dir, log, cache=False)
    for s in segs:
        takes = sorted((job_dir / "rec").glob(f"{s['id']}*"))
        if not takes:
            raise RuntimeError(f"{s['id']} yozilmadi (CS2 konsol logi: game/csgo/console.log)")
        vids = [p for p in takes[-1].rglob("*.mp4")]
        wav = list(takes[-1].rglob("*.wav"))
        s["video"], s["audio"] = str(vids[0]), (str(wav[0]) if wav else None)
    if cache:
        remember(demo, segs, st)


def prefetch(demo, seg_lists, st, job_dir, log):
    """Record the union of many videos' segments once (per player), so each video only cuts from it."""
    spans = {}
    for segs in seg_lists:
        for s in segs:
            spans.setdefault(s["steamid"], []).append([s["start"], s["end"]])
    merged = []
    for sid, iv in spans.items():
        iv.sort()
        cur = []
        for a, b in iv:
            if cur and a <= cur[-1][1] + 2 * TICK:
                cur[-1][1] = max(cur[-1][1], b)
            else:
                cur.append([a, b])
        merged += [{"steamid": sid, "start": a, "end": b, "kills": [], "kill_ids": [], "card": None, "round": 0}
                   for a, b in cur]
    merged.sort(key=lambda s: s["start"])
    for i, s in enumerate(merged):
        s["id"] = f"u{i + 1:03d}"
        s["account_id"] = int(s["steamid"]) - STEAM64_BASE
    todo = use_cache(demo, merged, st)
    if not todo:
        return
    spec_slots(Path(demo), todo)
    log(f"Butun match bir marta yoziladi: {len(todo)} ta bo'lak, ~{sum(s['end'] - s['start'] for s in todo) / TICK:.0f} s.")
    record(demo, todo, st, job_dir, log, cache=False)
    remember(demo, todo, st)


# ----------------------------------------------------------------------------- card
def font(name, size):
    from PIL import ImageFont
    return ImageFont.truetype(str(FONT_DIR / name), size)


def steam_avatar(steamid):
    path = CACHE / f"avatar_{steamid}.jpg"
    if path.exists():
        return path
    try:
        xml = urllib.request.urlopen(f"https://steamcommunity.com/profiles/{steamid}?xml=1", timeout=8).read().decode("utf-8", "ignore")
        m = re.search(r"<avatarFull><!\[CDATA\[(.*?)\]\]>", xml)
        if m:
            path.write_bytes(urllib.request.urlopen(m.group(1), timeout=8).read())
            return path
    except Exception:
        pass
    return None


def make_card(card, steamid, st, out_png, scale=1.0):
    """Player card: round avatar, nick, tag chips and the user's brand badge (no third-party logo)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageOps

    S = lambda v: int(v * scale)
    W, H = S(900), S(250)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ax, ay, ar = S(20), S(30), S(95)           # avatar circle (left, top, radius)
    px0, py0, px1, py1 = S(120), S(62), S(800), S(212)

    # panel with shadow and a slanted right edge
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).polygon([(px0, py0 + 8), (px1, py0 + 8), (px1 - S(60), py1 + 8), (px0, py1 + 8)],
                                   fill=(0, 0, 0, 140))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(S(10))))
    d.polygon([(px0, py0), (px1, py0), (px1 - S(60), py1), (px0, py1)], fill=(14, 18, 28, 235))
    d.polygon([(px0, py0), (px1, py0), (px1 - S(4), py0 + S(5)), (px0, py0 + S(5))], fill=(0, 229, 160, 255))

    # avatar
    av = steam_avatar(steamid)
    size = 2 * ar
    if av:
        a = ImageOps.fit(Image.open(av).convert("RGBA"), (size, size))
    else:
        a = Image.new("RGBA", (size, size), (40, 48, 66, 255))
        ImageDraw.Draw(a).text((size / 2, size / 2), (card["name"] or "?")[:1].upper(),
                               font=font("seguibl.ttf", S(90)), fill="white", anchor="mm")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    ring = S(7)
    d.ellipse((ax - ring, ay - ring, ax + size + ring, ay + size + ring), fill=(0, 229, 160, 255))
    img.paste(a, (ax, ay), mask)

    # name
    tx = ax + size + S(36)
    d.text((tx, py0 + S(16)), card["name"], font=font("seguibli.ttf", S(54)), fill="white")

    # tag chips
    cx = tx
    for tag in card["tags"][:3]:
        f = font("segoeuib.ttf", S(28))
        tw = d.textlength(tag, font=f)
        d.rounded_rectangle((cx, py0 + S(92), cx + tw + S(40), py0 + S(136)), radius=S(22),
                            fill=(30, 40, 56, 255), outline=(0, 229, 160, 255), width=S(2))
        d.text((cx + S(20), py0 + S(114)), tag, font=f, fill=(225, 255, 245), anchor="lm")
        cx += tw + S(56)

    # brand badge (the user's own name/logo)
    brand = (st.get("brand_name") or "").strip()
    logo = BRAND_DIR / st["brand_logo"] if st.get("brand_logo") else None
    if brand or (logo and logo.exists()):
        f = font("seguibl.ttf", S(24))
        bw = int(d.textlength(brand, font=f)) + S(36)
        lw = 0
        if logo and logo.exists():
            lg = Image.open(logo).convert("RGBA")
            lg.thumbnail((S(120), S(34)))
            lw = lg.width + S(10)
        bx1 = px1 - S(10)
        bx0 = bx1 - bw - lw
        d.rounded_rectangle((bx0, py0 - S(22), bx1, py0 + S(18)), radius=S(20), fill=(0, 229, 160, 255))
        if lw:
            img.alpha_composite(lg, (bx0 + S(14), py0 - S(2) - lg.height // 2))
        d.text((bx0 + S(18) + lw, py0 - S(2)), brand, font=f, fill=(8, 20, 16), anchor="lm")
    img.save(out_png)
    return out_png


def make_watermark(st, out_png, scale=1.0):
    from PIL import Image, ImageDraw
    brand = (st.get("brand_name") or "").strip()
    logo = BRAND_DIR / st["brand_logo"] if st.get("brand_logo") else None
    if not brand and not (logo and logo.exists()):
        return None
    S = lambda v: int(v * scale)
    f = font("seguibl.ttf", S(26))
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tw = int(tmp.textlength(brand, font=f)) if brand else 0
    lg = None
    if logo and logo.exists():
        lg = Image.open(logo).convert("RGBA")
        lg.thumbnail((S(140), S(40)))
    W = tw + (lg.width + S(10) if lg else 0) + S(36)
    img = Image.new("RGBA", (W, S(52)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, W - 1, S(51)), radius=S(26), fill=(10, 14, 22, 150))
    x = S(18)
    if lg:
        img.alpha_composite(lg, (x, S(26) - lg.height // 2))
        x += lg.width + S(10)
    if brand:
        d.text((x, S(26)), brand, font=f, fill=(255, 255, 255, 230), anchor="lm")
    img.save(out_png)
    return out_png


# ----------------------------------------------------------------------------- render
def slowmo_parts(dur, kill_times, pre=0.35, post=0.45, factor=2.0):
    parts, cur = [], 0.0
    for t in sorted(kill_times):
        a, b = max(cur, t - pre), min(dur, t + post)
        if b <= a:
            continue
        if a > cur:
            parts.append((cur, a, 1.0))
        parts.append((a, b, factor))
        cur = b
    if cur < dur:
        parts.append((cur, dur, 1.0))
    return parts


def render_segment(seg, st, job_dir, out_path, log):
    ff = ffmpeg_bin()
    w, h = RESOLUTIONS[st["resolution"]]
    fps = int(st["fps"])
    vertical = st["orientation"] == "vertical"
    scale = h / 1080
    # a segment may be a slice of a longer cached recording (offset/cut in seconds)
    cut = ["-ss", f"{seg['offset']:.3f}", "-t", f"{seg['cut']:.3f}"] if seg.get("offset") is not None else []
    dur = seg["cut"] if cut else probe_duration(seg["video"])
    fx = seg.get("fx", [])
    slow_times = [f["t"] for f in fx if f["slowmo"]]
    shake_times = [f["t"] for f in fx if f["shake"]]

    inputs = [*cut, "-i", seg["video"]]
    inputs += [*cut, "-i", seg["audio"]] if seg.get("audio") else ["-f", "lavfi", "-t", str(dur), "-i", "anullsrc=r=48000:cl=stereo"]
    fc = []
    # 0) camera shake: a short jitter of a slightly zoomed frame at each chosen kill
    src = "0:v"
    if shake_times:
        on = "+".join(f"between(t,{t - 0.05:.2f},{t + 0.4:.2f})" for t in shake_times)
        fc.append(f"[0:v]scale=iw*1.06:ih*1.06,crop=iw/1.06:ih/1.06:"
                  f"x='(iw-ow)/2+({on})*18*sin(t*70)':y='(ih-oh)/2+({on})*12*cos(t*55)'[shk]")
        src = "shk"
    # 1) speed changes (slow motion on chosen kills)
    parts = slowmo_parts(dur, slow_times) if slow_times else [(0, dur, 1.0)]
    if len(parts) > 1:
        fc.append(f"[{src}]split={len(parts)}" + "".join(f"[sp{i}]" for i in range(len(parts))))
        srcs = [f"sp{i}" for i in range(len(parts))]
    else:
        srcs = [src]
    for i, (a, b, f) in enumerate(parts):
        fc.append(f"[{srcs[i]}]trim={a:.3f}:{b:.3f},setpts={f}*(PTS-STARTPTS)[v{i}]")
        atempo = ",atempo=0.5" if f == 2.0 else ""
        fc.append(f"[1:a]aresample=48000,atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS{atempo}[a{i}]")
    fc.append("".join(f"[v{i}][a{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=1[vc][ac]")
    total = sum((b - a) * f for a, b, f in parts)

    # 2) frame: scale / vertical crop
    if vertical:
        fc.append(f"[vc]scale=-2:{1920},crop=1080:1920,fps={fps},setsar=1[vb]")
        ow, oh = 1080, 1920
    else:
        fc.append(f"[vc]scale={w}:{h}:flags=lanczos,fps={fps},setsar=1[vb]")
        ow, oh = w, h
    last = "vb"
    n_in = 2
    # 3) player card slides in from the left, stays ~4 s, fades out
    if st["player_card"] and seg.get("card"):
        card_png = job_dir / f"card_{seg['id']}.png"
        make_card(seg["card"], seg["steamid"], st, card_png, scale=(oh / 1080 if not vertical else 1.0))
        inputs += ["-loop", "1", "-t", "5", "-i", str(card_png)]
        x0 = int(40 * scale) if not vertical else 40
        y0 = oh - int((250 + 110) * (scale if not vertical else 1))
        fc.append(f"[{n_in}:v]format=rgba,fade=t=in:st=0.2:d=0.35:alpha=1,fade=t=out:st=4.2:d=0.5:alpha=1[card]")
        fc.append(f"[{last}][card]overlay=x='if(lt(t,0.2),-w,if(lt(t,0.6),-w+(t-0.2)/0.4*(w+{x0}),{x0}))'"
                  f":y={y0}:eof_action=pass[vk]")
        last, n_in = "vk", n_in + 1
    # 4) small brand watermark (top-right)
    if st["watermark"]:
        wm = make_watermark(st, job_dir / "watermark.png", scale=(oh / 1080 if not vertical else 1.0))
        if wm:
            inputs += ["-i", str(wm)]
            fc.append(f"[{n_in}:v]format=rgba,colorchannelmixer=aa=0.85[wm]")
            fc.append(f"[{last}][wm]overlay=x=W-w-{int(30 * scale)}:y={int(30 * scale) if not vertical else 120}[vw]")
            last, n_in = "vw", n_in + 1
    # 5) enemy-POV clips: only a soft vignette, no text (the user did not want a name label)
    if seg.get("pov"):
        fc.append(f"[{last}]vignette=PI/5[vp]")
        last = "vp"
    # soft dip to black between clips instead of a hard jump cut
    fo = max(0.0, total - 0.22)
    fc.append(f"[{last}]fade=t=in:st=0:d=0.25,fade=t=out:st={fo:.3f}:d=0.22,format=yuv420p[vout]")
    fc.append(f"[ac]volume={float(st['game_volume']):.2f},afade=t=in:st=0:d=0.15,afade=t=out:st={fo:.3f}:d=0.22[aout]")

    bitrate = {"720p": "8M", "1080p": "16M", "1440p": "28M"}[st["resolution"]]
    if fps >= 120:
        bitrate = str(int(bitrate[:-1]) * 3 // 2) + "M"
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", *inputs,
           "-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]",
           "-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-b:v", bitrate,
           "-maxrate", str(int(bitrate[:-1]) * 3 // 2) + "M", "-bufsize", str(int(bitrate[:-1]) * 2) + "M",
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-t", f"{total:.3f}", str(out_path)]
    subprocess.run(cmd, check=True)
    return total


def make_intro(first_part, title, subtitle, st, out_path):
    """2.5 s opening: the first frame, blurred, with the title sliding in (same codec as the parts)."""
    ff = ffmpeg_bin()
    w, h = RESOLUTIONS[st["resolution"]]
    if st["orientation"] == "vertical":
        w, h = 1080, 1920
    fps = int(st["fps"])
    s = h / 1080
    fb = str(FONT_DIR / "seguibli.ttf").replace("\\", "/").replace(":", "\\:")
    fr = str(FONT_DIR / "segoeuib.ttf").replace("\\", "/").replace(":", "\\:")
    esc = lambda t: t.replace("\\", "").replace(":", "\\:").replace("'", "")
    brand = esc((st.get("brand_name") or "").strip())
    vf = (f"trim=end_frame=1,loop=loop={int(2.5 * fps)}:size=1:start=0,setpts=N/{fps}/TB,fps={fps},"
          f"scale={w}:{h},boxblur=18:2,eq=brightness=-0.18,"
          f"drawbox=x=0:y=ih*0.42:w='min(iw,iw*t/0.5)':h={int(6 * s)}:color=0x00e5a0:t=fill,"
          f"drawtext=fontfile='{fb}':text='{esc(title)}':fontsize={int(96 * s)}:fontcolor=white:"
          f"x=(w-tw)/2:y=h*0.42-th-{int(24 * s)}:alpha='min(1,t/0.4)',"
          f"drawtext=fontfile='{fr}':text='{esc(subtitle)}':fontsize={int(40 * s)}:fontcolor=0xd8fff1:"
          f"x=(w-tw)/2:y=h*0.42+{int(30 * s)}:alpha='min(1,max(0,(t-0.3)/0.4))'"
          + (f",drawtext=fontfile='{fr}':text='{brand}':fontsize={int(30 * s)}:fontcolor=0x00e5a0:"
             f"x=(w-tw)/2:y=h*0.42+{int(100 * s)}:alpha='min(1,max(0,(t-0.6)/0.4))'" if brand else "")
          + ",fade=t=out:st=2.1:d=0.4,format=yuv420p")
    # take the still from 1.2 s in: the part itself starts with a fade from black
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-ss", "1.2", "-i", str(first_part),
                    "-f", "lavfi", "-t", "2.5", "-i", "anullsrc=r=48000:cl=stereo",
                    "-vf", vf, "-map", "0:v", "-map", "1:a", "-t", "2.5",
                    "-c:v", "h264_nvenc", "-preset", "p6", "-b:v", "12M", "-r", str(fps),
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(out_path)], check=True)
    return out_path


def finish(parts, st, out_path, log):
    """Join rendered parts and mix in the music."""
    ff = ffmpeg_bin()
    lst = out_path.with_suffix(".txt")
    lst.write_text("".join(f"file '{Path(p).as_posix()}'\n" for p in parts), encoding="utf-8")
    joined = out_path.with_name(out_path.stem + "_nomusic.mp4")
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(joined)], check=True)
    lst.unlink()
    music = MUSIC_DIR / st["music"] if st.get("music") else None
    if not music or not music.exists():
        joined.replace(out_path)
        return out_path
    dur = probe_duration(joined)
    mv = float(st["music_volume"])
    fade_st = max(0.0, dur - 2.5)
    fc = (f"[1:a]atrim=start={float(st['music_start']):.2f},asetpts=PTS-STARTPTS,aresample=48000,"
          f"volume={mv:.2f},afade=t=in:st=0:d=1,afade=t=out:st={fade_st:.2f}:d=2.5[m];"
          f"[0:a][m]amix=inputs=2:duration=first:normalize=0[a]")
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(joined), "-i", str(music),
                    "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path)], check=True)
    joined.unlink()
    return out_path


# ----------------------------------------------------------------------------- jobs
JOBS = {}
THUMBS = CACHE / "thumbs"
THUMBS.mkdir(exist_ok=True)


def list_clips():
    clips = []
    for f in OUT_DIR.glob("*.mp4"):
        if f.stem.endswith("_nomusic"):
            continue
        meta = {}
        side = f.with_suffix(".json")
        if side.exists():
            try:
                meta = json.loads(side.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        tags = meta.get("tags") or []
        if not tags:  # older files: guess from the name
            m = re.search(r"_(\d)K_|ace", f.name, re.I)
            if m:
                tags = ["Ace" if "ace" in m.group(0).lower() else f"{m.group(1)}K"]
            if "montage" in f.name.lower():
                tags = ["Montaj"]
        clips.append({"file": f.name, "title": meta.get("title") or f.stem, "tags": tags,
                      "map": meta.get("map", ""), "score": meta.get("score", ""), "rounds": meta.get("rounds", []),
                      "player": meta.get("player", ""), "demo": Path(meta["demo"]).stem if meta.get("demo") else "",
                      "created": meta.get("created") or f.stat().st_mtime,
                      "duration": meta.get("duration"), "size_mb": round(f.stat().st_size / 1e6, 1)})
    clips.sort(key=lambda c: c["created"], reverse=True)
    return clips


def thumb(name):
    src = OUT_DIR / Path(name).name
    out = THUMBS / (src.stem + ".jpg")
    if src.exists() and (not out.exists() or out.stat().st_mtime < src.stat().st_mtime):
        dur = probe_duration(src)
        subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{min(4.0, dur / 3):.2f}", "-i", str(src),
                        "-frames:v", "1", "-vf", "scale=480:-2", str(out)], check=False)
    return out if out.exists() else None


def delete_clip(name):
    src = OUT_DIR / Path(name).name
    for p in (src, src.with_suffix(".json"), THUMBS / (src.stem + ".jpg")):
        if p.exists():
            p.unlink()


# ----------------------------------------------------------------------------- skins (DemoTools2)
DT2_DLL = ROOT / "tools" / "DemoTools2" / "DemoTools2.dll"


def skins_status():
    cfg = DT2_DLL.with_name("DemoTools2.cfg")
    return {"installed": DT2_DLL.exists(), "configured": cfg.exists(),
            "cfg": cfg.read_text(encoding="utf-8", errors="ignore")[:4000] if cfg.exists() else ""}


SKIN_CATALOG_RAW = CACHE / "skins_catalog.json"   # public ByMykel/CSGO-API list (names, paint ids, images)
SKIN_CATALOG = CACHE / "skins_catalog_small.json"


def skin_catalog():
    """Weapons with their finishes, grouped by item definition index."""
    if SKIN_CATALOG.exists():
        return json.loads(SKIN_CATALOG.read_text(encoding="utf-8"))
    if not SKIN_CATALOG_RAW.exists():
        url = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins.json"
        SKIN_CATALOG_RAW.write_bytes(urllib.request.urlopen(url, timeout=60).read())
    raw = json.loads(SKIN_CATALOG_RAW.read_text(encoding="utf-8"))
    weapons = {}
    for s in raw:
        w = s.get("weapon") or {}
        if not w.get("weapon_id") or not s.get("paint_index"):
            continue
        cat = (s.get("category") or {}).get("name", "")
        kind = "knife" if cat == "Knives" else "gloves" if cat == "Gloves" else "gun"
        e = weapons.setdefault(w["weapon_id"], {"def": w["weapon_id"], "name": w["name"], "kind": kind,
                                                "category": cat, "skins": []})
        e["skins"].append({"paint": int(s["paint_index"]), "name": (s.get("pattern") or {}).get("name") or s["name"],
                           "color": (s.get("rarity") or {}).get("color", "#888"), "image": s.get("image"),
                           "min": s.get("min_float") or 0, "max": s.get("max_float") or 1})
    out = sorted(weapons.values(), key=lambda w: (["knife", "gloves", "gun"].index(w["kind"]), w["category"], w["name"]))
    for w in out:
        w["skins"].sort(key=lambda s: s["name"])
    SKIN_CATALOG.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def _dt2_cfg():
    return DT2_DLL.with_name("DemoTools2.cfg")


def read_loadout(steamid):
    """The user's block in DemoTools2.cfg as {"gun:7": {...}, "knife": {...}, "gloves": {...}}."""
    cfg = _dt2_cfg()
    out, mine = {}, False
    if not cfg.exists():
        return out
    for line in cfg.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        if parts[0] == "player":
            mine = len(parts) > 1 and parts[1] == steamid
            continue
        if not mine:
            continue
        kind = parts[0].split(".")[-1]
        side = parts[0].split(".")[0] if "." in parts[0] else "both"
        if kind in ("gun", "knife", "gloves") and len(parts) > 1:
            vals = dict(p.split("=", 1) for p in parts[2:] if "=" in p)
            key = f"gun:{parts[1]}" if kind == "gun" else kind
            if side != "both":
                key += f":{side}"
            out[key] = {"kind": kind, "def": int(parts[1]), "side": side, "paint": int(vals.get("paint", 0)),
                        "wear": float(vals.get("wear", 0.01)), "seed": int(vals.get("seed", 0)),
                        "stattrak": int(vals.get("stattrak", -1)), "extra": {k: v for k, v in vals.items()
                                                                              if k not in ("paint", "wear", "seed", "stattrak")}}
        elif kind == "agent":
            out[f"agent:{side}"] = {"kind": "agent", "side": side, "raw": line.strip()}
    return out


def write_loadout(steamid, name, items):
    """Replace the user's block in DemoTools2.cfg (other players and settings are kept)."""
    if cs2_running():
        raise RuntimeError("CS2 ochiq. Avval uni yoping: DemoTools2 yopilishda faylni qayta yozadi.")
    cfg = _dt2_cfg()
    lines = cfg.read_text(encoding="utf-8", errors="ignore").splitlines() if cfg.exists() else []
    kept, skip = [], False
    for line in lines:
        parts = line.split()
        if parts and parts[0] == "player":
            skip = len(parts) > 1 and parts[1] == steamid
        if not skip:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    block = ["", f"player {steamid} {name}"]
    order = {"gun": 0, "knife": 1, "gloves": 2, "agent": 3}
    for it in sorted(items.values(), key=lambda x: (order.get(x["kind"], 9), x.get("def", 0))):
        if it["kind"] == "agent":
            block.append(it["raw"])
            continue
        if not it.get("paint") and it["kind"] == "gun":
            continue
        prefix = "" if it.get("side", "both") == "both" else it["side"] + "."
        extra = "".join(f" {k}={v}" for k, v in (it.get("extra") or {}).items())
        block.append(f"{prefix}{it['kind']} {it['def']} paint={it['paint']} wear={float(it.get('wear', 0.01)):.6f} "
                     f"seed={int(it.get('seed', 0))} stattrak={int(it.get('stattrak', -1))}{extra}")
    if cfg.exists():
        shutil.copy2(cfg, cfg.with_suffix(".cfg.bak"))
    cfg.write_text("\n".join(kept + block) + "\n", encoding="utf-8")


def skins_for_everyone(demo, on):
    """While recording the user's own clips, give every player in the demo the user's loadout, so a gun
    picked up from someone else also shows the user's skin. Off again for enemy-POV parts."""
    if not DT2_DLL.exists():
        return
    st = load_settings()
    me = st["my_steamid"]
    mine = read_loadout(me)
    cfg = _dt2_cfg()
    text = cfg.read_text(encoding="utf-8", errors="ignore").splitlines() if cfg.exists() else []
    # drop blocks we added earlier (marked with a trailing "# all"), keep everything else
    kept, skip = [], False
    for line in text:
        parts = line.split()
        if parts and parts[0] == "player":
            skip = line.rstrip().endswith("# all")
        if not skip:
            kept.append(line)
    if on and mine:
        c = cache_file(demo)
        players = json.loads(c.read_text(encoding="utf-8")).get("players", []) if c.exists() else []
        for p in players:
            if p["steamid"] == me:
                continue
            kept.append(f"player {p['steamid']} copy # all")
            for it in mine.values():
                # guns only: giving everyone the knife/gloves too made DemoTools2 drop the user's own
                # gloves and knife finish in later rounds (tested on Anubis 7-13, round 18)
                if it["kind"] != "gun":
                    continue
                prefix = "" if it.get("side", "both") == "both" else it["side"] + "."
                kept.append(f"{prefix}{it['kind']} {it['def']} paint={it['paint']} wear={it['wear']:.6f} "
                            f"seed={it['seed']} stattrak={it['stattrak']}")
    cfg.write_text("\n".join(kept) + "\n", encoding="utf-8")


def launch_skin_setup(demo_path):
    """Open CS2 with DemoTools2 so the user can pick skins in its window (press Insert)."""
    if cs2_running():
        raise RuntimeError("CS2 allaqachon ochiq. Uni yoping.")
    demo = ensure_dem(demo_path)
    cfg = CS2_DIR / "game" / "csgo" / "cfg" / "csdemo_skins.cfg"
    cfg.write_text("\n".join([
        f'mirv_loadlibrary "{DT2_DLL.as_posix()}"', "engine_no_focus_sleep 0",
        "cl_trueview_show_status 0", f"playdemo {q(demo)}"]) + "\n", encoding="utf-8")
    subprocess.Popen([str(HLAE_DIR / "HLAE.exe"), "-customLoader", "-noGui", "-autoStart",
                      "-hookDllPath", str(HLAE_DIR / "x64" / "AfxHookSource2.dll"),
                      "-programPath", str(CS2_DIR / "game" / "bin" / "win64" / "cs2.exe"),
                      "-cmdLine", "-steam -insecure -novid -console -sw -w 1600 -h 900 +exec csdemo_skins"],
                     cwd=str(HLAE_DIR))


def safe_name(s):
    return re.sub(r'[^\w\-. ]+', "_", s, flags=re.UNICODE).strip() or "montage"


# Only one video is made at a time: CS2 can run once, and every job writes the same
# csdemo_studio_N.cfg files, so parallel jobs overwrite each other's recordings.
JOB_LOCK = threading.Lock()
JOB_SEQ = threading.Lock()
QUEUE_DIR = CACHE / "jobs"  # requests of unfinished jobs, so a restart of the server resumes them
QUEUE_DIR.mkdir(exist_ok=True)


def _queued(job, req):
    job["log"].append(time.strftime("%H:%M:%S ") + "Navbatda: oldingi video tugashini kutmoqda.")
    with JOB_LOCK:
        job["log"].append(time.strftime("%H:%M:%S ") + "Navbat keldi.")
        try:
            run_job(job, req)
        finally:
            (QUEUE_DIR / f"{job['id']}.json").unlink(missing_ok=True)


def start_job(req, job_id=None):
    with JOB_SEQ:
        if not job_id:
            job_id = time.strftime("%Y%m%d_%H%M%S")
            n = 1
            while job_id in JOBS or (REC_DIR / job_id).exists():  # two clicks in one second
                n += 1
                job_id = time.strftime("%Y%m%d_%H%M%S") + f"_{n}"
        job = {"id": job_id, "state": "running", "log": [], "progress": 0, "output": None, "error": None,
               "title": req.get("title")}
        JOBS[job_id] = job
    (QUEUE_DIR / f"{job_id}.json").write_text(json.dumps({"id": job_id, "req": req}, ensure_ascii=False),
                                              encoding="utf-8")
    threading.Thread(target=_queued, args=(job, req), daemon=True).start()
    return job


def resume_jobs():
    """Start again the jobs that were queued or running when the server stopped (oldest first)."""
    for f in sorted(QUEUE_DIR.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            start_job(d["req"], job_id=d["id"])
        except Exception:  # noqa: BLE001
            f.unlink(missing_ok=True)


def run_job(job, req):
    def log(msg):
        job["log"].append(time.strftime("%H:%M:%S ") + msg)

    try:
        st = load_settings()
        st.update(req.get("settings") or {})
        if req.get("mode") == "template":  # Super montaj: kills from many matches on a song's beats
            import montage
            montage.run(job, req, log, st)
            return
        a = analyze(req["demo"])
        demo = Path(a["demo"])
        segs = build_segments(a, req["mode"], req.get("items") or [], req.get("steamid"),
                              keep_gaps=not st.get("cut_gaps", True))
        if not segs:
            raise RuntimeError("Hech narsa tanlanmagan")
        add_effects(a, segs, req.get("effects") or {}, bool(st["slowmo"]))
        segs = add_enemy_pov(a, segs, st.get("enemy_pov", "off"))
        job_dir = REC_DIR / job["id"]
        job_dir.mkdir(parents=True, exist_ok=True)
        spec_slots(demo, segs)
        total_s = sum(s["end"] - s["start"] for s in segs) / TICK
        log(f"{len(segs)} ta bo'lak, jami ~{total_s:.0f} s video. Yozish boshlanmoqda.")
        job["progress"] = 5
        record(demo, segs, st, job_dir, log)
        job["progress"] = 60
        parts = []
        for i, s in enumerate(segs, 1):
            out = job_dir / f"part_{s['id']}.mp4"
            render_segment(s, st, job_dir, out, log)
            parts.append(out)
            job["progress"] = 60 + int(35 * i / len(segs))
            log(f"Bo'lak {i}/{len(segs)} tayyor.")
        name = safe_name(req.get("title") or f"{a['map']} montage")
        if st.get("intro"):
            pl = next((p for p in a["players"] if p["steamid"] == segs[0]["steamid"]), {})
            intro = job_dir / "intro.mp4"
            make_intro(parts[0], req.get("title") or name, f"{pl.get('name', '')}  ·  "
                       f"{a['map'].replace('de_', '').title()}  ·  {a['teams']['a']['score']}:{a['teams']['b']['score']}",
                       st, intro)
            parts.insert(0, intro)
        out_dir = Path(req["out_dir"]) if req.get("out_dir") else OUT_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        final = out_dir / (f"{name}.mp4" if req.get("out_dir") else f"{name}_{job['id']}.mp4")
        finish(parts, st, final, log)
        # sidecar with what the clip is, for the Clips page
        tags = []
        for s in segs:
            if s.get("card"):
                tags += [t for t in s["card"]["tags"] if t not in tags]
        if req["mode"] == "kills":
            tags = ["Montaj"] + tags
        meta = {"title": req.get("title") or name, "mode": req["mode"], "tags": tags,
                "map": a["map"], "score": f"{a['summary']['score_me']}:{a['summary']['score_op']}",
                "rounds": sorted({s["round"] for s in segs if s.get("round")}),
                "player": next((p["name"] for p in a["players"] if p["steamid"] == req.get("steamid")), ""),
                "created": time.time(), "duration": round(probe_duration(final), 1), "demo": a["demo"]}
        final.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        job["output"] = final.name
        job["progress"] = 100
        job["state"] = "done"
        log(f"Tayyor: output\\{final.name}")
    except Exception as e:  # noqa: BLE001 - shown to the user in the page
        job["state"] = "error"
        job["error"] = str(e)
        log("Xato: " + str(e))
