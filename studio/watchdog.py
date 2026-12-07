"""Night watchdog: keeps the batch (and the Studio page) running while nobody is at the PC.

Every 2 minutes:
  * batch.py not running            -> start it again (it skips what is already done)
  * no progress for 30 minutes      -> CS2 or ffmpeg is stuck: kill them and the batch, start again
  * the same demo restarted 3 times -> mark it failed so the queue moves on
  * Studio server not answering     -> start it again
It also keeps Windows from going to sleep while it runs.
Stop it with videos\\STOP (also stops the batch) or by closing its process.
"""
import ctypes
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VIDEOS = ROOT / "videos"
STATUS = VIDEOS / "status.json"
LOG = VIDEOS / "watchdog_log.txt"
PY = sys.executable
STUCK_AFTER = 30 * 60


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def procs(pattern):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-CimInstance Win32_Process -Filter \"Name like 'python%.exe'\" | "
                          f"Where-Object CommandLine -match '{pattern}' | ForEach-Object {{ $_.ProcessId }}"],
                         capture_output=True, text=True)
    return [int(x) for x in out.stdout.split() if x.strip().isdigit()]


def kill(pids):
    for p in pids:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p)], capture_output=True)


def start_batch():
    subprocess.Popen([PY, str(ROOT / "studio" / "batch.py"), "--watch"], cwd=str(ROOT),
                     stdout=open(ROOT / "cache" / "batch_watch.out", "a"),
                     stderr=open(ROOT / "cache" / "batch_watch.err", "a"),
                     creationflags=0x08000000)  # no console window


def server_ok():
    try:
        urllib.request.urlopen("http://localhost:8765/api/options", timeout=5)
        return True
    except Exception:
        return False


def main():
    # ES_CONTINUOUS | ES_SYSTEM_REQUIRED: no sleep while the watchdog lives
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    log("watchdog ishga tushdi")
    restarts = {}
    last_sig, last_change = None, time.time()
    while not (VIDEOS / "STOP").exists():
        try:
            st = json.loads(STATUS.read_text(encoding="utf-8")) if STATUS.exists() else {}
            cur = st.get("current")
            sig = json.dumps([(m.get("name"), m.get("state"), m.get("progress"),
                               [(s.get("state"), s.get("progress"), s.get("detail")) for s in m.get("steps", [])])
                              for m in st.get("matches", [])])
            if sig != last_sig:
                last_sig, last_change = sig, time.time()

            batch = procs("batch.py")
            if not batch:
                log("batch ishlamayapti - qayta ishga tushirildi")
                start_batch()
                last_change = time.time()
            elif cur and time.time() - last_change > STUCK_AFTER:
                n = restarts.get(cur, 0) + 1
                restarts[cur] = n
                log(f"{cur}: {STUCK_AFTER // 60} daqiqa siljimadi - CS2/ffmpeg/batch to'xtatildi ({n}-marta)")
                kill(batch)
                subprocess.run(["taskkill", "/F", "/IM", "cs2.exe"], capture_output=True)
                subprocess.run(["taskkill", "/F", "/IM", "ffmpeg.exe"], capture_output=True)
                if n >= 3:
                    demo = next((m.get("demo") for m in st.get("matches", []) if m.get("name") == cur), None)
                    if demo:
                        f = VIDEOS / "failed.json"
                        failed = set(json.loads(f.read_text(encoding="utf-8-sig"))) if f.exists() else set()
                        failed.add(demo)
                        f.write_text(json.dumps(sorted(failed)), encoding="utf-8")
                        log(f"{cur}: 3 marta qotib qoldi, o'tkazib yuborildi")
                time.sleep(10)
                start_batch()
                last_change = time.time()

            if (ROOT / "telegram.json").exists() and not procs("telegram_bot.py"):
                log("Telegram bot ishlamayapti - qayta ishga tushirildi")
                subprocess.Popen([PY, str(ROOT / "studio" / "telegram_bot.py")], cwd=str(ROOT),
                                 stdout=open(ROOT / "cache" / "telegram_bot.out", "a"),
                                 stderr=open(ROOT / "cache" / "telegram_bot.err", "a"),
                                 creationflags=0x08000000)

            if not server_ok():
                log("Studio sahifasi javob bermadi - qayta ishga tushirildi")
                kill(procs("server.py"))
                subprocess.Popen([PY, str(ROOT / "studio" / "server.py"), "--no-browser"], cwd=str(ROOT),
                                 creationflags=0x08000000)
        except Exception as e:  # noqa: BLE001
            log(f"watchdog xatosi: {e}")
        time.sleep(120)
    log("STOP fayli topildi - watchdog to'xtadi")


if __name__ == "__main__":
    main()
