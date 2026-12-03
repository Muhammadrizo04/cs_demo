"""Smoke-color and HUD previews. Smoke colors only apply to smokes that pop after the color is set,
so each color gets its own smoke (seen through the thrower's eyes). HUD modes are separate takes."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
from demoparser2 import DemoParser  # noqa: E402

OUT = core.CACHE / "previews"
OUT.mkdir(exist_ok=True)
demo = core.ROOT / "acient.dem"


def smokes():
    d = DemoParser(str(demo)).parse_event("smokegrenade_detonate").sort_values("tick")
    picked, last = [], -10 ** 9
    for r in d.to_dict("records"):
        if r["tick"] - last > 8 * 64:
            picked.append((int(r["tick"]), str(r["user_steamid"])))
            last = r["tick"]
    return picked


def run_smokes():
    colors = list(core.SMOKE_PRESETS.items())
    picks = smokes()[: len(colors)]
    segs, extra = [], []
    for i, ((name, v), (tick, sid)) in enumerate(zip(colors, picks)):
        c = "default" if v is None else f"{v[0]} {v[1]} {v[2]}"
        extra += [f"mirv_cmd addAtTick {tick - 160} mirv_colors smokes t {c}",
                  f"mirv_cmd addAtTick {tick - 160} mirv_colors smokes ct {c}"]
        segs.append({"id": f"sm{i:02d}", "steamid": sid, "start": tick + 64, "end": tick + 64 + 96, "kills": [],
                     "card": None, "round": 0, "account_id": int(sid) - core.STEAM64_BASE, "name": name})
    st = core.load_settings()
    st.update(sky="default", smoke="default", hud="killfeed", skins=False, resolution="1080p", fps=60)
    core.spec_slots(demo, segs)
    orig = core.game_cfg
    core.game_cfg = lambda *x: orig(*x).replace("playdemo", "\n".join(extra) + "\nplaydemo")
    job = core.REC_DIR / "previews_smoke"
    job.mkdir(exist_ok=True)
    core.record(demo, segs, st, job, print)
    core.game_cfg = orig
    for s in segs:
        subprocess.run([core.ffmpeg_bin(), "-y", "-v", "error", "-ss", "1.0", "-i", s["video"], "-frames:v", "1",
                        "-vf", "scale=480:-2", str(OUT / f"smoke_{s['name']}.jpg")], check=True)


def run_hud():
    a = core.analyze(str(demo))
    h = [x for x in a["highlights"] if x["id"].startswith("r16_52041")][0]
    s0 = h["chunks"][0][0] + 2 * 64
    for mode in ("full", "killfeed", "none"):
        st = core.load_settings()
        st.update(sky="default", smoke="default", hud=mode, skins=False, resolution="1080p", fps=60)
        segs = [{"id": "hd", "steamid": core.load_settings()["my_steamid"], "start": s0, "end": s0 + 96, "kills": [], "card": None,
                 "round": 0, "account_id": int(core.load_settings()["my_steamid"]) - core.STEAM64_BASE}]
        core.spec_slots(demo, segs)
        job = core.REC_DIR / f"previews_hud_{mode}"
        job.mkdir(exist_ok=True)
        core.record(demo, segs, st, job, print)
        subprocess.run([core.ffmpeg_bin(), "-y", "-v", "error", "-ss", "1.0", "-i", segs[0]["video"], "-frames:v", "1",
                        "-vf", "scale=640:-2", str(OUT / f"hud_{mode}.jpg")], check=True)


if __name__ == "__main__":
    run_smokes()
    run_hud()
    print("done")
