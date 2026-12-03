"""Record one short CS2 take that cycles through every smoke color, sky tint and HUD mode,
then cut a still for each one into cache/previews/ (used as pictures on the settings page)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402

OUT = core.CACHE / "previews"
OUT.mkdir(exist_ok=True)
STEP = 80  # ticks each look is held (1.25 s)


def main():
    demo = Path(core.ROOT / "acient.dem")
    me = core.load_settings()["my_steamid"]
    smoke_tick = 54510  # a smoke the user threw on Ancient; it stays on screen for a while
    steps = []
    for k, v in core.SMOKE_PRESETS.items():
        c = "default" if v is None else f"{v[0]} {v[1]} {v[2]}"
        steps.append((f"smoke_{k}", [f"mirv_colors smokes t {c}", f"mirv_colors smokes ct {c}"]))
    steps.append(("reset_smoke", ["mirv_colors smokes t default", "mirv_colors smokes ct default"]))
    for k, v in core.SKY_PRESETS.items():
        c = "default" if v is None else f"{v[0]} {v[1]} {v[2]} {v[3]}"
        steps.append((f"sky_{k}", [f"mirv_sky color {c}"]))
    steps.append(("reset_sky", ["mirv_sky color default"]))
    for k, a, b in (("full", 1, 0), ("killfeed", 1, 1), ("none", 0, 0)):
        steps.append((f"hud_{k}", [f"cl_drawhud {a}", f"cl_draw_only_deathnotices {b}"]))

    start = smoke_tick + 64
    end = start + STEP * len(steps) + 32
    st = core.load_settings()
    st.update(sky="default", smoke="default", hud="full", skins=False, resolution="1080p", fps=60)
    segs = [{"id": "pv", "steamid": me, "start": start, "end": end, "kills": [], "card": None, "round": 0,
             "account_id": int(me) - core.STEAM64_BASE}]
    core.spec_slots(demo, segs)
    extra = []
    for i, (_, cmds) in enumerate(steps):
        for c in cmds:
            extra.append(f"mirv_cmd addAtTick {start + i * STEP - 8} {c}")
    orig = core.game_cfg
    core.game_cfg = lambda *x: orig(*x).replace("playdemo", "\n".join(extra) + "\nplaydemo")
    job = core.REC_DIR / "previews"
    job.mkdir(exist_ok=True)
    core.record(demo, segs, st, job, print)
    ff = core.ffmpeg_bin()
    import subprocess
    for i, (name, _) in enumerate(steps):
        if name.startswith("reset"):
            continue
        t = (i * STEP + STEP * 0.6) / core.TICK
        subprocess.run([ff, "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", segs[0]["video"], "-frames:v", "1",
                        "-vf", "scale=480:-2", str(OUT / f"{name}.jpg")], check=True)
        print("preview", name)


if __name__ == "__main__":
    main()
