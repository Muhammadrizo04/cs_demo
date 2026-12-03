"""FACEIT Data API: the user's match history and demo downloads.

The API key is read from faceit_key.txt in the csdemo folder and is never logged or sent to the browser.
"""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = ROOT / "faceit_key.txt"
CACHE = ROOT / "cache" / "faceit_matches.json"
API = "https://open.faceit.com/data/v4"


def key():
    if not KEY_FILE.exists():
        return None
    k = KEY_FILE.read_text(encoding="utf-8-sig").strip().split()[0] if KEY_FILE.read_text(encoding="utf-8-sig").strip() else ""
    return k or None


def _get(url, method="GET", body=None):
    k = key()
    if not k:
        raise RuntimeError("faceit_key.txt topilmadi yoki bo'sh")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {k}", "Accept": "application/json",
        **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "ignore")[:300]
        raise RuntimeError(f"FACEIT API {e.code}: {msg}") from None


def player(nickname):
    return _get(f"{API}/players?nickname={urllib.request.quote(nickname)}")


def history(player_id, limit=50):
    items, offset = [], 0
    while offset < limit:
        page = _get(f"{API}/players/{player_id}/history?game=cs2&offset={offset}&limit={min(100, limit - offset)}")
        batch = page.get("items", [])
        items += batch
        if len(batch) < 100:
            break
        offset += len(batch)
    return items


def match(match_id):
    return _get(f"{API}/matches/{match_id}")


def sync(nickname, player_id_hint=None, limit=60):
    """Match list with map, score and demo link, cached on disk."""
    pid = player_id_hint or player(nickname)["player_id"]
    out = []
    old = {m["match_id"]: m for m in (json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else [])}
    for h in history(pid, limit):
        mid = h["match_id"]
        if mid in old and old[mid].get("demo_url") is not None:
            out.append(old[mid])
            continue
        try:
            m = match(mid)
        except RuntimeError:
            m = {}
        teams = h.get("teams", {})
        my_faction = next((f for f, t in teams.items()
                           if any(p.get("player_id") == pid for p in t.get("players", []))), None)
        score = (h.get("results") or {}).get("score", {})
        other = next((f for f in score if f != my_faction), None)
        voting = (m.get("voting") or {}).get("map", {})
        out.append({
            "match_id": mid, "started_at": h.get("started_at"), "finished_at": h.get("finished_at"),
            "map": (voting.get("pick") or [None])[0],
            "score_me": score.get(my_faction), "score_op": score.get(other) if other else None,
            "won": (h.get("results") or {}).get("winner") == my_faction,
            "competition": h.get("competition_name"), "status": m.get("status"),
            "demo_url": (m.get("demo_url") or [None])[0], "faceit_url": (h.get("faceit_url") or "").replace("{lang}", "en"),
        })
        time.sleep(0.15)
    CACHE.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def cached():
    return json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else []


def download_url(demo_url):
    """Signed link for a demo. Needs the app to have FACEIT's Downloads API access."""
    r = _get("https://open.faceit.com/download/v2/demos/download-url", "POST", {"resource_url": demo_url})
    return (r.get("payload") or {}).get("download_url") or r.get("download_url")


def download(demo_url, dest_dir, progress=None):
    url = download_url(demo_url)
    name = demo_url.rstrip("/").split("/")[-1].split("?")[0] or "faceit.dem.zst"
    dest = Path(dest_dir) / name
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)
    tmp.replace(dest)
    return dest
