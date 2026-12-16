"""OptiScaler 0.9.5 with AMD's FSR 4.1.2: an extra per-game "FSR 4 files" option (Martin, 2026-12-14).

OptiScaler 0.9.5 (github.com/optiscaler/OptiScaler, GPL-3.0, 2026-11-16) moved to AMD's FidelityFX 2.4 SDK (FSR 4.1.2,
official INT8 for RDNA2). Its FSR 4 still runs through AMD's driver library (amdxcffx64.dll), which Proton doesn't
have, so on the Steam Deck it gets AMD's FSR 4.1.2 file the way the Lite option does (fsr4lite.fetch_amd_dll, cut out of
AMD's own installer). OptiScaler.ini then forces the RDNA2 INT8 model (Fsr4ForceEnableInt8=2): the full model, where
the Lite option runs the small one.

Taken from 0.9.5's release archive: OptiScaler.dll and its FidelityFX upscaler (amd_fidelityfx_upscaler_dx12.dll). The
rest of the game's files stay those of the OptiScaler install (0.9.4): a variant's extra files replace files for
every variant, so XeSS and frame generation DLLs aren't swapped.

prepare() puts them into ~/fgmod/fsr4-opti-095/ (wiped by an OptiScaler reinstall, so it is redone before patching);
the downloads are kept in the runtime folder.
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import fsr4lite

VARIANT = "opti-095-412"
DIR_NAME = "fsr4-opti-095"

ARCHIVE = {
    "tag": "v0.9.5",
    "version": "0.9.5-final.20261116",
    "name": "Optiscaler_0.9.5-final.20261116.7z",
    "url": "https://github.com/optiscaler/OptiScaler/releases/download/v0.9.5/Optiscaler_0.9.5-final.20261116.7z",
    "size": 70418897,
    "sha256": "77e3ed76bed04e1fb32bacb5a72799ff172f3da22ed5231c0cf3e84fe6761662",
}
FILES = {
    "OptiScaler.dll": "e2300905b2b7e6e14c8c4b02c0c555c4582fafc92a2e36e117ce027b7e259d59",
    "amd_fidelityfx_upscaler_dx12.dll": "aad4fccccb29084a655f9a4f9f613bd22c8c03fb4a0f8840148cc6543b4ccace",
}
UPSCALER_SHA256 = FILES["amd_fidelityfx_upscaler_dx12.dll"]

# OptiScaler.ini: FSR 4 on with the RDNA2 INT8 model (0.9.5 can't read the GPU's family under Proton), the other Deck
# builds' settings switched back off
CONFIG = {
    "FSR.Fsr4Update": "true",
    "FSR.Fsr4ForceEnableInt8": "2",
    "FSR.Fsr4ForceModel": "auto",
    "FSR.Fsr4GpuSupport": "auto",
    "FSR.Fsr4Model": "auto",
    "Plugins.LoadCustomAmdxc64OnRdna2": "false",
}


class Opti095Error(Exception):
    pass


def fetch_archive(cache: Path) -> Path:
    """0.9.5's release archive in cache, downloaded and checked when missing."""
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / ARCHIVE["name"]
    if fsr4lite._valid(archive, ARCHIVE["size"], ARCHIVE["sha256"]):
        return archive
    part = archive.with_name(archive.name + ".part")
    try:
        fsr4lite._curl(ARCHIVE["url"], part, [])
    except fsr4lite.LiteError as exc:
        part.unlink(missing_ok=True)
        raise Opti095Error(f"Couldn't download OptiScaler 0.9.5: {exc}") from exc
    if fsr4lite.sha256_file(part) != ARCHIVE["sha256"]:
        part.unlink(missing_ok=True)
        raise Opti095Error(f"{ARCHIVE['name']} doesn't match GitHub's checksum")
    part.replace(archive)
    return archive


def extract(archive: Path, folder: Path) -> None:
    """OptiScaler.dll and the FidelityFX upscaler from the archive into folder, checked against their SHA-256."""
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        result = subprocess.run(["7z", "e", "-y", f"-o{tmp}", str(archive), *FILES],
                                capture_output=True, text=True, env={**fsr4lite._env(), "LD_LIBRARY_PATH": ""})
        if result.returncode != 0:
            raise Opti095Error(f"Couldn't unpack {archive.name}: {(result.stderr or result.stdout or '').strip()[-200:]}")
        for name, sha256 in FILES.items():
            found = Path(tmp) / name
            if not found.is_file() or fsr4lite.sha256_file(found) != sha256:
                raise Opti095Error(f"{name} in {archive.name} isn't the file this plugin knows")
            found.replace(folder / name)


def prepared(fgmod: Path) -> bool:
    folder = fgmod / DIR_NAME
    return all((folder / name).is_file() for name in FILES) and (folder / "renames").is_dir() \
        and fsr4lite.amd_dll_valid(folder / fsr4lite.AMD_DLL["name"])


def prepare(fgmod: Path, cache: Path, amd_cache: Path, make_renames, reuse_amd: Path | None = None) -> dict:
    """~/fgmod/fsr4-opti-095 with 0.9.5's OptiScaler.dll (+ its renamed copies, made by make_renames(src, dir)), its
    FidelityFX upscaler and AMD's amdxcffx64.dll. Returns {amd_source, optiscaler}."""
    amd_source = fsr4lite.fetch_amd_dll(amd_cache / fsr4lite.AMD_DLL["name"], reuse_amd)
    archive = fetch_archive(cache)
    folder = fgmod / DIR_NAME
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    try:
        extract(archive, folder)
        if not make_renames(folder / "OptiScaler.dll", folder / "renames"):
            raise Opti095Error("Couldn't prepare OptiScaler's proxy DLL copies")
        shutil.copy2(amd_cache / fsr4lite.AMD_DLL["name"], folder / fsr4lite.AMD_DLL["name"])
        (folder / "source.txt").write_text(f"OptiScaler {ARCHIVE['name']}\nAMD FSR {fsr4lite.AMD_DLL['fsr']} from "
                                           f"{fsr4lite.AMD_DLL['driver']}\n", encoding="utf-8")
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {"amd_source": amd_source, "optiscaler": archive.name}
