"""Finds the game's own frame generation setting (XeSS / FSR / DLSS FG, multiplier) in the files the game keeps its
settings in, the way the NVIDIA App and AMD Software read game settings, but without a per-game list: it searches the
usual places for settings keys that look like frame generation.

Places searched, in the game's Proton prefix (steamapps/compatdata/<appid>/pfx): the user's AppData (Local,
LocalLow, Roaming), Documents (incl. My Games), Saved Games, and the registry (user.reg, where Unity games keep
settings); and the game's own folder. Only small text files (.ini, .cfg, .json, .xml, ...) are read.

What it finds is a guess: a key named like frame generation with an on value. The panel shows the keys it used, and
the user's own pick in the panel always wins."""

import json
import os
import re
from pathlib import Path

TEXT_EXT = {".ini", ".cfg", ".conf", ".config", ".json", ".xml", ".txt", ".lua", ".yaml", ".yml", ".toml",
            ".settings", ".options", ".prefs", ".sav", ""}
MAX_FILE = 512 * 1024
MAX_FILES = 4000            # files looked at per scan, so a huge game folder can't stall it
MAX_DEPTH = 7
SKIP_DIRS = {"shadercache", "shaders", "cache", "caches", "crashes", "crashreportclient", "logs", "log",
             "webcache", "gpucache", "code cache", "temp", "tmp", "movies", "videos", "paks", "content",
             "microsoft", "nvidia corporation", "amd", "optiscaler", "streamline", "__pycache__"}

# key names that are about frame generation
FG_KEY = re.compile(
    r"frame[\s_.\-]?gen|framegeneration|frame[\s_.\-]?interpolation|dlss[\s_.\-]?g\b|dlssg|dlss[\s_.\-]?fg|"
    r"dlss[\s_.\-]?mfg|\bmfg\b|multi[\s_.\-]?frame|xefg|xess[\s_.\-]?fg|xess[\s_.\-]?frame|fsr[\s_.\-]?fg|"
    r"fsr3?[\s_.\-]?frame|ffx[\s_.\-]?fg|fidelityfx[\s_.\-]?frame",
    re.I)
MULT_KEY = re.compile(r"mult|count|factor|num[\s_.\-]?frames|generated[\s_.\-]?frames", re.I)
# keys that say what the game or GPU can do, not what is set (e.g. bIsFrameGenSupported, FrameGenAvailable)
INFO_KEY = re.compile(r"support|availab|capab|allowed|compatib|unlock|default|^b?(is|can|has)[A-Z_]|_?last|"
                      r"version|warn|notif|prompt|shown|seen|popup|tooltip", re.I)
ON = {"true", "1", "on", "yes", "enabled", "enable"}
OFF = {"false", "0", "off", "no", "disabled", "disable", "none", ""}

# "key = value" (ini/cfg), '"key": value' (json lines), '"key"=dword:...' (registry), <key>value</key>,
# name="key" value="value" (xml)
LINE_PATTERNS = [
    re.compile(r'^\s*"?(?P<k>[^"=:\[\];#]{2,120}?)"?\s*[=:]\s*(?P<v>[^;#\r\n]*?)\s*,?\s*$'),
    re.compile(r"<(?P<k>[\w.\-]{2,120})>(?P<v>[^<]{0,60})</(?P=k)>"),
    re.compile(r'(?:name|key|id)\s*=\s*"(?P<k>[^"]{2,120})"[^>]*?value\s*=\s*"(?P<v>[^"]{0,60})"', re.I),
]
DWORD = re.compile(r"^dword:([0-9a-f]{8})$", re.I)


def prefix_dirs(steamapps_dirs: list[Path], appid: str) -> list[Path]:
    """The game's Proton prefix (pfx), in whichever Steam library holds it."""
    out = []
    for steamapps in steamapps_dirs:
        p = steamapps / "compatdata" / appid / "pfx"
        if p.is_dir() and p not in out:
            out.append(p)
    return out


def search_roots(pfx: Path | None, install: str | None) -> list[Path]:
    roots: list[Path] = []
    if pfx:
        user = pfx / "drive_c" / "users" / "steamuser"
        for sub in ("AppData/Local", "AppData/LocalLow", "AppData/Roaming", "Documents", "My Documents",
                    "Saved Games", "Local Settings/Application Data", "Application Data"):
            p = user / sub
            try:
                real = p.resolve()
            except OSError:
                continue
            if p.is_dir() and real not in [r.resolve() for r in roots]:
                roots.append(p)
    if install and Path(install).is_dir():
        roots.append(Path(install))
    return roots


def _candidate_files(roots: list[Path]) -> list[Path]:
    out: list[Path] = []
    seen = 0
    for root in roots:
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            depth = len(Path(dirpath).parts) - base_depth
            dirnames[:] = [] if depth >= MAX_DEPTH else [d for d in dirnames if d.lower() not in SKIP_DIRS]
            for name in filenames:
                seen += 1
                if seen > MAX_FILES * 10:
                    return out
                p = Path(dirpath) / name
                if p.suffix.lower() not in TEXT_EXT:
                    continue
                try:
                    if p.is_symlink() or p.stat().st_size > MAX_FILE:
                        continue
                except OSError:
                    continue
                out.append(p)
                if len(out) >= MAX_FILES:
                    return out
    return out


def _clean(v) -> str:
    return str(v).strip().strip('"').strip()


def _walk_json(node, path: str, hits: list):
    if isinstance(node, dict):
        # {"name": "DLSS_FrameGen", "value": true} records (e.g. Cyberpunk's UserSettings.json)
        name = node.get("name") or node.get("key") or node.get("id")
        if isinstance(name, str) and "value" in node and not isinstance(node["value"], (dict, list)):
            if FG_KEY.search(name):
                hits.append((name, _clean(node["value"])))
        for k, v in node.items():
            if isinstance(v, (dict, list)):
                _walk_json(v, f"{path}.{k}", hits)
            elif isinstance(k, str) and FG_KEY.search(k):
                hits.append((k, _clean(v)))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _walk_json(v, f"{path}[{i}]", hits)


STRUCT_FIELD = re.compile(r'(\w+)\s*=\s*("[^"]*"|[^,()]*)')
LABEL_FIELD = re.compile(r"loc|str$|name|text|label|desc", re.I)


def _expand(key: str, value: str) -> list[tuple[str, str]]:
    """Unreal's struct values, e.g. FrameGeneration=(Mode=Off,NumFramesInterpolated=0,LocStr="Off") (Hogwarts
    Legacy), become FrameGeneration.Mode=Off and FrameGeneration.NumFramesInterpolated=0; display strings dropped."""
    if not value.startswith("("):
        return [(key, value)]
    fields = [(f"{key}.{k}", _clean(v)) for k, v in STRUCT_FIELD.findall(value) if not LABEL_FIELD.search(k)]
    return fields or [(key, value)]


def scan_text(text: str, json_file: bool = False) -> list[tuple[str, str]]:
    """(key, value) pairs whose key looks like frame generation."""
    hits: list[tuple[str, str]] = []
    if json_file:
        try:
            _walk_json(json.loads(text), "", hits)
            return hits
        except ValueError:
            pass
    if not FG_KEY.search(text):
        return hits
    for line in text.splitlines():
        if len(line) > 400 or not FG_KEY.search(line):
            continue
        for pat in LINE_PATTERNS:
            found = []
            for m in pat.finditer(line):
                k, v = m.group("k").strip(), _clean(m.group("v"))
                if FG_KEY.search(k):
                    d = DWORD.match(v)
                    found += _expand(k, str(int(d.group(1), 16)) if d else v)
            if found:
                hits += found
                break
    return hits


def _registry_hits(pfx: Path, install: str | None) -> list[dict]:
    """Frame generation values in the prefix's registry (Unity games keep their settings there)."""
    reg = pfx / "user.reg"
    out = []
    try:
        if reg.stat().st_size > 64 * 1024 * 1024:
            return out
        section = ""
        with reg.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("["):
                    section = line.split("]")[0].strip("[")
                    continue
                if not FG_KEY.search(line):
                    continue
                if section.lower().startswith(("software\\\\microsoft", "software\\\\wine", "control panel")):
                    continue
                for k, v in scan_text(line):
                    out.append({"file": f"registry: {section}", "key": k, "value": v})
    except OSError:
        pass
    return out


def _tech(key: str) -> str:
    k = key.lower()
    if "xess" in k or "xefg" in k or "xe_fg" in k or "intel" in k:
        return "XeSS"
    if "fsr" in k or "ffx" in k or "fidelity" in k or "amd" in k:
        return "FSR"
    if "dlss" in k or "nvidia" in k or "streamline" in k or "mfg" in k or "reflex" in k:
        return "DLSS"
    return ""


def _number(v: str) -> float | None:
    m = re.fullmatch(r"x?\s*(\d+(?:\.\d+)?)\s*x?", v.strip().lower())
    return float(m.group(1)) if m else None


def is_info(key: str) -> bool:
    return bool(INFO_KEY.search(key.split(".")[-1].split("/")[-1].split("\\")[-1]))


PROVIDER_KEY = re.compile(r"provider|vendor|backend|tech|method|api|implementation", re.I)


def guess(hits: list[dict]) -> str:
    """The game's frame generation from the keys found: "XeSS FG 2x", "FG 3x", "Off", or "" when unclear. Keys about
    what the game supports are left out. A provider key (r.ChosenFrameGenProvider, FrameGeneration.Provider) only
    names the technique; on or off comes from the other keys (a mode, a switch)."""
    hits = [h for h in hits if not is_info(h["key"])]
    if not hits:
        return ""
    on, off, techs, hint_techs, hint_off, mult = False, False, [], [], False, None
    for h in hits:
        k, v = h["key"], h["value"].strip().lower()
        last = re.split(r"[./\\]", k)[-1]
        n = _number(v)
        if re.search(r"interpolated|generated", last, re.I) and n is not None:
            # frames made between two real ones: 1 is 2x, 3 is 4x; 0 says nothing on its own (the mode does)
            if 1 <= n <= 7:
                mult = int(n) + 1
            continue
        if MULT_KEY.search(last) and n is not None:
            if 2 <= n <= 8:
                mult = int(n)
            continue
        if PROVIDER_KEY.search(last):
            if v in OFF:
                hint_off = True
            elif _tech(v):
                hint_techs.append(_tech(v))
            continue
        if v in OFF:
            off = True
        elif v in ON or (n is not None and n >= 1):
            on = True
            if _tech(k):
                techs.append(_tech(k))
        elif v:   # a named choice, e.g. Mode=DLSSG or FrameGeneration=XeSS
            on = True
            if _tech(v) or _tech(k):
                techs.append(_tech(v) or _tech(k))
    if on and not off:
        pool = techs or hint_techs
        tech = max(set(pool), key=pool.count) if pool else ""
        return f"{tech + ' ' if tech else ''}FG {mult or 2}x"
    if off or (hint_off and not on):
        return "Off"
    return ""


def scan(steamapps_dirs: list[Path], appid: str, install: str | None, known: list[str] | None = None,
         full: bool = True) -> dict:
    """{"hits": [{file, key, value}], "files": [...], "guess": str}. known: files found before (user.reg when the
    registry had them), read first; when they still hold frame generation keys, the only ones read. full=False
    (while the game runs) reads only the known files, so the game isn't slowed by a search of its folders."""
    pfxs = prefix_dirs(steamapps_dirs, appid)
    pfx = pfxs[0] if pfxs else None
    hits: list[dict] = []
    files: list[str] = []

    def read(p: Path):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        found = scan_text(text, p.suffix.lower() == ".json")
        if found:
            files.append(str(p))
            for k, v in found[:10]:
                hits.append({"file": str(p), "key": k, "value": v})

    for f in known or []:
        if Path(f).name == "user.reg" or not Path(f).is_file():
            continue
        read(Path(f))
    if not hits and full:
        for p in _candidate_files(search_roots(pfx, install)):
            read(p)
    if pfx and (full or str(pfx / "user.reg") in (known or [])):
        reg = _registry_hits(pfx, install)
        if reg:
            files.append(str(pfx / "user.reg"))
            hits += reg
    # settings first, then the "supported" style keys (shown, but not used for the guess)
    hits.sort(key=lambda h: is_info(h["key"]))
    for h in hits:
        h["info"] = is_info(h["key"])
    return {"hits": hits[:30], "files": files, "guess": guess(hits), "prefix": str(pfx) if pfx else ""}
