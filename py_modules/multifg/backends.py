"""Detects which frame generation / upscaling backends are installed on this device.

Each backend is looked for where its own upstream plugin installs it, so an install made by
Decky Framegen, HelixSR Manager or MAKO Decky is picked up as-is and nothing is installed twice.
"""

import re
from pathlib import Path

from . import steam_library

OPTISCALER = "optiscaler"
HELIXSR = "helixsr"
MAKO = "mako"
FSR4INJECTOR = "fsr4injector"
ANRFG = "anrfg"

# What a game can use. HelixSR picks its own way per game: the FSR drop-in, or HelixSR Scaler (its OptiScaler build).
# OptiScaler and MAKO can run together: OptiScaler upscales inside the game, MAKO generates frames in Vulkan after it.
OPTISCALER_MAKO = f"{OPTISCALER}+{MAKO}"
HELIXSR_MAKO = f"{HELIXSR}+{MAKO}"
# HelixSR as a mod inside OptiScaler: OptiScaler's FSR 3.1 upscaler is HelixSR (multifg.helix_opti)
OPTISCALER_HELIXSR = f"{OPTISCALER}+{HELIXSR}"
OPTISCALER_HELIXSR_MAKO = f"{OPTISCALER}+{HELIXSR}+{MAKO}"
# FSR4 Injector puts AMD's own FSR 4 library next to the game's FSR 3.1 DLL; MAKO can generate frames after it
FSR4INJECTOR_MAKO = f"{FSR4INJECTOR}+{MAKO}"
# ANR FG (Apex Neural Rendering) comes with its own OptiScaler build and is a frame generator itself. Its OptiScaler
# (upstream, newer than Decky Framegen's) can load HelixSR's HLX FSR 4 as its FSR 3.X upscaler (multifg.helix_opti)
ANRFG_HELIXSR = f"{ANRFG}+{HELIXSR}"
GAME_CHOICES = ("none", OPTISCALER, HELIXSR, MAKO, OPTISCALER_MAKO, HELIXSR_MAKO, OPTISCALER_HELIXSR,
                OPTISCALER_HELIXSR_MAKO, FSR4INJECTOR, FSR4INJECTOR_MAKO, ANRFG, ANRFG_HELIXSR)

UPSTREAM = {
    OPTISCALER: {
        "name": "OptiScaler",
        "plugin": "Decky Framegen",
        "repo": "xXJSONDeruloXx/Decky-Framegen",
        "kind": "Upscaling and frame generation (DirectX 12)",
    },
    HELIXSR: {
        "name": "HelixSR",
        "plugin": "HelixSR Manager",
        "repo": "PeroTuncay/DeckyHelixSRManager",
        "kind": "DLSS and FSR 4 upscaling networks on GPUs without them",
    },
    MAKO: {
        "name": "MAKO",
        "plugin": "MAKO Decky",
        "repo": "eugeniosegala/MAKO",
        "kind": "Frame generation, scaling and shaders (Vulkan layer)",
    },
    # its status comes from multifg.fsr4injector (main.get_backends): it lives in the plugin's runtime folder
    FSR4INJECTOR: {
        "name": "FSR4 Injector",
        "plugin": "FSR4 Injector",
        "repo": "Rayekkk/FSR4Injector",
        "kind": "AMD's FSR 4.1 in games with FSR 3.1 or newer (DirectX 12)",
    },
    # its status comes from multifg.anrfg (main.get_backends): it lives in the plugin's runtime folder
    ANRFG: {
        "name": "ANR FG",
        "plugin": "Apex Neural Rendering",
        "repo": "apex-compute/ANR",
        "kind": "Neural frame generation in place of DLSS frame generation (DirectX 12)",
    },
}

# Files Decky Framegen's installer leaves in ~/fgmod; enough of them to tell a finished install apart
_OPTISCALER_REQUIRED = ("OptiScaler.dll", "OptiScaler.ini", "fgmod")
# HelixSR 1.5+ ships nvngx.dll, older releases amd_fidelityfx_dx12.dll; 2.0 has only its setup until it has run
_HELIXSR_DLLS = ("nvngx.dll", "amd_fidelityfx_dx12.dll", "helixsr-setup.sh")
_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}")


def optiscaler_status(home: Path) -> dict:
    path = home / "fgmod"
    installed = path.is_dir() and all((path / f).exists() for f in _OPTISCALER_REQUIRED)
    version = None
    if installed:
        try:
            version = (path / "version.txt").read_text().strip() or None
        except OSError:
            pass
    return {"installed": installed, "version": version, "path": str(path)}


def helixsr_releases(base: Path) -> list[str]:
    """Release tags downloaded into HelixSR Manager's folder (~/HelixSR/<tag>/), newest first."""
    tags = []
    try:
        for d in base.iterdir():
            if d.is_dir() and _TAG.fullmatch(d.name) and not d.name.endswith(".partial") and any((d / n).exists() for n in _HELIXSR_DLLS):
                tags.append(d.name)
    except OSError:
        pass
    return sorted(tags, key=_version_key, reverse=True)


def _version_key(tag: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", tag)[:4])


def helixsr_status(home: Path) -> dict:
    base = home / "HelixSR"
    tags = helixsr_releases(base)
    return {"installed": bool(tags), "version": tags[0] if tags else None, "path": str(base), "releases": tags}


def mako_status(home: Path) -> dict:
    wrapper = home / ".local" / "bin" / "mako-run"
    lossless = steam_library.is_installed(home, steam_library.LOSSLESS_SCALING_APPID)
    notes = []
    return {
        "installed": wrapper.exists(),
        "version": None,
        "path": str(wrapper),
        "lossless_scaling": lossless,
        "notes": notes,
    }


def all_status(home: Path) -> list[dict]:
    checks = {OPTISCALER: optiscaler_status, HELIXSR: helixsr_status, MAKO: mako_status}
    out = []
    for key, check in checks.items():
        try:
            status = check(home)
        except Exception as exc:  # one broken check shouldn't hide the others
            status = {"installed": False, "version": None, "error": str(exc)}
        out.append({"id": key, **UPSTREAM[key], **status})
    return out
