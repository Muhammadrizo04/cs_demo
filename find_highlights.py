"""Find highlight moments (3k / 4k / ace) in a CS2 demo.

Usage:
    python find_highlights.py DEMO.dem [-o highlights.json] [--min-kills 3] [--player NAME_OR_STEAMID]
"""
import argparse
import json
import sys
from pathlib import Path

from demoparser2 import DemoParser

TICKRATE = 64
PRE_SECONDS = 4.0    # how much to show before the first kill
POST_SECONDS = 2.5   # how much to show after the last kill
MAX_GAP_SECONDS = 25 # kills further apart than this are split into separate clips
LABELS = {2: "2K", 3: "3K", 4: "4K", 5: "ACE"}


def load_kills(demo_path):
    parser = DemoParser(str(demo_path))
    header = parser.parse_header()
    df = parser.parse_event(
        "player_death",
        player=["team_num"],
        other=["total_rounds_played", "is_warmup_period"],
    )
    kills = []
    for row in df.to_dict("records"):
        if row.get("is_warmup_period"):
            continue
        att = row.get("attacker_steamid")
        vic = row.get("user_steamid")
        if not att or att == vic or str(att) == "0":
            continue  # suicide / world damage
        if row.get("attacker_team_num") == row.get("user_team_num"):
            continue  # team kill
        kills.append({
            "tick": int(row["tick"]),
            "round": int(row.get("total_rounds_played") or 0) + 1,
            "attacker": row.get("attacker_name"),
            "attacker_steamid": str(att),
            "victim": row.get("user_name"),
            "weapon": row.get("weapon"),
            "headshot": bool(row.get("headshot")),
        })
    return header, kills


def group_highlights(kills, min_kills, player=None):
    groups = {}
    for k in kills:
        if player and player.lower() not in (k["attacker"] or "").lower() and player != k["attacker_steamid"]:
            continue
        groups.setdefault((k["round"], k["attacker_steamid"]), []).append(k)

    highlights = []
    for (rnd, sid), ks in groups.items():
        ks.sort(key=lambda k: k["tick"])
        # split a player's round kills where there is a long pause
        chunks, cur = [], [ks[0]]
        for k in ks[1:]:
            if k["tick"] - cur[-1]["tick"] > MAX_GAP_SECONDS * TICKRATE:
                chunks.append(cur)
                cur = [k]
            else:
                cur.append(k)
        chunks.append(cur)
        round_total = len(ks)
        for ch in chunks:
            if len(ch) < min_kills:
                continue
            n = len(ch)
            highlights.append({
                "round": rnd,
                "player": ch[0]["attacker"],
                "steamid": sid,
                "account_id": int(sid) - 76561197960265728,
                "kills": n,
                "round_kills": round_total,
                "label": LABELS.get(n, f"{n}K"),
                "headshots": sum(k["headshot"] for k in ch),
                "weapons": sorted({k["weapon"] for k in ch}),
                "start_tick": max(0, ch[0]["tick"] - int(PRE_SECONDS * TICKRATE)),
                "end_tick": ch[-1]["tick"] + int(POST_SECONDS * TICKRATE),
                "kill_ticks": [k["tick"] for k in ch],
                "victims": [k["victim"] for k in ch],
            })
    highlights.sort(key=lambda h: h["start_tick"])
    for i, h in enumerate(highlights, 1):
        h["id"] = f"{i:02d}_r{h['round']:02d}_{h['label']}"
        h["duration_s"] = round((h["end_tick"] - h["start_tick"]) / TICKRATE, 1)
    return highlights


def add_user_ids(demo_path, highlights):
    """CS2 spectator command spec_player wants the player's slot (user_id + 1) at that moment."""
    if not highlights:
        return
    parser = DemoParser(str(demo_path))
    df = parser.parse_ticks(["user_id"], ticks=sorted({h["start_tick"] for h in highlights}))
    lookup = {(int(r["tick"]), str(r["steamid"])): int(r["user_id"]) for r in df.to_dict("records")}
    for h in highlights:
        uid = lookup.get((h["start_tick"], h["steamid"]))
        h["user_id"] = uid
        h["spec_slot"] = uid + 1 if uid is not None else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("demo")
    ap.add_argument("-o", "--out", default="highlights.json")
    ap.add_argument("--min-kills", type=int, default=3)
    ap.add_argument("--player", help="only this player's highlights (part of name, or steamid64)")
    args = ap.parse_args()

    demo = Path(args.demo).resolve()
    header, kills = load_kills(demo)
    hl = group_highlights(kills, args.min_kills, args.player)
    add_user_ids(demo, hl)
    out = {"demo": str(demo), "map": header.get("map_name"), "tickrate": TICKRATE, "highlights": hl}
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"{header.get('map_name')}: {len(kills)} kills, {len(hl)} highlights -> {args.out}")
    for h in hl:
        print(f"  {h['id']:<16} {h['player']:<20} {h['label']:<4} HS {h['headshots']}/{h['kills']}  "
              f"{h['duration_s']:>5}s  {', '.join(h['weapons'])}")
    return 0 if hl else 1


if __name__ == "__main__":
    sys.exit(main())
