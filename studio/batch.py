"""Make videos for many demos in one go, with the settings saved on the Studio page.

For every demo the user played in:
    videos/<date> <map> <score>/kills/      all of the user's kills in one montage
    videos/<date> <map> <score>/highlights/ one video per Ace / 4K / 3K / clutch moment
A demo whose folder already has the videos is skipped, so the batch can be stopped and restarted.
Progress is written to videos/status.json for the "Navbat" page.

    python studio\\batch.py            all demos
    python studio\\batch.py --watch    keep running and pick up new demos
"""
import argparse
import datetime
import json
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402

VIDEOS = core.ROOT / "videos"
LOG = VIDEOS / "batch_log.txt"
STATUS = VIDEOS / "status.json"
STATE = {"running": True, "updated": 0, "matches": [], "current": None, "started": time.time()}
PIPELINE = False
LOCK = threading.Lock()
import queue  # noqa: E402
RENDER_Q = queue.Queue()


STATUS_LOCK = threading.Lock()


def save_status():
    # two workers may save at the same moment; on Windows a concurrent replace fails
    with STATUS_LOCK:
        STATE["updated"] = time.time()
        tmp = STATUS.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(STATE, ensure_ascii=False), encoding="utf-8")
        for _ in range(5):
            try:
                tmp.replace(STATUS)
                return
            except PermissionError:  # the page may be reading the file right now
                time.sleep(0.2)


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    VIDEOS.mkdir(exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def faceit_dates():
    f = core.CACHE / "faceit_matches.json"
    if not f.exists():
        return {}
    return {m["match_id"]: m.get("started_at") for m in json.loads(f.read_text(encoding="utf-8"))}


def hl_title(h):
    return f"R{h['round']:02d} {' '.join(h['tags'])}"


def step(m, key, state=None, detail=None, progress=None):
    for s in m["steps"]:
        if s["key"] == key:
            if state:
                s["state"] = state
            if detail is not None:
                s["detail"] = detail
            if progress is not None:
                s["progress"] = progress
    done = sum(1 for s in m["steps"] if s["state"] in ("done", "skipped"))
    m["progress"] = int(100 * done / max(1, len(m["steps"])))
    save_status()


def recording_logger(m):
    """Turn core's recording messages into step updates."""
    cur = {"key": "rec_kills"}

    def f(msg):
        log("   " + msg)
        if "[killar]" in msg:
            cur["key"] = "rec_kills"
            step(m, "rec_kills", "running", msg.split(": ", 1)[-1], 0)
        elif "[pov]" in msg:
            step(m, "rec_kills", "done")
            cur["key"] = "rec_pov"
            step(m, "rec_pov", "running", msg.split(": ", 1)[-1], 0)
        elif "Sakramasdan" in msg or "Skinlarsiz" in msg:
            step(m, cur["key"], "running", msg)

    def prog(done, total):
        step(m, cur["key"], detail=f"{done} / {total} bo'lak yozildi", progress=int(100 * done / max(1, total)))
    core.REC_PROGRESS = prog
    return f


def run(req, m, key):
    """Render one video, reporting its progress into step `key`.
    The match is already recorded (cache), so this normally does not need CS2; if a part is
    missing, core.record() itself waits for the game to be free."""
    if not PIPELINE:
        while core.cs2_running():
            time.sleep(15)
    job = {"id": time.strftime("%Y%m%d_%H%M%S"), "state": "running", "log": [], "progress": 0,
           "output": None, "error": None}
    step(m, key, "running", "boshlanmoqda")
    th = threading.Thread(target=core.run_job, args=(job, req), daemon=True)
    th.start()
    seen = 0
    while th.is_alive():
        time.sleep(2)
        for l in job["log"][seen:]:
            log("   " + l[9:])
        seen = len(job["log"])
        last = job["log"][-1][9:] if job["log"] else ""
        step(m, key, detail=last, progress=job["progress"])
    for l in job["log"][seen:]:
        log("   " + l[9:])
    if job["state"] != "done":
        log(f"   XATO: {job['error']}")
        step(m, key, "failed", job["error"])
        return None
    step(m, key, "done", job["output"], 100)
    return job["output"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="part of a demo name or map to limit the batch")
    ap.add_argument("--watch", action="store_true", help="keep running and pick up new demos")
    ap.add_argument("--pipeline", action="store_true", help="record the next match while the last one renders")
    args = ap.parse_args()
    global PIPELINE
    PIPELINE = args.pipeline or (VIDEOS / "PIPELINE").exists()
    if PIPELINE:
        threading.Thread(target=render_worker, daemon=True).start()
    try:
        while True:
            try:
                one_pass(args)
            except Exception:  # noqa: BLE001 - never die silently
                log("XATO (batch):\n" + traceback.format_exc())
            if not args.watch or (VIDEOS / "STOP").exists():
                break
            STATE["current"] = None
            save_status()
            time.sleep(60)
    finally:
        STATE["running"] = False
        save_status()


def plan(a, me, folder, mapname):
    """Which videos this match still needs."""
    kills = [k["id"] for k in a["kills"] if k["attacker_steamid"] == me and not k["teamkill"]]
    hls = [h for h in a["highlights"] if h["steamid"] == me]
    need_kills = bool(kills) and not list((folder / "kills").glob("*.mp4"))
    todo_hls = [h for h in hls if not (folder / "highlights" / f"{core.safe_name(hl_title(h))}.mp4").exists()]
    return kills, hls, need_kills, todo_hls


def one_pass(args):
    st = core.load_settings()
    me = st["my_steamid"]
    dates = faceit_dates()
    demos = [d for d in core.list_demos()
             if not args.only or args.only.lower() in (d["name"] + (d.get("map") or "")).lower()]
    done_file = VIDEOS / "done.json"
    done = set(json.loads(done_file.read_text(encoding="utf-8-sig"))) if done_file.exists() else set()
    failed_file = VIDEOS / "failed.json"
    failed = set(json.loads(failed_file.read_text(encoding="utf-8-sig"))) if failed_file.exists() else set()
    demos.sort(key=lambda d: dates.get(d.get("faceit_id")) or d.get("date") or d["mtime"], reverse=True)

    # status list: every demo, with what is already there
    STATE["matches"] = []
    work = []
    for d in demos:
        if not d.get("analyzed") or d.get("error") or not d.get("me_in"):
            continue
        when = dates.get(d.get("faceit_id")) or d.get("date") or d["mtime"]
        day = datetime.datetime.fromtimestamp(when).strftime("%Y-%m-%d %H-%M")
        mapname = (d.get("map") or "").replace("de_", "").title()
        folder = VIDEOS / f"{day} {mapname} {d['score_me']}-{d['score_op']}"
        m = {"name": folder.name, "demo": d["name"], "map": mapname, "score": f"{d['score_me']}:{d['score_op']}",
             "date": day, "kills": d.get("kills"), "state": "pending", "progress": 0, "steps": []}
        if d["name"] in done:
            m.update(state="done", progress=100)
        elif d["name"] in failed:
            m.update(state="failed", note="CS2 bu demoni o'ynay olmadi (eski versiya)")
        else:
            work.append((d, m, folder, mapname))
        STATE["matches"].append(m)
    save_status()
    if work:
        log(f"Batch: {len(work)} ta yangi demo")

    for d, m, folder, mapname in work:
        try:
            a = core.analyze(d["path"])
        except Exception as e:  # noqa: BLE001
            log(f"{d['name']}: o'qib bo'lmadi ({e})")
            m.update(state="failed", note=str(e))
            continue
        kills, hls, need_kills, todo_hls = plan(a, me, folder, mapname)
        m["steps"] = [
            {"key": "rec_kills", "label": "Killar yozilmoqda", "state": "pending"},
            {"key": "rec_pov", "label": "Dushman nigohi yozilmoqda", "state": "pending"},
            {"key": "kills", "label": f"Barcha killar montaji ({len(kills)} kill)",
             "state": "pending" if need_kills else "skipped"},
        ] + [{"key": "hl_" + h["id"], "label": f"Lahza: {hl_title(h)}",
              "state": "pending" if h in todo_hls else "skipped"} for h in hls]
        if st.get("enemy_pov", "off") == "off":
            m["steps"][1]["state"] = "skipped"
        m["state"] = "running"
        t0 = time.time()
        STATE["current"] = m["name"]
        step(m, "rec_kills")
        log(f"== {folder.name}: {len(kills)} kill, {len(hls)} lahza")

        st = core.load_settings()
        seg_lists = []
        if need_kills:
            seg_lists.append(core.add_enemy_pov(a, core.build_segments(a, "kills", kills, me),
                                                st.get("enemy_pov", "off")))
        for h in todo_hls:
            seg_lists.append(core.add_enemy_pov(a, core.build_segments(a, "highlights", [h["id"]], me,
                                                                        keep_gaps=not st.get("cut_gaps", True)),
                                                 st.get("enemy_pov", "off")))
        if seg_lists:
            pdir = core.REC_DIR / ("prefetch_" + time.strftime("%Y%m%d_%H%M%S"))
            pdir.mkdir(parents=True, exist_ok=True)
            while core.cs2_running():
                time.sleep(15)
            try:
                core.prefetch(a["demo"], seg_lists, st, pdir, recording_logger(m))
            except Exception as e:  # noqa: BLE001
                log(f"   XATO (umumiy yozuv): {e}")
            core.REC_PROGRESS = None
        for k in ("rec_kills", "rec_pov"):
            s = next(x for x in m["steps"] if x["key"] == k)
            if s["state"] in ("pending", "running"):
                step(m, k, "done")

        m["t_rec"] = round(time.time() - t0)
        ctx = dict(d=d, m=m, a=a, folder=folder, mapname=mapname, kills=kills, need_kills=need_kills,
                   todo_hls=todo_hls, me=me, done=done, failed=failed, done_file=done_file, failed_file=failed_file)
        if PIPELINE:
            # worker 2 cuts and encodes this match while worker 1 (this loop) records the next one in CS2
            RENDER_Q.put(ctx)
        else:
            render_match(ctx)
    if PIPELINE:
        RENDER_Q.join()
    if work:
        log("Hozircha hammasi tayyor.")


def render_match(c):
    m, a, folder, mapname, me = c["m"], c["a"], c["folder"], c["mapname"], c["me"]
    t0 = time.time()
    ok = True
    if c["need_kills"]:
        ok &= run({"demo": a["demo"], "mode": "kills", "items": c["kills"], "steamid": me,
                   "title": f"{mapname} - {core.tr('all_kills')} ({len(c['kills'])})", "settings": {}, "effects": {},
                   "out_dir": str(folder / "kills")}, m, "kills") is not None
    for h in c["todo_hls"]:
        ok &= run({"demo": a["demo"], "mode": "highlights", "items": [h["id"]], "steamid": me,
                   "title": hl_title(h), "settings": {}, "effects": {}, "out_dir": str(folder / "highlights")},
                  m, "hl_" + h["id"]) is not None
    m["t_render"] = round(time.time() - t0)
    log(f"   vaqt: yozish {m.get('t_rec', 0) // 60}:{m.get('t_rec', 0) % 60:02d}, "
        f"montaj {m['t_render'] // 60}:{m['t_render'] % 60:02d} ({'2 worker' if PIPELINE else '1 worker'})")
    with LOCK:
        if not ok:
            log(f"   {folder.name}: CS2 bu demoni o'ynay olmadi, o'tkazib yuborildi")
            c["failed"].add(c["d"]["name"])
            c["failed_file"].write_text(json.dumps(sorted(c["failed"])), encoding="utf-8")
            m.update(state="failed", note="CS2 bu demoni o'ynay olmadi (eski versiya)", progress=0, steps=[])
            save_status()
            return
        c["done"].add(c["d"]["name"])
        c["done_file"].write_text(json.dumps(sorted(c["done"])), encoding="utf-8")
        m.update(state="done", progress=100)
        save_status()
        log(f"   tayyor: {folder}")


def render_worker():
    while True:
        c = RENDER_Q.get()
        try:
            render_match(c)
        except Exception:  # noqa: BLE001
            log("XATO (montaj):\n" + traceback.format_exc())
        finally:
            RENDER_Q.task_done()


if __name__ == "__main__":
    main()
