"""Telegram bot: sends every finished highlight / montage video to the owner and takes simple commands.

Settings in telegram.json at the project root (gitignored). Two ways to use it:
  * Without a bot (simplest): only your own account. Run Telegram_login.bat once; it asks for api_id /
    api_hash (my.telegram.org), logs in and lets you pick the group (and topic) the videos go to:
        {"api_id": 123, "api_hash": "...", "target_chat": -100..., "target_topic": 274}
    Videos are uploaded in full quality (up to 2 GB). There are no chat commands in this mode.
  * With a bot as well: add {"token": "<BotFather token>", "owner_id": <your Telegram user id>}.
    Then /hammasi /holat /videolar /yubor work, and without a logged-in account the bot itself sends
    videos (squeezed to its 50 MB limit). Only the owner can use the bot.

How it works
  * Every video that batch.py (videos\\<match>\\kills|highlights) or the Studio page (output\\) finishes
    is sent automatically, oldest first, with a caption.
  * Telegram bots may upload at most 50 MB per file. A video that is bigger is re-encoded with NVENC to
    the best quality that fits (1440p/1080p, 60 FPS); a long montage is split into parts that keep
    a high bitrate instead of being squeezed into one blurry file.
  * New demos are picked up from csdemo\\demos and Downloads (the Studio server analyses them and
    batch.py --watch records them), so "put 10 demos in the folder, write /hammasi" is all it takes.

    pythonw studio\\telegram_bot.py
"""
import asyncio
import json
import math
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402

ROOT = core.ROOT
CFG_FILE = ROOT / "telegram.json"
VIDEOS = ROOT / "videos"
SENT_FILE = VIDEOS / "telegram_sent.json"
LOG = VIDEOS / "telegram_log.txt"
WORK = core.CACHE / "telegram"
WORK.mkdir(parents=True, exist_ok=True)
LIMIT = 49 * 1000 * 1000          # Telegram's 50 MB, with a margin
TARGET = 46 * 1024 * 1024 * 8     # bits we aim for when re-encoding
AUDIO_K = 160
MIN_SINGLE_K = 6000               # below this video bitrate a montage is split into parts instead
PART_K = 9000
NO_WINDOW = 0x08000000

CFG = json.loads(CFG_FILE.read_text(encoding="utf-8"))
BOT = bool(CFG.get("token"))  # False: account-only mode, no bot commands
API = f"https://api.telegram.org/bot{CFG['token']}/" if BOT else ""
OWNER = int(CFG.get("owner_id") or 0)
SENT_LOCK = threading.Lock()
WAKE = threading.Event()


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    try:
        print(line, flush=True)
    except Exception:  # noqa: BLE001 - pythonw / cp1252 console
        pass
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ----------------------------------------------------------------------------- Telegram API
def call(method, http_timeout=70, **params):
    data = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
                                   for k, v in params.items() if v is not None}).encode()
    with urllib.request.urlopen(API + method, data=data, timeout=http_timeout) as r:
        res = json.loads(r.read().decode())
    if not res.get("ok"):
        raise RuntimeError(f"{method}: {res}")
    return res["result"]


def upload(method, field, path, **params):
    """multipart/form-data POST with one file (files are < 50 MB, so in memory is fine)."""
    b = uuid.uuid4().hex
    body = bytearray()
    for k, v in params.items():
        if v is None:
            continue
        body += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    name = Path(path).name.encode("ascii", "replace").decode()
    body += (f"--{b}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"\r\n"
             f"Content-Type: video/mp4\r\n\r\n").encode()
    body += Path(path).read_bytes() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(API + method, data=bytes(body),
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=900) as r:
        res = json.loads(r.read().decode())
    if not res.get("ok"):
        raise RuntimeError(f"{method}: {res}")
    return res["result"]


def say(text, chat=None):
    if not BOT:  # account-only mode: nobody to answer, the log is enough
        log(text)
        return
    for i in range(0, len(text), 4000) or [0]:
        call("sendMessage", chat_id=chat or OWNER, text=text[i:i + 4000], disable_web_page_preview=True)


# ----------------------------------------------------------------------------- videos
def probe(path):
    out = subprocess.run([core.ffmpeg_bin("ffprobe"), "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, creationflags=NO_WINDOW)
    j = json.loads(out.stdout or "{}")
    s = (j.get("streams") or [{}])[0]
    return float(j.get("format", {}).get("duration") or 0), int(s.get("width") or 0), int(s.get("height") or 0)


def encode(src, out, kbps, height, start=None, length=None):
    cmd = [core.ffmpeg_bin(), "-y", "-v", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(src)]
    if length is not None:
        cmd += ["-t", f"{length:.3f}"]
    cmd += ["-vf", f"scale=-2:{height}:flags=lanczos,fps=60",
            "-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-multipass", "fullres",
            "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.25)}k", "-bufsize", f"{kbps * 2}k",
            "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", f"{AUDIO_K}k", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True, creationflags=NO_WINDOW)


def prepare(src):
    """Files to upload for `src`: itself if small enough, else one re-encode or several parts."""
    size = src.stat().st_size
    if size <= LIMIT:
        return [src], 1
    dur, w, h = probe(src)
    if dur <= 0:
        raise RuntimeError("videoning davomiyligi o'qilmadi")
    v_k = int(TARGET / dur / 1000) - AUDIO_K
    if v_k >= MIN_SINGLE_K:
        plan = [(None, None, min(v_k, 40000), 1440 if v_k >= 12000 and h >= 1440 else min(h, 1080))]
    else:
        part_len = TARGET / ((PART_K + AUDIO_K) * 1000)
        n = math.ceil(dur / part_len)
        part_len = dur / n
        plan = [(i * part_len, part_len, PART_K, min(h, 1080)) for i in range(n)]
    outs = []
    for i, (start, length, kbps, height) in enumerate(plan, 1):
        out = WORK / f"{src.stem[:60]}_{i}.mp4"
        for _ in range(3):
            encode(src, out, kbps, height, start, length)
            if out.stat().st_size <= LIMIT:
                break
            kbps = int(kbps * 0.85)  # VBR overshot: a bit lower and again
        outs.append(out)
    return outs, len(plan)


def caption_for(path):
    meta = {}
    side = path.with_suffix(".json")
    if side.exists():
        try:
            meta = json.loads(side.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    title = meta.get("title") or path.stem
    mapname = meta.get("map", "").replace("de_", "").title()
    score = meta.get("score", "")
    when = time.strftime("%d.%m.%Y, %H:%M", time.localtime(meta.get("created") or path.stat().st_mtime))
    if path.parent.parent.parent == VIDEOS:       # videos\<YYYY-MM-DD HH-MM Map A-B>\kills|highlights\x.mp4
        m = re.match(r"(\d{4})-(\d\d)-(\d\d) (\d\d)-(\d\d) (.+?) (\d+)-(\d+)$", path.parent.parent.name)
        if m:
            y, mo, d, hh, mm, mapname, a, b = m.groups()
            when, score = f"{d}.{mo}.{y}, {hh}:{mm}", f"{a}:{b}"
    lines = [f"🎬 {title}", f"📅 Match: {when}"]
    if mapname or score:
        res = ""
        if re.fullmatch(r"\d+:\d+", score or ""):
            a, b = map(int, score.split(":"))
            res = " · G'alaba" if a > b else " · Mag'lubiyat" if a < b else " · Durang"
        lines.append(f"🗺 {mapname} · {score}{res}")
    if meta.get("player"):
        lines.append(f"👤 {meta['player']}")
    if meta.get("rounds") and meta.get("mode") != "kills":
        lines.append("🔁 Raund: " + ", ".join(str(r) for r in meta["rounds"]))
    if meta.get("duration"):
        lines.append(f"⏱ {int(meta['duration']) // 60}:{int(meta['duration']) % 60:02d}")
    tags = " ".join(dict.fromkeys("#" + re.sub(r"\W", "", t) for t in meta.get("tags", []) + [mapname]
                                  if re.sub(r"\W", "", t)))
    if tags:
        lines.append(tags)
    return "\n".join(lines)


def finished_videos():
    """Finished videos, oldest first. A video counts once its .json sidecar exists (written last)."""
    found = list(VIDEOS.glob("*/kills/*.mp4")) + list(VIDEOS.glob("*/highlights/*.mp4")) + \
        [f for f in core.OUT_DIR.glob("*.mp4") if not f.stem.endswith("_nomusic")]
    now = time.time()
    ok = [f for f in found if f.with_suffix(".json").exists() and now - f.stat().st_mtime > 20]
    return sorted(ok, key=lambda f: f.stat().st_mtime)


def load_sent():
    if SENT_FILE.exists():
        return json.loads(SENT_FILE.read_text(encoding="utf-8"))
    # first start: videos that already exist count as seen; only new ones are sent
    base = time.time()
    sent = {"files": {str(f): {"old": True} for f in finished_videos() if f.stat().st_mtime < base}}
    save_sent(sent)
    return sent


def save_sent(sent):
    tmp = SENT_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(sent, ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(SENT_FILE)


SESSION = core.CACHE / "tg_user"
USER = {"client": None}


def user_client():
    """The owner's own Telegram account (after tg_login.py), which may upload up to 2 GB per file."""
    if not CFG.get("api_id") or not SESSION.with_suffix(".session").exists():
        return None
    if USER["client"] is None:
        import asyncio
        asyncio.set_event_loop(asyncio.new_event_loop())  # telethon.sync needs a loop in this thread
        from telethon.sync import TelegramClient
        c = TelegramClient(str(SESSION), int(CFG["api_id"]), CFG["api_hash"])
        c.connect()
        if not c.is_user_authorized():
            c.disconnect()
            return None
        USER["client"] = c
    return USER["client"]


async def fast_upload(client, path, progress=None, conns=4, per_conn=6):
    """Upload the file's parts over several connections at once (one connection tops out at ~3 MB/s;
    4 x 6 measured ~18 MB/s). Returns an InputFileBig to send."""
    import random
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    from telethon.tl.functions.upload import SaveBigFilePartRequest
    from telethon.tl.types import InputFileBig
    part = 512 * 1024
    size = path.stat().st_size
    total = (size + part - 1) // part
    fid = random.getrandbits(63)
    ss = StringSession.save(client.session)
    extra = []
    try:
        for _ in range(conns - 1):
            c = TelegramClient(StringSession(ss), int(CFG["api_id"]), CFG["api_hash"])
            await c.connect()
            extra.append(c)
        todo = list(range(total))
        done = [0]
        f = open(path, "rb")

        async def worker(c):
            while todo:
                i = todo.pop(0)
                f.seek(i * part)
                data = f.read(part)
                for a in range(5):
                    try:
                        await c(SaveBigFilePartRequest(fid, i, total, data))
                        break
                    except Exception:  # noqa: BLE001
                        if a == 4:
                            raise
                        await asyncio.sleep(3 * (a + 1))
                done[0] += 1
                if progress:
                    progress(done[0], total)
        with f:
            await asyncio.gather(*(worker(c) for c in [client] + extra for _ in range(per_conn)))
    finally:
        for c in extra:
            await c.disconnect()
    return InputFileBig(fid, total, path.name)


def send_full(path, client):
    """Original file, no re-encode, to the owner's Saved Messages."""
    from telethon.tl.types import DocumentAttributeVideo
    dur, w, h = probe(path)
    last = {"p": -1}

    def progress(done, total):
        p = int(10 * done / max(1, total))
        if p != last["p"]:
            last["p"] = p
            STATE["upload"] = f"{path.name}: {p * 10}%"
    # target_chat / target_topic in telegram.json: a forum group topic; otherwise Saved Messages
    target = CFG.get("target_chat") or "me"
    if target != "me":
        try:
            target = client.get_input_entity(target)
        except Exception:  # noqa: BLE001 - not in the session cache yet: load the dialogs once
            client.get_dialogs()
            target = client.get_input_entity(CFG["target_chat"])
    t0 = time.time()
    try:
        uploaded = client.loop.run_until_complete(fast_upload(client, path, progress))
    except Exception as e:  # noqa: BLE001 - fall back to Telethon's own (single connection) upload
        log(f"tez yuklash ishlamadi ({e}), oddiy usulda")
        uploaded = str(path)
    log(f"yuklandi: {path.stat().st_size / 1e6:.0f} MB, {time.time() - t0:.0f} s")
    thumb = WORK / "thumb.jpg"
    subprocess.run([core.ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{min(3.0, dur / 3):.2f}", "-i", str(path),
                    "-frames:v", "1", "-vf", "scale=320:-2", str(thumb)], creationflags=NO_WINDOW)
    client.send_file(target, uploaded, caption=caption_for(path), supports_streaming=True,
                     reply_to=CFG.get("target_topic"), mime_type="video/mp4",
                     thumb=str(thumb) if thumb.exists() else None,
                     attributes=[DocumentAttributeVideo(duration=int(dur), w=w, h=h, supports_streaming=True)],
                     progress_callback=progress, part_size_kb=512)
    STATE["upload"] = None
    log(f"yuborildi (to'liq sifat, akkaunt orqali): {path}")


STATE = {"upload": None}


def send_video(path, chat=None):
    if chat is None or chat == OWNER:
        try:
            client = user_client()
        except Exception as e:  # noqa: BLE001
            log(f"akkaunt orqali ulanib bo'lmadi: {e}")
            client = None
        if client is not None:
            for attempt in range(3):
                try:
                    send_full(path, client)
                    return "user"
                except Exception as e:  # noqa: BLE001
                    log(f"akkaunt orqali yuborish xatosi ({e}), qayta urinish")
                    time.sleep(20 * (attempt + 1))
            if not BOT:
                raise RuntimeError("akkaunt orqali yuborib bo'lmadi")
            log("akkaunt orqali yuborilmadi, bot orqali (siqib) yuboriladi")
        elif not BOT:
            raise RuntimeError("Telegram akkaunti ulanmagan: Telegram_login.bat ni ishga tushiring")
    parts, n = prepare(path)
    cap = caption_for(path)
    for i, p in enumerate(parts, 1):
        dur, w, h = probe(p)
        c = cap + (f"\n(qism {i}/{n})" if n > 1 else "")
        for attempt in range(4):
            try:
                upload("sendVideo", "video", p, chat_id=chat or OWNER, caption=c, duration=int(dur),
                       width=w, height=h, supports_streaming="true")
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 3:
                    raise
                log(f"yuborish xatosi ({e}), qayta urinish")
                time.sleep(15 * (attempt + 1))
        if p != path:
            p.unlink(missing_ok=True)
    log(f"yuborildi: {path} ({n} qism)")
    return "bot"


def sender():
    while True:
        try:
            with SENT_LOCK:
                sent = load_sent()
                try:
                    has_user = user_client() is not None
                except Exception:  # noqa: BLE001
                    has_user = False
                if has_user:  # account was just connected: send the squeezed ones again in full quality
                    again = [k for k, v in sent["files"].items() if v.get("via") == "bot"]
                    for k in again:
                        sent["files"].pop(k)
                    if again:
                        save_sent(sent)
                        log(f"{len(again)} ta video to'liq sifatda qayta yuboriladi")
            if not BOT and not has_user:  # account-only mode, not logged in yet: wait, mark nothing as failed
                WAKE.wait(60)
                WAKE.clear()
                continue
            for f in finished_videos():
                if str(f) in sent["files"]:
                    continue
                try:
                    rec = {"sent": time.time(), "via": send_video(f)}
                except Exception as e:  # noqa: BLE001
                    log(f"XATO {f}: {e}")
                    rec = {"error": str(e)[:300], "at": time.time()}
                    try:
                        say(f"⚠️ Videoni yuborib bo'lmadi: {f.name}\n{str(e)[:300]}")
                    except Exception:  # noqa: BLE001
                        pass
                with SENT_LOCK:
                    sent = load_sent()
                    sent["files"][str(f)] = rec
                    save_sent(sent)
        except Exception:  # noqa: BLE001
            log("XATO (sender):\n" + traceback.format_exc())
        WAKE.wait(30)
        WAKE.clear()


# ----------------------------------------------------------------------------- status / commands
def batch_status():
    f = VIDEOS / "status.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"matches": []}


def new_demos():
    done_f, failed_f = VIDEOS / "done.json", VIDEOS / "failed.json"
    done = set(json.loads(done_f.read_text(encoding="utf-8-sig"))) if done_f.exists() else set()
    failed = set(json.loads(failed_f.read_text(encoding="utf-8-sig"))) if failed_f.exists() else set()
    ds = core.list_demos()
    waiting = [d for d in ds if d["name"] not in done and d["name"] not in failed
               and (not d.get("analyzed") or (d.get("me_in") and not d.get("error")))]
    return waiting, [d for d in ds if not d.get("analyzed")]


def holat():
    st = batch_status()
    ms = st.get("matches", [])
    run = [m for m in ms if m.get("state") == "running"]
    pend = [m for m in ms if m.get("state") == "pending"]
    waiting, unanalysed = new_demos()
    lines = []
    for m in run:
        cur = next((s for s in m.get("steps", []) if s.get("state") == "running"), None)
        lines.append(f"▶️ {m['name']}: {m.get('progress', 0)}%" + (f"\n   {cur['label']}: {cur.get('detail', '')}" if cur else ""))
    if pend:
        lines.append("⏳ Navbatda: " + ", ".join(m["name"] for m in pend))
    if unanalysed:
        lines.append(f"🔎 {len(unanalysed)} ta demo hali o'qilmoqda")
    if not run and not pend and not waiting:
        lines.append("✅ Navbat bo'sh, hamma demolardan video tayyor.")
    sent = load_sent()["files"]
    left = [f for f in finished_videos() if str(f) not in sent]
    if left:
        lines.append(f"📤 Telegramga yuborilishi kerak: {len(left)} ta video")
    if STATE.get("upload"):
        lines.append(f"⬆️ Yuklanmoqda: {STATE['upload']}")
    lines.append("Sifat: " + ("to'liq (akkauntingiz orqali, cs demo mavzusiga)" if CFG.get("api_id") and
                              SESSION.with_suffix(".session").exists() else "bot orqali, 50 MB gacha siqilgan"))
    return "\n".join(lines)


def match_folders():
    return sorted((p for p in VIDEOS.iterdir() if p.is_dir() and ((p / "kills").exists() or (p / "highlights").exists())),
                  key=lambda p: p.name, reverse=True)


HELP = """Salom! Men CS2 demolaringizdan video yasab, shu yerga yuboraman.

Qanday ishlatiladi:
1. Faceit'dan demolarni yuklab oling (csdemo\\demos yoki Downloads papkasiga).
2. Menga /hammasi deb yozing (yoki "barcha videolarni olib ber").
3. Har bir match uchun barcha killar montaji va har bir 3K/4K/Ace/clutch lahzasi alohida video bo'lib keladi.

Buyruqlar:
/hammasi - yangi demolardan video yasashni boshlash
/holat - hozir nima bo'layapti
/videolar - tayyor matchlar ro'yxati
/yubor N - N-raqamli match videolarini qayta yuborish
/yordam - shu xabar

Akkauntingiz ulangan bo'lsa (Telegram_login.bat), videolar to'liq sifatda Saved Messages'ga keladi.
Aks holda bot Telegram chegarasi (50 MB) uchun siqib yuboradi; uzun montaj qismlarga bo'linadi."""


def handle(msg):
    chat = msg["chat"]["id"]
    text = (msg.get("text") or msg.get("caption") or "").strip()
    low = text.lower()
    if msg.get("document"):
        doc = msg["document"]
        name = doc.get("file_name") or "demo.dem"
        if not core.is_demo(Path(name)) and not name.endswith(core.PACKED):
            return say("Bu demo fayl emas (.dem yoki .dem.zst kerak).", chat)
        if doc.get("file_size", 0) > 20 * 1000 * 1000:
            return say("Telegram botlarga 20 MB dan katta fayl yuklab berolmaydi. Demoni kompyuterdagi "
                       "csdemo\\demos yoki Downloads papkasiga yuklab, /hammasi deb yozing.", chat)
        f = call("getFile", file_id=doc["file_id"])
        urllib.request.urlretrieve(f"https://api.telegram.org/file/bot{CFG['token']}/{f['file_path']}",
                                   core.DEMO_DIR / Path(name).name)
        return say(f"✅ {name} demos papkasiga saqlandi. U o'qilgach video yasash o'zi boshlanadi.", chat)
    if low in ("/start", "/yordam", "/help") or not low:
        return say(HELP, chat)
    if low.startswith("/holat") or "holat" in low:
        return say(holat(), chat)
    if low.startswith("/videolar"):
        fs = match_folders()[:20]
        if not fs:
            return say("Hali tayyor video yo'q.", chat)
        rows = [f"{i}. {p.name} ({len(list(p.glob('*/*.mp4')))} video)" for i, p in enumerate(fs, 1)]
        return say("Tayyor matchlar:\n" + "\n".join(rows) + "\n\nQayta yuborish: /yubor 1", chat)
    if low.startswith("/yubor"):
        m = re.search(r"\d+", low)
        fs = match_folders()[:20]
        if not m or not (1 <= int(m.group()) <= len(fs)):
            return say("Raqamni /videolar ro'yxatidan yozing, masalan: /yubor 1", chat)
        p = fs[int(m.group()) - 1]
        vids = sorted(p.glob("kills/*.mp4")) + sorted(p.glob("highlights/*.mp4"))
        with SENT_LOCK:  # the sender thread sends them again (it owns the account connection)
            sent = load_sent()
            for v in vids:
                sent["files"].pop(str(v), None)
            save_sent(sent)
        WAKE.set()
        return say(f"{p.name}: {len(vids)} ta video qayta yuborilmoqda...", chat)
    if low.startswith("/hammasi") or any(w in low for w in ("hammasi", "barcha", "olib ber", "video")):
        waiting, unanalysed = new_demos()
        if not waiting:
            return say("Yangi demo topilmadi. Demolarni csdemo\\demos yoki Downloads papkasiga yuklab, "
                       "qayta yozing.\n\n" + holat(), chat)
        (VIDEOS / "STOP").unlink(missing_ok=True)
        ensure_batch()
        say(f"👍 {len(waiting)} ta demo navbatda" + (f" ({len(unanalysed)} tasi hali o'qilmoqda)" if unanalysed else "")
            + ". Har bir match uchun barcha killar montaji va highlightlar tayyor bo'lishi bilan shu yerga keladi. "
              "Bu vaqtda kompyuterda CS2'ni ochmang.", chat)
        return None
    return say("Tushunmadim. /yordam", chat)


def ensure_batch():
    """batch.py --watch normally runs under the watchdog; start it if neither is alive."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name like 'python%.exe'\" | "
                          "Where-Object CommandLine -match 'batch.py|watchdog.py' | Measure-Object | % Count"],
                         capture_output=True, text=True, creationflags=NO_WINDOW)
    if out.stdout.strip() in ("", "0"):
        subprocess.Popen([sys.executable, str(ROOT / "studio" / "watchdog.py")], cwd=str(ROOT),
                         creationflags=NO_WINDOW)


def poll():
    offset = None
    while True:
        try:
            ups = call("getUpdates", http_timeout=70, offset=offset, timeout=50,
                       allowed_updates=["message"])
        except Exception as e:  # noqa: BLE001
            log(f"getUpdates xatosi: {e}")
            time.sleep(10)
            continue
        for u in ups:
            offset = u["update_id"] + 1
            msg = u.get("message")
            if not msg:
                continue
            if msg.get("from", {}).get("id") != OWNER or msg["chat"]["id"] != OWNER:
                log(f"begona foydalanuvchi e'tiborsiz qoldirildi: {msg.get('from', {}).get('id')}")
                continue
            try:
                handle(msg)
            except Exception as e:  # noqa: BLE001
                log("XATO (buyruq):\n" + traceback.format_exc())
                try:
                    say(f"⚠️ Xato: {str(e)[:300]}")
                except Exception:  # noqa: BLE001
                    pass


def main():
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", 8767))  # one bot at a time
    except OSError:
        print("bot allaqachon ishlayapti")
        return
    if not BOT:
        log("akkaunt rejimi (botsiz): tayyor videolar guruhga yuboriladi")
        sender()
        return
    call("setMyCommands", commands=[
        {"command": "hammasi", "description": "Yangi demolardan barcha videolarni yasash"},
        {"command": "holat", "description": "Hozir nima bo'layapti"},
        {"command": "videolar", "description": "Tayyor matchlar"},
        {"command": "yubor", "description": "Match videolarini qayta yuborish: /yubor 1"},
        {"command": "yordam", "description": "Yordam"}])
    log("bot ishga tushdi")
    threading.Thread(target=sender, daemon=True).start()
    poll()


if __name__ == "__main__":
    main()
