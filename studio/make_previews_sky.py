"""Sky tint previews from a moment where lots of sky is on screen (Ancient, round 16 start)."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402

OUT = core.CACHE / "previews"
STEP = 40
demo = core.ROOT / "acient.dem"
a = core.analyze(str(demo))
h = [x for x in a["highlights"] if x["id"].startswith("r16_52041")][0]
start = h["chunks"][0][0]
skies = list(core.SKY_PRESETS.items())
extra = []
for i, (k, v) in enumerate(skies):
    c = "default" if v is None else f"{v[0]} {v[1]} {v[2]} {v[3]}"
    extra.append(f"mirv_cmd addAtTick {start + i * STEP - 6} mirv_sky color {c}")
st = core.load_settings()
st.update(sky="default", smoke="default", hud="none", skins=False, resolution="1080p", fps=60)
segs = [{"id": "sky", "steamid": core.load_settings()["my_steamid"], "start": start, "end": start + STEP * len(skies) + 16,
         "kills": [], "card": None, "round": 0, "account_id": int(core.load_settings()["my_steamid"]) - core.STEAM64_BASE}]
core.spec_slots(demo, segs)
orig = core.game_cfg
core.game_cfg = lambda *x: orig(*x).replace("playdemo", "\n".join(extra) + "\nplaydemo")
job = core.REC_DIR / "previews_sky"
job.mkdir(exist_ok=True)
core.record(demo, segs, st, job, print)
for i, (k, _) in enumerate(skies):
    t = (i * STEP + STEP * 0.6) / core.TICK
    subprocess.run([core.ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", segs[0]["video"], "-frames:v", "1",
                    "-vf", "scale=480:-2", str(OUT / f"sky_{k}.jpg")], check=True)
print("done")
