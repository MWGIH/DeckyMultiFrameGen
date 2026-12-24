"""FSR4 Injector (Rayekkk/FSR4Injector): AMD's own FSR 4.1 library in games that ship FSR 3.1 or newer, with a small
shim DLL that tells it the GPU family Wine can't report. Nothing of it is bundled.

Its release ZIP is downloaded from GitHub (checked against GitHub's SHA-256) and unpacked into the plugin's runtime
folder. Its own Python modules (BSD-3-Clause) then do the work, loaded from that copy, so an update follows upstream:
fsr4_dll fetches AMD's amdxcffx64.dll from AMD's servers and checks it, fsr4_install puts the shim and AMD's DLL next to
a game's FidelityFX DLL and takes them out again (with the launch options), fsr4_gpu reads the GPU.

FSR4 Injector 2.0 replaced those Python modules with a native program (issue #71). The files it puts in games did not
change: its amdxc64.dll is byte for byte 1.4.0's, and its AMD library comes from the same driver with the same checksum.
So from 2.0 on the install steps stay those of the last 1.x release (1.4.0, still downloaded unchanged from its tag),
and only the shim, the one file of the game set-up that a release builds itself, is taken from the newest release: its
bin/amdxc64.dll (LGPL-2.1+, with its notices) is copied out of the unchanged release ZIP. No 2.x code is run or changed.
"""

import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import game_files, updates
from .helixsr import _extract

REPO = "Rayekkk/FSR4Injector"
ARCHIVE = "FSR4Injector-{version}.zip"
EULA_URL = "https://www.amd.com/en/legal/eula/amd-software-eula.html"
# Upstream modules used here, in import order (fsr4_install imports fsr4_dll)
MODULES = ("fsr4_dll", "fsr4_gpu", "fsr4_install", "fsr4_games")
# FSR4 Injector 2.0 replaced those Python modules with a native backend (issue #71): from 2.0 on, the install steps
# come from the last 1.x release and only the shim from the newest one (see above)
SUPPORTED_BEFORE = (2,)
PINNED_TAG = "1.4.0"
# What is kept of a newer release next to its shim: the shim's licence and the release's notices
SHIM_FILES = ("bin/amdxc64.dll", "shim/COPYING.LIB", "NOTICE", "LICENSE", "ADDITIONAL-TERMS.md", "plugin.json")


def _supported(version: str) -> bool:
    try:
        return tuple(int(p) for p in version.split(".")[:1]) < SUPPORTED_BEFORE
    except ValueError:
        return False


class FSR4Injector:
    def __init__(self, state_dir: Path, settings_dir: Path):
        self.base = state_dir / "fsr4injector"
        self.plugin_dir = self.base / "plugin"      # the unpacked upstream release (the last 1.x one, from 2.0 on)
        self.shim_dir = self.base / "shim"          # from 2.0 on: the newest release's shim and notices
        self.ffx = self.base / "amdxcffx64.dll"      # AMD's library, fetched from AMD
        self.manifest_path = settings_dir / "fsr4injector-manifest.json"
        self.lock = threading.RLock()
        self.job: dict | None = None
        self._mods = None          # (version, namespace of modules)
        self._manifest = None
        self._gpu = None
        self._dll_ok = None        # (size, mtime, valid)
        self._latest = None        # (checked, release)

    # --- the upstream copy ---------------------------------------------------------------------------------------

    def logic_version(self) -> str | None:
        """The release whose Python modules do the install steps."""
        return _read_version(self.plugin_dir)

    def shim_version(self) -> str | None:
        """The newer release (2.0 on) whose shim is used; None when the shim is the install release's own."""
        if not (self.shim_dir / "bin" / "amdxc64.dll").is_file():
            return None
        return _read_version(self.shim_dir)

    def version(self) -> str | None:
        """The FSR4 Injector release the panel names: the newest one used, for its shim or for everything."""
        logic, shim = self.logic_version(), self.shim_version()
        if logic and shim and updates.newer(shim, logic):
            return shim
        return logic

    def mods(self):
        """The upstream modules of the unpacked release, reloaded after an update; None when it isn't unpacked."""
        version = self.logic_version()
        if not version or not all((self.plugin_dir / f"{m}.py").is_file() for m in MODULES):
            return None
        with self.lock:
            if self._mods and self._mods[0] == version:
                return self._mods[1]
            # fsr4_env, and from 1.1.0 the dk_* helpers the fsr4_* modules import, come from the release too
            for name in [n for n in sys.modules if n in MODULES or n == "fsr4_env" or n.startswith("dk_")]:
                sys.modules.pop(name, None)
            path = str(self.plugin_dir)
            if path not in sys.path:
                sys.path.append(path)  # appended: nothing else is looked up there first
            mods = type("Upstream", (), {})()
            for name in MODULES:
                setattr(mods, name.removeprefix("fsr4_"), importlib.import_module(name))
            # upstream's library scan stops 5 folders down; look as deep as the Use list's detection does, so a game
            # it shows FSR 3.1+ for is found here too
            mods.games.MAX_DEPTH = max(getattr(mods.games, "MAX_DEPTH", 0), game_files.MAX_DEPTH)
            self._mods = (version, mods)
            self._manifest = None
            return mods

    def shim(self) -> Path:
        if self.version() != self.logic_version():
            return self.shim_dir / "bin" / "amdxc64.dll"
        return self.plugin_dir / "bin" / "amdxc64.dll"

    def manifest(self):
        m = self.mods()
        if not m:
            return None
        if self._manifest is None:
            self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
            self._manifest = m.install.Manifest(str(self.manifest_path))
        return self._manifest

    def gpu(self) -> dict | None:
        m = self.mods()
        if m and self._gpu is None:
            try:
                self._gpu = m.gpu.detect() or {}
            except Exception:
                self._gpu = {}
        return self._gpu or None

    def dll_ready(self) -> bool:
        """AMD's library is there and matches the release's recipe (its 85 MB hash is checked once per change)."""
        m = self.mods()
        try:
            st = self.ffx.stat()
        except OSError:
            return False
        if not m:
            return False
        key = (st.st_size, st.st_mtime, m.dll.RECIPE["sha256"])
        if not self._dll_ok or self._dll_ok[0] != key:
            self._dll_ok = (key, bool(m.dll.is_valid(str(self.ffx))))
        return self._dll_ok[1]

    def ready(self) -> bool:
        return bool(self.mods() and self.shim().is_file() and self.dll_ready())

    # --- releases ------------------------------------------------------------------------------------------------

    def latest(self, refresh: bool = False) -> dict | None:
        """FSR4 Injector's newest stable release: {version, logic_version, shim, tag, name, url, size, sha256}. The ZIP
        (name, url, ...) is the one whose modules do the install steps (logic_version); from 2.0 on that is the last 1.x
        release and shim is the newest release's ZIP ({version, tag, name, url, size, sha256}), else None."""
        if not refresh and self._latest and self._latest[0] > time.time() - 3600:
            return self._latest[1]
        rel = updates.latest_release(REPO)
        out = _asset(rel)
        if out and not _supported(out["version"]):
            # 2.0 on: its shim, with the install steps of the last 1.x release
            logic = _asset({"tag_name": PINNED_TAG, "assets": updates.release_assets(REPO, PINNED_TAG)})
            out = {**logic, "logic_version": logic["version"], "version": out["version"], "shim": out} if logic else None
        elif out:
            out.update(logic_version=out["version"], shim=None)
        self._latest = (time.time(), out)
        return out

    # --- install job: the release ZIP, then AMD's library --------------------------------------------------------

    def status(self) -> dict:
        m = self.mods()
        gpu = self.gpu()
        recipe = {k: m.dll.RECIPE.get(k) for k in ("driver", "fsr", "dll_size")} if m else None
        manifest = self.manifest()
        return {
            "version": self.version(),
            "logic_version": self.logic_version(),
            "unpacked": bool(m and self.shim().is_file()),
            "dll_ready": self.dll_ready(),
            "ready": self.ready(),
            "gpu": gpu,
            "recipe": recipe,
            "eula_url": EULA_URL,
            "games": sorted(str(a) for a in manifest.entries) if manifest else [],
            "job": dict(self.job) if self.job else None,
        }

    def running(self) -> bool:
        return bool(self.job and self.job["state"] == "running")

    def start_install(self) -> dict:
        with self.lock:
            if self.running():
                return {"ok": False, "error": "FSR4 Injector is already being installed."}
            self.job = {"state": "running", "phase": "release", "done": 0, "total": 0, "error": None,
                        "version": None, "started": time.time()}
            threading.Thread(target=self._run, daemon=True).start()
            return {"ok": True}

    def _run(self) -> None:
        job = self.job
        try:
            try:
                rel = self.latest(refresh=True)
            except Exception as exc:
                if not self.mods():
                    raise RuntimeError(f"Couldn't reach FSR4 Injector's releases on GitHub: {exc}") from exc
                rel = None   # offline with a copy unpacked: only AMD's library is fetched
            if rel is None and not self.mods():
                raise RuntimeError("FSR4 Injector's latest release has no plugin ZIP to download.")
            if rel and (rel["logic_version"] != self.logic_version() or not self.mods()
                        or (rel["shim"] or {}).get("version") != self.shim_version()):
                shim_before = self.shim()
                shim_bytes = _read_bytes(shim_before)
                job.update(version=rel["version"])
                if rel["logic_version"] != self.logic_version() or not self.mods():
                    job.update(total=rel.get("size") or 0)
                    self._unpack(rel)
                if rel["shim"]:
                    if rel["shim"]["version"] != self.shim_version():
                        job.update(done=0, total=rel["shim"].get("size") or 0)
                        self._unpack_shim(rel["shim"])
                else:
                    with self.lock:
                        shutil.rmtree(self.shim_dir, ignore_errors=True)
                m = self.mods()
                # games already set up get the new shim only when it is a different file
                if m and (self.shim() != shim_before or _read_bytes(self.shim()) != shim_bytes):
                    job["refreshed"] = m.install.refresh_shim(self.manifest(), str(self.shim()))
            job["version"] = self.version()
            m = self.mods()
            if not m:
                raise RuntimeError("The FSR4 Injector release is incomplete.")
            if not self.dll_ready():
                job.update(phase="amd", done=0, total=m.dll.RECIPE["dll_size"])
                self.base.mkdir(parents=True, exist_ok=True)
                m.dll.fetch(str(self.ffx), progress=lambda done, total: job.update(done=done, total=total),
                            cancelled=lambda: job.get("cancel", False))
                self._dll_ok = None
                if not self.dll_ready():
                    raise RuntimeError("AMD's FSR 4 library didn't pass its check.")
            job.update(state="done", phase="done")
        except Exception as exc:  # shown in the panel
            job.update(state="failed", error=str(exc))

    def _download(self, rel: dict, tmp: Path) -> None:
        """The release ZIP, checked against GitHub's SHA-256, unpacked into tmp (emptied first)."""
        self.base.mkdir(parents=True, exist_ok=True)
        zip_path = self.base / rel["name"]
        p = subprocess.run(["curl", "-fL", "--retry", "3", "-o", str(zip_path), rel["url"]], env=_env(),
                           capture_output=True, timeout=600)
        try:
            if p.returncode:
                raise RuntimeError("Download failed: " + p.stderr.decode(errors="replace")[-300:])
            if rel.get("sha256") and _sha256(zip_path) != rel["sha256"]:
                raise RuntimeError("The download doesn't match GitHub's checksum. Try again.")
            shutil.rmtree(tmp, ignore_errors=True)
            _extract(zip_path, tmp)
        finally:
            zip_path.unlink(missing_ok=True)

    def _unpack_shim(self, rel: dict) -> None:
        """From a 2.0+ release only its shim and notices are kept (in shim_dir); the copy before stays on failure."""
        tmp = self.base / "shim.partial"
        try:
            self._download(rel, tmp)
            shim = tmp / "bin" / "amdxc64.dll"
            if _read_version(tmp) != rel["version"] or not shim.is_file() or _read_bytes(shim)[:2] != b"MZ":
                raise RuntimeError(f"FSR4 Injector {rel['version']} has no amdxc64.dll this plugin can use. "
                                   "Your installed copy was kept.")
            keep = self.base / "shim.new"
            shutil.rmtree(keep, ignore_errors=True)
            for name in SHIM_FILES:
                if (tmp / name).is_file():
                    (keep / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(tmp / name, keep / name)
            with self.lock:
                shutil.rmtree(self.shim_dir, ignore_errors=True)
                keep.rename(self.shim_dir)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _unpack(self, rel: dict) -> None:
        tmp = self.base / "plugin.partial"
        try:
            self._download(rel, tmp)
            if (not (tmp / "bin" / "amdxc64.dll").is_file() or not (tmp / "plugin.json").is_file()
                    or not all((tmp / f"{m}.py").is_file() for m in MODULES)):
                shutil.rmtree(tmp, ignore_errors=True)
                raise RuntimeError("This FSR4 Injector release is missing files this plugin needs. "
                                   "Your installed copy was kept.")
            with self.lock:
                shutil.rmtree(self.plugin_dir, ignore_errors=True)
                tmp.rename(self.plugin_dir)
                self._mods = None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def remove(self) -> dict:
        """Deletes the unpacked release and AMD's library; games have to be turned off first."""
        if self.running():
            return {"ok": False, "error": "Wait for the install to finish."}
        manifest = self.manifest()
        if manifest and manifest.entries:
            return {"ok": False, "error": "Turn FSR4 Injector off in your games first.",
                    "games": sorted(str(a) for a in manifest.entries)}
        with self.lock:
            shutil.rmtree(self.base, ignore_errors=True)
            self._mods = self._manifest = self._dll_ok = None
            self.job = None
        return {"ok": True}

    # --- games ---------------------------------------------------------------------------------------------------

    def find(self, install_dir: str) -> dict:
        """Where the game's FidelityFX DLL is (FSR 3.1+), and whether anti-cheat files are there."""
        m = self.mods()
        names = tuple(getattr(m.games, "FFX_DLLS", ())) if m else ()
        markers = tuple(getattr(m.games, "ANTICHEAT", ())) if m else ()
        found, anticheat = None, False
        base_depth = install_dir.rstrip("/").count("/")
        for root, dirs, files in os.walk(install_dir):
            lower = [n.lower() for n in dirs + files]
            if any(mark in n for n in lower for mark in markers):
                anticheat = True
            if not found:
                hit = next((f for f in files if f.lower() in names), None)
                if hit:
                    found = (root, hit)
            if os.path.basename(root) == game_files.SCALER_BACKUP:
                dirs[:] = []   # HelixSR Scaler's copy of the game's files, not where the game loads them from
            if root.count("/") - base_depth >= game_files.MAX_DEPTH:
                dirs[:] = []
        return {"target_dir": _load_dir(install_dir, found[0]) if found else None,
                "ffx_dll": found[1] if found else None, "anticheat": anticheat,
                "ffx_by_amd": _ffx_by_amd(m, found[0]) if found else None}

    def game_status(self, appid: int, install_dir: str, watermark: bool) -> dict:
        m = self.mods()
        if not m:
            return {"ok": True, "unpacked": False, "watermark": watermark}
        manifest = self.manifest()
        entry = manifest.entries.get(appid)
        where = self.find(install_dir)
        verdict, reason = m.install.verdict(m.install.read_status(manifest, appid))
        if entry and where["target_dir"] and entry.get("target_dir") != where["target_dir"]:
            verdict, reason = "failed", ("FSR4 Injector is in a folder the game doesn't load it from (plugin 0.9.10 "
                                         "and older). Set Use to Off and back to FSR4 Injector to move it.")
        applied = (entry or {}).get("launch_applied") or ""
        return {"ok": True, "unpacked": True, "ready": self.ready(), "found": bool(where["target_dir"]),
                "ffx_dll": where["ffx_dll"], "anticheat": where["anticheat"], "enabled": entry is not None,
                "ffx_by_amd": where["ffx_by_amd"],
                "target_dir": (entry or {}).get("target_dir") or where["target_dir"],
                "verdict": verdict if entry else None, "reason": reason if entry else None,
                "watermark": (m.install.WATERMARK in applied.split()) if entry else watermark,
                "gpu_supported": bool((self.gpu() or {}).get("model"))}

    def enable(self, appid: int, install_dir: str, launch_options: str, watermark: bool) -> dict:
        """Puts the two DLLs where the game loads amdxc64.dll from (see _load_dir); returns the launch options."""
        m = self.mods()
        if not self.ready():
            return {"ok": False, "error": "Install FSR4 Injector under Backends first."}
        gpu = self.gpu()
        if not (gpu and gpu.get("model")):
            return {"ok": False, "error": "AMD's FSR 4 has no model for this GPU, so games would stay on FSR 3."}
        where = self.find(install_dir)
        if not where["target_dir"]:
            return {"ok": False, "error": "This game has no FSR 3.1 DLL (amd_fidelityfx_*_dx12.dll): FSR4 Injector "
                                          "only works in DirectX 12 games with FSR 3.1 or newer."}
        game = {"appid": appid, "target_dir": where["target_dir"]}
        with self.lock:
            manifest = self.manifest()
            entry = manifest.entries.get(appid)
            if entry and entry.get("target_dir") != where["target_dir"]:
                # in a folder Windows doesn't load it from (before 0.9.11, next to an Unreal game's FFX DLL): moved
                launch_options = m.install.disable(manifest, appid, launch_options)["launch_options"]
            try:
                options = m.install.enable(manifest, game, str(self.shim()), str(self.ffx), launch_options,
                                           gpu, True, watermark)
            except m.install.InstallError as exc:
                return {"ok": False, "error": str(exc)}
        return {"ok": True, "launch_options": options}

    def disable(self, appid: int, launch_options: str) -> dict:
        """Takes our files out of the game; returns the launch options with ours taken out."""
        manifest = self.manifest()
        if not manifest or appid not in manifest.entries:
            return {"ok": True, "launch_options": None, "kept": [], "was_on": False}
        with self.lock:
            r = self.mods().install.disable(manifest, appid, launch_options)
        return {"ok": True, "launch_options": r["launch_options"], "kept": r["kept"], "was_on": True}

    def enabled(self, appid: int) -> bool:
        manifest = self.manifest()
        return bool(manifest and appid in manifest.entries)

    def set_watermark(self, appid: int, launch_options: str, on: bool) -> str | None:
        """The launch options with AMD's watermark added or taken out, in a game that has FSR4 Injector; else None."""
        manifest = self.manifest()
        if not manifest:
            return None
        with self.lock:
            return self.mods().install.set_watermark(manifest, appid, launch_options, on)


    # --- everything, for the full panel -------------------------------------------------------------------------

    def details(self, names: dict) -> dict:
        """What FSR4 Injector's own panel shows: version, GPU, AMD's library, launch options to copy, and the games it
        is in with their last session. names: app id -> game name."""
        m = self.mods()
        if not m:
            return {"ok": True, "unpacked": False}
        manifest = self.manifest()
        gpu = self.gpu()
        recipe = m.dll.RECIPE
        games = []
        for appid, entry in sorted(manifest.entries.items()):
            verdict, reason = m.install.verdict(m.install.read_status(manifest, appid))
            applied = entry.get("launch_applied") or ""
            games.append({"appid": str(appid), "name": names.get(str(appid), f"App {appid}"),
                          "target_dir": entry.get("target_dir"), "verdict": verdict, "reason": reason,
                          "watermark": m.install.WATERMARK in applied.split(), "enabled_at": entry.get("enabled_at")})
        return {
            "ok": True, "unpacked": True, "version": self.version(), "logic_version": self.logic_version(),
            "folder": str(self.base),
            "gpu": {**gpu, "pci": f"1002:{gpu['device']:04x}"} if gpu and "device" in gpu else gpu,
            "amd": {"driver": recipe.get("driver"), "fsr": recipe.get("fsr"), "file_version": recipe.get("file_version"),
                    "size_mb": round(recipe.get("dll_size", 0) / (1 << 20)), "ready": self.dll_ready(),
                    "path": str(self.ffx)},
            "launch_options": {"plain": f"{m.install.launch_prefix(False)} %command%",
                               "watermark": f"{m.install.launch_prefix(True)} %command%"},
            "games": games,
        }

    def compatible(self, steam_root: str) -> list[dict]:
        """Installed games with an FSR 3.1+ DLL (FSR4 Injector's own library scan), and whether it is in each."""
        m = self.mods()
        if not m:
            return []
        manifest = self.manifest()
        return [{"appid": str(g["appid"]), "name": g["name"], "ffx_dll": g["ffx_dll"], "anticheat": g["anticheat"],
                 "ffx_by_amd": g.get("ffx_by_amd"), "enabled": g["appid"] in manifest.entries}
                for g in m.games.scan(steam_root)]


def _asset(rel: dict) -> dict | None:
    """A release's plugin ZIP: {version, tag, name, url, size, sha256}; None for a draft, a pre-release or no ZIP."""
    tag = rel.get("tag_name") or ""
    version = tag.removeprefix("v")
    name = ARCHIVE.format(version=version)
    asset = next((a for a in rel.get("assets", []) if a.get("name") == name), None)
    if not asset or rel.get("draft") or rel.get("prerelease"):
        return None
    digest = asset.get("digest") or ""
    return {"version": version, "tag": tag, "name": name, "url": asset["browser_download_url"],
            "size": asset.get("size"), "sha256": digest[7:].lower() if digest.startswith("sha256:") else None}


def _read_bytes(p: Path) -> bytes:
    try:
        return p.read_bytes()
    except OSError:
        return b""


def _read_version(folder: Path) -> str | None:
    try:
        return json.loads((folder / "plugin.json").read_text())["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _ffx_by_amd(m, ffx_dir: str):
    """False when the game's FidelityFX DLL is signed by someone other than AMD (FSR4 Injector 1.3.0+ can tell):
    AMD's FSR 4 library then refuses it and the game stays on FSR 3. None when the release can't tell."""
    check = getattr(m.games, "ffx_by_amd", None) if m else None
    if not check:
        return None
    try:
        return bool(check(ffx_dir))
    except Exception:
        return None


def _load_dir(install_dir: str, ffx_dir: str) -> str:
    """Where FSR4 Injector's amdxc64.dll has to go. AMD's FidelityFX DLL loads amdxc64.dll by name, and Windows looks
    for it next to the game's .exe, not next to the DLL asking: so the FFX DLL's folder only works when the .exe is
    there too. Unreal games keep the FFX DLL in an engine plugin folder (Engine/Plugins/.../ThirdParty/Win64) and the
    .exe in <Project>/Binaries/Win64 (Phantom Blade Zero: the shim was never loaded there)."""
    try:
        if any(f.lower().endswith(".exe") for f in os.listdir(ffx_dir)):
            return ffx_dir
    except OSError:
        return ffx_dir
    shipping = []
    base_depth = install_dir.rstrip("/").count("/")
    for root, dirs, files in os.walk(install_dir):
        if any(f.lower().endswith("-win64-shipping.exe") for f in files):
            shipping.append(root)
        if os.path.basename(root) == game_files.SCALER_BACKUP:
            dirs[:] = []
        if root.count("/") - base_depth >= game_files.MAX_DEPTH:
            dirs[:] = []
    # an Unreal game has one; the shortest path is the game's own (not a crash reporter or tool)
    return min(shipping, key=lambda d: d.count("/")) if shipping else ffx_dir


def _env() -> dict:
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG", "")
    return env


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
