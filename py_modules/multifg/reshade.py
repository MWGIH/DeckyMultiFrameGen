"""ReShade (crosire, BSD 3-clause) loaded by OptiScaler, for effects such as sharpening and colour on top of
OptiScaler, HelixSR Scaler or ANR FG.

Every OptiScaler build the plugin puts in a game can load ReShade itself: with [Plugins] LoadReshade=true in
OptiScaler.ini it loads ReShade64.dll from the game's .exe folder (OptiScaler's Util::ReShadePath). So ReShade needs
no proxy DLL name of its own and no launch option, and it goes when OptiScaler goes.

Downloaded on the device, nothing is re-hosted here:
- ReShade from reshade.me (the plain build, not the add-on build, which is meant for single-player games only). The
  installer is a Windows .exe with a ZIP appended; ReShade64.dll is read out of it and checked by SHA-256.
- A small set of effects at pinned commits: crosire/reshade-shaders "slim" (ReShade's own headers, Deband, LUT,
  Daltonize, ...) and CeeJayDK/SweetFX (MIT: CAS, LumaSharpen, Vibrance, Curves, Tonemap, FXAA, SMAA, ...). They stay
  in the plugin's runtime folder; each game's ReShade.ini points at them.

Not in games with anti-cheat (ReShade can be flagged online), checked by the caller.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from .fsr4overrides import OverridesError, _curl, sha256_file
from .helix_opti import INI, _read, _write, ini_get, ini_set, win_path

DLL = "ReShade64.dll"
RELEASE = {
    "version": "6.9.1",
    "url": "https://reshade.me/downloads/ReShade_Setup_6.9.1.exe",
    "sha256": "383354d97bab8378bcc132e2e214010f7220f45021903108754bc4dac01b8eca",
    "dll_sha256": "6a8c5eef0e68edc7cbc97d5bb215a765345bf02d945d2fd16d7807f77cc4a5a5",
}
# (folder in the cache, GitHub repository, pinned commit)
SHADERS = (
    ("reshade-shaders", "crosire/reshade-shaders", "fd0022170615ce0d8162d219bff07232fa6dd84f"),
    ("SweetFX", "CeeJayDK/SweetFX", "93ddf39b357f5da534ed6d34ba4ec8cc7dcfa361"),
)
MARKER = "multifg-reshade.json"      # next to ReShade64.dll: the plugin put it there (and what LoadReshade was before)
RESHADE_INI = "ReShade.ini"
LOGS = ("ReShade.log", "ReShade.log.old")

# Files and folders that mean the game has anti-cheat (lower case, matched as part of a name)
ANTICHEAT_MARKS = ("easyanticheat", "battleye", "beclient", "be_launcher", "eac_launcher", "vanguard", "xigncode",
                   "nprotect", "gameguard", "equ8", "anticheat")
ANTICHEAT_DEPTH = 4


class ReShadeError(Exception):
    pass


def find_anticheat(install_dir: str | Path) -> list[str]:
    """Anti-cheat files under the game's folder (a few levels deep), as names for the panel."""
    found: list[str] = []
    root = str(install_dir).rstrip("/")
    if not os.path.isdir(root):
        return found
    base = root.count("/")
    for here, dirs, files in os.walk(root):
        for n in dirs + files:
            low = n.lower()
            for mark in ANTICHEAT_MARKS:
                if mark in low:
                    name = {"easyanticheat": "Easy Anti-Cheat", "eac_launcher": "Easy Anti-Cheat",
                            "battleye": "BattlEye", "beclient": "BattlEye", "be_launcher": "BattlEye"}.get(mark, n)
                    if name not in found:
                        found.append(name)
                    break
        if here.count("/") - base >= ANTICHEAT_DEPTH:
            dirs[:] = []
    return found


class ReShade:
    def __init__(self, cache: Path):
        self.cache = Path(cache)

    # --- downloads -----------------------------------------------------------------------------------------------

    def dll_path(self) -> Path:
        return self.cache / RELEASE["version"] / DLL

    def shaders_dir(self, name: str) -> Path:
        return self.cache / "shaders" / name

    def dll_ready(self) -> bool:
        p = self.dll_path()
        try:
            return p.is_file() and sha256_file(p) == RELEASE["dll_sha256"]
        except OSError:
            return False

    def shaders_ready(self) -> bool:
        return all((self.shaders_dir(name) / ".commit").is_file()
                   and (self.shaders_dir(name) / ".commit").read_text().strip() == commit
                   for name, _, commit in SHADERS)

    def ready(self) -> bool:
        return self.dll_ready() and self.shaders_ready()

    def fetch(self) -> None:
        """ReShade and the effects into the cache, when missing."""
        self.cache.mkdir(parents=True, exist_ok=True)
        if not self.dll_ready():
            self._fetch_dll()
        for name, repo, commit in SHADERS:
            marker = self.shaders_dir(name) / ".commit"
            if not (marker.is_file() and marker.read_text().strip() == commit):
                self._fetch_shaders(name, repo, commit)

    def _fetch_dll(self) -> None:
        part = self.cache / "ReShade_Setup.exe.part"
        try:
            _curl(RELEASE["url"], part, timeout=600)
        except OverridesError as exc:
            raise ReShadeError(f"ReShade: {exc}") from exc
        try:
            if sha256_file(part) != RELEASE["sha256"]:
                raise ReShadeError("ReShade's download from reshade.me doesn't match its checksum")
            dest = self.dll_path()
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                with zipfile.ZipFile(part) as z:
                    data = z.read(DLL)
            except (zipfile.BadZipFile, KeyError) as exc:
                raise ReShadeError(f"{DLL} isn't in ReShade's installer") from exc
            tmp = dest.with_name(DLL + ".part")
            tmp.write_bytes(data)
            if sha256_file(tmp) != RELEASE["dll_sha256"]:
                tmp.unlink(missing_ok=True)
                raise ReShadeError(f"{DLL} in ReShade's installer doesn't match its checksum")
            tmp.replace(dest)
        finally:
            part.unlink(missing_ok=True)

    def _fetch_shaders(self, name: str, repo: str, commit: str) -> None:
        url = f"https://codeload.github.com/{repo}/zip/{commit}"
        part = self.cache / f"{name}.zip.part"
        try:
            _curl(url, part, timeout=600)
        except OverridesError as exc:
            raise ReShadeError(f"ReShade effects ({repo}): {exc}") from exc
        dest = self.shaders_dir(name)
        try:
            with tempfile.TemporaryDirectory(dir=self.cache) as tmp, zipfile.ZipFile(part) as z:
                for info in z.infolist():
                    # only Shaders/, Textures/ and the licence; nothing outside the archive's own folder
                    rel = Path(*Path(info.filename).parts[1:]) if len(Path(info.filename).parts) > 1 else None
                    if not rel or info.is_dir() or ".." in rel.parts:
                        continue
                    if rel.parts[0] not in ("Shaders", "Textures") and not rel.name.upper().startswith("LICENSE"):
                        continue
                    out = Path(tmp) / rel
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(info) as src, open(out, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                if not (Path(tmp) / "Shaders").is_dir():
                    raise ReShadeError(f"ReShade effects ({repo}): no Shaders folder in the download")
                (Path(tmp) / ".commit").write_text(commit)
                shutil.rmtree(dest, ignore_errors=True)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(tmp, dest)
                os.makedirs(tmp, exist_ok=True)   # TemporaryDirectory cleans it up
        except zipfile.BadZipFile as exc:
            raise ReShadeError(f"ReShade effects ({repo}): the download isn't a ZIP") from exc
        finally:
            part.unlink(missing_ok=True)

    # --- games ---------------------------------------------------------------------------------------------------

    def search_paths(self) -> tuple[str, str]:
        """EffectSearchPaths and TextureSearchPaths for ReShade.ini (Proton paths, recursive)."""
        fx = ",".join(win_path(self.shaders_dir(n) / "Shaders") + "\\**" for n, _, _ in SHADERS)
        tex = ",".join(win_path(self.shaders_dir(n) / "Textures") + "\\**" for n, _, _ in SHADERS)
        return fx, tex

    def enable(self, target_dir: str | Path) -> str:
        """ReShade on in the OptiScaler in target_dir (the game's .exe folder). Returns "on", "own" (a ReShade64.dll
        that isn't the plugin's is there and is used as it is) or "no-optiscaler"."""
        d = Path(target_dir)
        ini = d / INI
        if not ini.is_file():
            return "no-optiscaler"
        dll = d / DLL
        marker = d / MARKER
        result = "on"
        record = _load(marker)
        if dll.is_file() and not marker.is_file() and not _is_ours(dll):
            result = "own"
        else:
            if not self.dll_ready():
                raise ReShadeError("ReShade isn't downloaded yet")
            if not (dll.is_file() and _is_ours(dll)):
                shutil.copy2(self.dll_path(), dll)
        text = _read(ini)
        if not marker.is_file():
            record = {"load_reshade_before": ini_get(text, "Plugins", "LoadReshade"), "dll": result == "on"}
            marker.write_text(json.dumps(record))
        new = ini_set(text, "Plugins", "LoadReshade", "true")
        if new != text:
            _write(ini, new)
        self._write_reshade_ini(d)
        return result

    def _write_reshade_ini(self, d: Path) -> None:
        """ReShade.ini next to ReShade64.dll: the plugin's effects folders added to the search paths, the controller
        can open the menu (GamepadNavigation: L1 + R1 + Start, the Deck has no Home key), the tutorial skipped. The
        user's own settings in it are kept."""
        p = d / RESHADE_INI
        text = _read(p) if p.is_file() else ""
        fx, tex = self.search_paths()
        new = text
        for key, ours in (("EffectSearchPaths", fx), ("TextureSearchPaths", tex)):
            have = ini_get(new, "GENERAL", key)
            parts = [x for x in (have or "").split(",") if x.strip()]
            for path in ours.split(","):
                if path not in parts:
                    parts.append(path)
            new = ini_set(new, "GENERAL", key, ",".join(parts))
        if ini_get(new, "GENERAL", "PresetPath") is None:
            new = ini_set(new, "GENERAL", "PresetPath", ".\\ReShadePreset.ini")
        if ini_get(new, "INPUT", "GamepadNavigation") is None:
            new = ini_set(new, "INPUT", "GamepadNavigation", "1")
        if ini_get(new, "OVERLAY", "TutorialProgress") is None:
            new = ini_set(new, "OVERLAY", "TutorialProgress", "4")
        if new != text:
            if not text:
                new = new.lstrip("\r\n")
            _write(p, new)

    def disable(self, target_dir: str | Path) -> bool:
        """ReShade off where the plugin turned it on: LoadReshade back to what it was, the plugin's ReShade64.dll
        removed. ReShade.ini and ReShadePreset.ini stay, so the chosen effects come back when it's on again. False when
        the plugin hadn't turned it on there."""
        d = Path(target_dir)
        marker = d / MARKER
        if not marker.is_file():
            return False
        record = _load(marker)
        ini = d / INI
        if ini.is_file():
            text = _read(ini)
            before = record.get("load_reshade_before")
            new = ini_set(text, "Plugins", "LoadReshade", before if before and before.lower() != "true" else "auto")
            if new != text:
                _write(ini, new)
        remove(d)
        return True

    def status(self, target_dir: str | Path) -> dict:
        d = Path(target_dir)
        ini = d / INI
        load = (ini_get(_read(ini), "Plugins", "LoadReshade") or "").lower() == "true" if ini.is_file() else False
        dll = d / DLL
        return {"optiscaler": ini.is_file(), "on": load and dll.is_file(), "ours": (d / MARKER).is_file(),
                "own_dll": dll.is_file() and not (d / MARKER).is_file() and not _is_ours(dll)}


def _load(p: Path) -> dict:
    try:
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _is_ours(p: Path) -> bool:
    try:
        return p.is_file() and sha256_file(p) == RELEASE["dll_sha256"]
    except OSError:
        return False


def remove(directory: str | Path) -> bool:
    """The plugin's ReShade out of directory: its ReShade64.dll (never one a user or another mod put there), the
    marker and ReShade's log. Used by Load ReShade off and by the leftover sweep."""
    d = Path(directory)
    marker = d / MARKER
    dll = d / DLL
    if not marker.is_file() and not _is_ours(dll):
        return False
    record = _load(marker)
    if dll.is_file() and (_is_ours(dll) or record.get("dll")):
        dll.unlink()
    marker.unlink(missing_ok=True)
    for name in LOGS:
        (d / name).unlink(missing_ok=True)
    return True
