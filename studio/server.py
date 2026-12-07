"""Local settings page for csdemo studio.

    python studio\\server.py        -> http://localhost:8765
"""
import json
import mimetypes
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import faceit  # noqa: E402

FACEIT_DL = {}

PORT = 8765
WEB = Path(__file__).resolve().parent / "web"
ANALYZE_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        if not path.exists() or not path.is_file():
            return self.send_error(404)
        size = path.stat().st_size
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else 0
            end = int(b) if b else size - 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        if ctype.startswith("text/html"):
            self.send_header("Cache-Control", "no-store")  # always serve the newest page
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
                left -= len(chunk)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        url = urlparse(self.path)
        p = unquote(url.path)
        try:
            if p == "/":
                return self.send_file(WEB / "index.html")
            if p.startswith("/static/"):
                return self.send_file(WEB / p[len("/static/"):])
            if p == "/api/demos":
                return self.send_json({"demos": core.list_demos(), "busy": core._ANALYZER["busy"],
                                       "folders": [str(f) for f in core.demo_folders() if f.exists()]})
            if p == "/api/faceit":
                return self.send_json({"has_key": faceit.key() is not None, "matches": faceit.cached(),
                                       "downloads": FACEIT_DL})
            if p == "/api/batch":
                f = core.ROOT / "videos" / "status.json"
                data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"matches": [], "running": False}
                tail = []
                lf = core.ROOT / "videos" / "batch_log.txt"
                if lf.exists():
                    tail = lf.read_text(encoding="utf-8", errors="ignore").splitlines()[-12:]
                data["log"] = tail
                data["cs2"] = core.cs2_running()
                return self.send_json(data)
            if p == "/api/clips":
                return self.send_json(core.list_clips())
            if p == "/api/skins":
                st = core.load_settings()
                return self.send_json({**core.skins_status(), "loadout": core.read_loadout(st["my_steamid"])})
            if p == "/api/skins/catalog":
                return self.send_json(core.skin_catalog())
            if p.startswith("/media/preview/"):
                f = core.CACHE / "previews" / Path(p).name
                return self.send_file(f) if f.exists() else self.send_error(404)
            if p.startswith("/media/thumb/"):
                t = core.thumb(Path(p).name)
                return self.send_file(t) if t else self.send_error(404)
            if p == "/api/options":
                return self.send_json({
                    "settings": core.load_settings(),
                    "music": sorted(f.name for f in core.MUSIC_DIR.iterdir()
                                    if f.suffix.lower() in (".mp3", ".wav", ".ogg", ".m4a", ".flac")),
                    "logos": sorted(f.name for f in core.BRAND_DIR.iterdir()
                                    if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")),
                    "smoke": {k: v for k, v in core.SMOKE_PRESETS.items()},
                    "sky": {k: v for k, v in core.SKY_PRESETS.items()},
                    "outputs": sorted((f.name for f in core.OUT_DIR.glob("*.mp4")), reverse=True)[:30],
                })
            if p == "/api/templates":
                import montage
                return self.send_json(montage.overview())
            if p.startswith("/api/template/"):
                import montage
                return self.send_json(montage.detail(p.split("/")[-1]))
            if p == "/api/jobs":
                return self.send_json([{"id": j["id"], "title": j.get("title")} for j in core.JOBS.values()
                                       if j["state"] == "running"])
            if p.startswith("/api/job/"):
                job = core.JOBS.get(p.split("/")[-1])
                return self.send_json(job or {"error": "not found"}, 200 if job else 404)
            if p.startswith("/media/radar/"):
                import stats
                f = stats.radar_png(Path(p).stem)
                return self.send_file(f) if f else self.send_error(404)
            if p.startswith("/media/output/"):
                return self.send_file(core.OUT_DIR / Path(p).name)
            if p.startswith("/media/tplvideo/"):  # a template's sample video
                f = core.ROOT / "templates" / "csdemo" / Path(unquote(p)).name
                return self.send_file(f) if f.exists() else self.send_error(404)
            if p.startswith("/media/music/"):
                return self.send_file(core.MUSIC_DIR / Path(p).name)
            if p.startswith("/media/branding/"):
                return self.send_file(core.BRAND_DIR / Path(p).name)
            if p.startswith("/media/avatar/"):
                sid = Path(p).name
                av = core.steam_avatar(sid) if sid.isdigit() else None
                return self.send_file(av) if av else self.send_error(404)
            if p == "/api/card-preview":
                from urllib.parse import parse_qs
                qs = parse_qs(url.query)
                st = core.load_settings()
                out = core.CACHE / f"card_preview_{threading.get_ident()}.png"
                core.make_card({"name": qs.get("name", ["Player"])[0], "tags": qs.get("tag", ["Ace"])},
                               qs.get("sid", [st["my_steamid"]])[0], st, out)
                self.send_file(out)
                out.unlink(missing_ok=True)
                return None
            return self.send_error(404)
        except Exception as e:  # noqa: BLE001
            return self.send_json({"error": str(e)}, 500)

    # ------------------------------------------------------------------ POST
    def do_POST(self):
        p = urlparse(self.path).path
        try:
            if p.startswith("/api/template/"):
                import montage
                return self.send_json(montage.update(p.split("/")[-1], json.loads(self.body() or b"{}")))
            if p == "/api/analyze":
                req = json.loads(self.body())
                with ANALYZE_LOCK:
                    return self.send_json(core.analyze(req["path"], force=req.get("force", False)))
            if p in ("/api/stats", "/api/replay"):
                import stats
                req = json.loads(self.body())
                with ANALYZE_LOCK:
                    core.analyze(req["path"])
                if p == "/api/stats":
                    return self.send_json(stats.stats(req["path"], force=req.get("force", False)))
                return self.send_json(stats.replay(req["path"], int(req["round"])))
            if p == "/api/settings":
                return self.send_json(core.save_settings(json.loads(self.body())))
            if p == "/api/job":
                return self.send_json(core.start_job(json.loads(self.body())))
            if p == "/api/faceit/sync":
                st = core.load_settings()
                return self.send_json({"matches": faceit.sync(st.get("faceit_nick") or core.CFG["faceit_nick"])})
            if p == "/api/faceit/download":
                mid = json.loads(self.body())["match_id"]
                m = next((x for x in faceit.cached() if x["match_id"] == mid), None)
                if not m or not m.get("demo_url"):
                    return self.send_json({"error": "Bu match uchun demo havolasi yo'q"}, 400)
                FACEIT_DL[mid] = {"state": "running", "progress": 0, "error": None}

                def run():
                    try:
                        faceit.download(m["demo_url"], core.DEMO_DIR,
                                        lambda f: FACEIT_DL[mid].update(progress=int(f * 100)))
                        FACEIT_DL[mid]["state"] = "done"
                    except Exception as e:  # noqa: BLE001
                        FACEIT_DL[mid].update(state="error", error=str(e)[:300])
                threading.Thread(target=run, daemon=True).start()
                return self.send_json({"ok": True})
            if p == "/api/clips/delete":
                core.delete_clip(json.loads(self.body())["file"])
                return self.send_json({"ok": True})
            if p == "/api/skins/save":
                st = core.load_settings()
                core.write_loadout(st["my_steamid"], st.get("faceit_nick") or "me", json.loads(self.body())["items"])
                return self.send_json({"ok": True})
            if p == "/api/skins/launch":
                core.launch_skin_setup(json.loads(self.body())["demo"])
                return self.send_json({"ok": True})
            if p == "/api/upload/demo":
                name = Path(unquote(self.headers.get("X-Filename", "demo.dem"))).name
                if not core.is_demo(Path(name)) and not name.endswith(core.PACKED):
                    return self.send_json({"error": ".dem, .dem.zst yoki .dem.gz fayl kerak"}, 400)
                left = int(self.headers.get("Content-Length") or 0)
                with open(core.DEMO_DIR / name, "wb") as f:  # streamed: demos are hundreds of MB
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk:
                            break
                        f.write(chunk)
                        left -= len(chunk)
                return self.send_json({"ok": True, "name": name})
            if p in ("/api/upload/music", "/api/upload/logo"):
                name = Path(unquote(self.headers.get("X-Filename", "file"))).name
                folder = core.MUSIC_DIR if p.endswith("music") else core.BRAND_DIR
                (folder / name).write_bytes(self.body())
                return self.send_json({"ok": True, "name": name})
            return self.send_error(404)
        except Exception as e:  # noqa: BLE001
            return self.send_json({"error": str(e)}, 500)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    core.cleanup_packed()
    core.background_analyze()
    core.resume_jobs()
    url = f"http://localhost:{PORT}"
    print(f"csdemo studio: {url}  (to'xtatish uchun Ctrl+C)")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
