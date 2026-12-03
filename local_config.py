"""Per-user settings for csdemo: Steam ID, player name, CS2 folder, extra demo folders.

Values come from config.json (your own copy, not in git). If it is missing, config.example.json
is used, which has empty placeholders. Copy config.example.json to config.json and fill it in.
"""
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "config.json"
EXAMPLE_FILE = ROOT / "config.example.json"

_DEFAULTS = {
    "steamid64": "",          # your SteamID64, 17 digits, e.g. 7656119xxxxxxxxxx
    "player_name": "",        # your in-game nick, shown in videos and the help text
    "faceit_nick": "",        # your FACEIT nickname (only for the FACEIT match list)
    "brand_name": "",         # text of your own brand on the player card / watermark
    "cs2_dir": "",            # ...\steamapps\common\Counter-Strike Global Offensive ("" = auto-detect)
    "extra_demo_dirs": [],    # more folders to look for .dem files in
}

CS2_SUBPATH = Path("steamapps") / "common" / "Counter-Strike Global Offensive"


def load():
    cfg = dict(_DEFAULTS)
    for f in (EXAMPLE_FILE, CONFIG_FILE):
        if f.exists():
            try:
                cfg.update({k: v for k, v in json.loads(f.read_text(encoding="utf-8-sig")).items()
                            if not k.startswith("_")})
            except Exception as e:  # a broken config should say so, not silently use placeholders
                print(f"[config] {f.name} o'qilmadi: {e}")
    return cfg


def _steam_libraries():
    """Steam library folders from the registry and libraryfolders.vdf."""
    roots = []
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            roots.append(Path(winreg.QueryValueEx(k, name)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    roots.append(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam")
    libs = []
    for r in roots:
        libs.append(r)
        vdf = r / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
                libs.append(Path(m.group(1).replace("\\\\", "\\")))
    return libs


def cs2_dir(cfg=None):
    cfg = cfg or load()
    if cfg.get("cs2_dir"):
        return Path(cfg["cs2_dir"])
    for lib in _steam_libraries():
        p = lib / CS2_SUBPATH
        if (p / "game" / "bin" / "win64" / "cs2.exe").exists():
            return p
    # Not found: return the usual place so error messages show a sensible path.
    return Path(r"C:\Program Files (x86)\Steam") / CS2_SUBPATH


CONFIG = load()
CS2_DIR = cs2_dir(CONFIG)
