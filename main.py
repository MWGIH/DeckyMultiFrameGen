import asyncio
import inspect
import os
import re
import shlex
import time
from pathlib import Path

import decky

from mako_plugin.plugin import Plugin as MakoPlugin

from multifg import evolution, backends, game_files, helix_dlss, helix_fg, helix_opti, leftovers, mako_payload, shortcuts, steam_library, updates
from multifg.anrfg import ANRFG
from multifg.fsr4injector import FSR4Injector
from multifg.helixsr import OPTI_RELEASE, HelixSR
from multifg.opti_job import OptiInstallJob
from multifg import fsr4lite, fsr4overrides, ingame_fg, mako_scope, opti095, telemetry
from multifg.fps import FpsMonitor, Store as FpsStore
from multifg.reshade import RELEASE as RESHADE_RELEASE, ReShade, ReShadeError, find_anticheat
from multifg.optiscaler import FSR4_VARIANTS, OPTISCALER_ARCHIVE_ASSET, OptiScaler
from multifg.settings import Settings

HOME = Path(decky.DECKY_USER_HOME)
SETTINGS = Settings(Path(decky.DECKY_PLUGIN_SETTINGS_DIR) / "settings.json")
HELIXSR = HelixSR(HOME, Path(decky.DECKY_PLUGIN_RUNTIME_DIR), Path(decky.DECKY_PLUGIN_LOG_DIR), decky.DECKY_USER)
OPTISCALER = OptiScaler()
OPTI_JOB = OptiInstallJob(OPTISCALER)
# The Steam Deck's GPU is RDNA2: always Valve's FSR 4.1.1 build with RDNA2 settings, no choice offered
FSR4_VARIANT = "rdna2-valve-411-pre10"
OPTI_PLAIN_VARIANT = "rdna23-int8"   # per game, see _opti_variant
# games that only start with OptiScaler patched without the FSR 4.1.1 Deck files (seen on the Deck): the default there
OPTI_PLAIN_GAMES = {"4115450"}   # Phantom Blade Zero
MAKO = MakoPlugin()  # MAKO Decky's backend (vendored); its methods are exposed below as mako_<name>
FSR4 = FSR4Injector(Path(decky.DECKY_PLUGIN_RUNTIME_DIR), Path(decky.DECKY_PLUGIN_SETTINGS_DIR))
ANR = ANRFG(Path(decky.DECKY_PLUGIN_RUNTIME_DIR))
RESHADE = ReShade(Path(decky.DECKY_PLUGIN_RUNTIME_DIR) / "reshade")
# The game's own frame generation, as the user says it's set in the game (the plugin can't read in-game settings)
INGAME_FG = ["Off", "XeSS FG 2x", "XeSS FG 3x", "XeSS FG 4x", "FSR FG 2x", "DLSS FG 2x", "DLSS FG 3x", "DLSS FG 4x"]


def _mako_fg_label(appid: str) -> str:
    """What MAKO's Renderer applies in the running game, e.g. "MAKO 2x" or "MAKO adaptive up to 4x"."""
    service = MAKO.runtime_state_service
    status = service.get_status("", appid)
    for ctx in status.get("contexts") or []:
        if not service._belongs_to_app(ctx, appid):
            continue
        applied = ctx.get("applied") or {}
        # the setting, not whether it's generating right now: MAKO pauses frame generation while the menu is open
        if not applied.get("frame_generation_enabled"):
            return "MAKO FG off"
        if applied.get("adaptive"):
            target = applied.get("target_fps")
            return (f"MAKO adaptive up to {applied.get('adaptive_max_multiplier')}x"
                    + (f", {target} FPS target" if target else ""))
        return f"MAKO {applied.get('multiplier')}x"
    return ""


def _fps_capture() -> bool:
    """The "Measure FPS" switch, on by default."""
    return SETTINGS.load().get("fps_capture", True) is not False


_INGAME_SCANS: dict[str, dict] = {}   # appid -> last ingame_fg.scan result, with "at" (monotonic)
INGAME_RESCAN_S = 120.0


async def _ingame_detect(appid: str, fresh: bool = False) -> dict:
    """The game's own frame generation found in its settings files (multifg.ingame_fg). While the game runs only the
    files found before are read (every INGAME_RESCAN_S, so settings changed in the game show up); the search of the
    prefix and game folder waits until the game isn't running."""
    cached = _INGAME_SCANS.get(appid)
    if cached and not fresh and time.monotonic() - cached["at"] < INGAME_RESCAN_S:
        return cached
    running = bool(FPS.session and FPS.session.appid == appid)
    game = _game_record(appid)
    install = game["install_path"] if game and game.get("install_found") else None
    steamapps = [d for d in (steam_library.steamapps_dir(lib) for lib in steam_library.library_paths(HOME)) if d]
    known = SETTINGS.game_value(appid, "fg_config_files") or []
    result = await asyncio.to_thread(ingame_fg.scan, steamapps, appid, install, known, not running)
    if result["files"] and result["files"] != known:
        SETTINGS.set_game_value(appid, "fg_config_files", result["files"][:10])
    result["at"] = time.monotonic()
    _INGAME_SCANS[appid] = result
    return result


async def _ingame_label(appid: str) -> str:
    """"in game: XeSS FG 2x": the user's pick in the panel, else what the game's settings files say."""
    picked = SETTINGS.game_value(appid, "ingame_fg")
    if picked == "Off":
        return ""
    if picked in INGAME_FG:
        return f"in game: {picked}"
    found = (await _ingame_detect(appid)).get("guess")
    return f"in game: {found} (from its settings)" if found and found != "Off" else ""


_PLUGIN_FG: dict[str, str] = {}   # appid -> MAKO / HelixSR frame gen label, read when the menu is open


async def _plugin_fg_label(appid: str, choice: str) -> str:
    """MAKO's frame gen from its Renderer and HelixSR's if its switch is on. Both are only changed in the Quick Access
    Menu, so this is read when the game starts and while the menu is open, not all the time."""
    parts = []
    used = choice.split("+")
    if "mako" in used:
        mako = await asyncio.to_thread(_mako_fg_label, appid)
        if mako:
            parts.append(mako)
    if "helixsr" in used:
        game = await _for_game(appid, HELIXSR.game_status)
        folder = game.get("exe_folder") if game.get("current") == "scaler" else None
        if folder and await asyncio.to_thread(helix_fg.enabled, folder):
            parts.append("HelixSR FG")
    _PLUGIN_FG[appid] = " + ".join(parts)
    return _PLUGIN_FG[appid]


async def _fg_label(appid: str, choice: str) -> str:
    """The frame generation running in the game, for the FPS result: MAKO's and HelixSR's (read once, then while
    the menu is open), and the game's own (the panel's pick, or its settings files). "" when none is known."""
    plugin = _PLUGIN_FG.get(appid)
    if plugin is None:
        plugin = await _plugin_fg_label(appid, choice)
    parts = [plugin] if plugin else []
    ingame = await _ingame_label(appid)
    if "anrfg" in choice.split("+") and ANR.installed_in(SETTINGS.game_value(appid, "anr_dir")):
        # ANR FG replaces the game's DLSS frame generation, so it only runs while that is on in the game
        game_fg = ingame.removeprefix("in game: ")
        if game_fg.startswith("DLSS FG"):
            ingame = "ANR FG" + game_fg[len("DLSS FG"):]
        else:
            parts.append(f"ANR FG not running ({ingame or 'DLSS FG not on in the game'})")
            ingame = ""
    if ingame:
        parts.append(ingame)
    return " + ".join(parts)


# average output FPS per game and Use choice, kept only in the settings folder (nothing is sent anywhere)
FPS = FpsMonitor(FpsStore(Path(decky.DECKY_PLUGIN_SETTINGS_DIR) / "fps.json"), decky.DECKY_USER,
                 lambda m: decky.logger.warning(m), _fg_label)


async def _share_fps(summary: dict | None, device: str = "") -> None:
    """Share FPS results (off unless switched on): a finished session's average, plus any kept from offline times."""
    try:
        sent = await asyncio.to_thread(telemetry.share_fps, SETTINGS, summary, device, decky.DECKY_PLUGIN_VERSION)
        if sent:
            decky.logger.info(f"FPS sharing: sent {sent} result(s)")
    except Exception as exc:
        decky.logger.warning(f"FPS sharing: {exc}")


def _on_fps_finished(summary: dict, device: str) -> None:
    if telemetry.fps_sharing(SETTINGS)["share"]:
        asyncio.get_event_loop().create_task(_share_fps(summary, device))


FPS.on_finish = _on_fps_finished
updates.use_cache_file(Path(decky.DECKY_PLUGIN_RUNTIME_DIR) / "github-api-cache.json")
_APPID = re.compile(r"\d{1,10}")


def _valid_appid(appid) -> str:
    appid = str(appid)
    if not _APPID.fullmatch(appid):
        raise ValueError(f"Invalid app id: {appid!r}")
    return appid


def _game_record(appid) -> dict | None:
    """A Steam game (from its appmanifest) or a non-Steam game added to Steam (from its shortcut, with the folder the
    user chose in the panel if any): {appid, name, install_path, install_found, non_steam, ...}; None if neither."""
    appid = _valid_appid(appid)
    matches = steam_library.installed_games(HOME, appid)
    if matches:
        return {**matches[0], "non_steam": False}
    sc = shortcuts.find(HOME, appid)
    return shortcuts.record(HOME, sc, SETTINGS.game_value(appid, "folder")) if sc else None


def _learn_evolution_folder(appid: str, game: dict | None, running: list[str], choice: str) -> bool:
    """A Digital Extremes game (Soulframe) whose launcher downloaded the game outside the folder found: once its
    <Game>.x64.exe runs, its folder is kept as the game's folder (only while nothing is patched into the game)."""
    if not game or not game.get("non_steam") or game.get("folder_source") == "picked" or not game["install_found"]:
        return False
    folder = game["install_path"]
    if not shortcuts.is_evolution_public(folder) or shortcuts.has_evolution_exe(folder):
        return False
    if choice not in ("none", "mako"):
        return False
    sc = shortcuts.find(HOME, appid)
    drive_c = shortcuts.prefix_drive_c(sc) if sc else None
    for entry in running:
        exe = game_files.exe_path(entry) or ""
        low = exe.lower()
        if not low.endswith(".x64.exe") or "\\downloaded\\public\\" not in low:
            continue
        linux = shortcuts.wine_to_linux(exe, drive_c)
        found = os.path.dirname(linux) if linux else None
        if found and os.path.isdir(found) and os.path.normpath(found) != os.path.normpath(folder):
            SETTINGS.set_game_value(appid, "folder", os.path.normpath(found))
            decky.logger.info(f"{game['name']}: running {exe}, game folder is now {found}")
            return True
    return False


def _note_evolution_args(appid: str, game: dict | None, running: list[str]) -> None:
    """While a Digital Extremes game runs started by its launcher, keeps the arguments the launcher gave it, for
    starting it without the launcher (see evolution)."""
    if not game or not game.get("non_steam") or not game["install_found"]:
        return
    exe = evolution.game_exe(game["install_path"])
    if not exe:
        return
    for entry in running:
        path = shortcuts.wine_to_linux(game_files.exe_path(entry) or "", None)
        if path and os.path.normpath(path) == os.path.normpath(exe) and "-relaunch:" in entry:
            args = evolution.args_from_running(entry)
            if args and SETTINGS.game_value(appid, "direct_args") != args:
                SETTINGS.set_game_value(appid, "direct_args", args)


def _direct_start(appid: str, backend: str, options: str) -> str:
    """Launch options for a Digital Extremes game started by its launcher: with a choice that puts DLLs into the game
    (OptiScaler, HelixSR, FSR4 Injector) the game is started without the launcher, which would delete them; else
    with it again."""
    sc = shortcuts.find(HOME, appid) if int(appid) >= 0x80000000 else None
    if not evolution.launcher_shortcut(sc):
        return options
    game = _game_record(appid)
    exe = evolution.game_exe(game["install_path"]) if game and game["install_found"] else None
    if exe and not shortcuts.is_evolution_public(game["install_path"]):
        exe = None   # a Digital Extremes game's folder is .../Downloaded/Public
    needs = bool(set(backend.split("+")) & {"optiscaler", "helixsr", "fsr4injector", "anrfg"})
    if needs and exe:
        wrapper = evolution.write_wrapper(HOME)
        return evolution.with_wrapper(options, wrapper, exe, SETTINGS.game_value(appid, "direct_args") or "")
    return evolution.without_wrapper(options) if evolution.has_wrapper(options) else options


def _non_steam_games() -> list[dict]:
    """The non-Steam games in Steam that belong in the game picker (see shortcuts.listed)."""
    out = []
    for sc in shortcuts.all_shortcuts(HOME):
        picked = SETTINGS.game_value(sc["appid"], "folder")
        if shortcuts.listed(HOME, sc, picked):
            out.append(shortcuts.record(HOME, sc, picked))
    return out


def _all_games() -> list[dict]:
    """Installed Steam games and the non-Steam games whose folder is known."""
    return [g for g in steam_library.installed_games(HOME) + _non_steam_games() if g["install_found"]]


def _game_folder(appid) -> str:
    """The install folder of an installed game (Steam or non-Steam), or ValueError."""
    game = _game_record(appid)
    if not game or not game["install_found"]:
        raise ValueError("Choose the game's folder first" if game and game.get("non_steam")
                         else "This game isn't installed")
    return game["install_path"]


def _opti_record(appid):
    try:
        return _game_record(appid)
    except ValueError:
        return None


# Decky Framegen's code finds games by their appmanifest only: non-Steam games come from their shortcut
OPTISCALER._game_record = _opti_record


_OVERRIDES = re.compile(r'\bWINEDLLOVERRIDES=("[^"]*"|\S*)\s*')


# MAKO's launcher, with the MAKO_PROFILE that keeps MAKO out of a game's launcher in front of it (multifg/mako_scope.py)
_MAKO_RUNNER = re.compile(rf"""(?:{mako_scope.ASSIGNMENT_RE})?"""
                          r"""(?:'[^']*mako-(?:run|launch)'|"[^"]*mako-(?:run|launch)"|\S*mako-(?:run|launch))\s+""")


def _tidy(rest: str) -> str:
    rest = rest.strip()
    if rest == "%command%":
        return ""
    # "%command% -dx12" means the same to Steam as "-dx12"
    return rest[len("%command% "):] if rest.startswith("%command% ") and "%command%" not in rest[10:] else rest


def _without_overrides(options: str) -> str:
    """Launch options without a WINEDLLOVERRIDES=... (like withoutOverrides in src/launchOptions.ts)."""
    return _tidy(_OVERRIDES.sub("", options))


def _with_overrides(options: str, wanted: str) -> str:
    """Launch options with wanted's WINEDLLOVERRIDES=... in front (like withOverrides in src/launchOptions.ts)."""
    m = _OVERRIDES.search(wanted or "")
    if not m:
        return options
    rest = _OVERRIDES.sub("", options or "").strip()
    return f"{m.group(0).strip()} {rest if '%command%' in rest else f'%command% {rest}'.strip()}"


def _without_mako(options: str) -> str:
    """Launch options without MAKO's launcher (~/.local/bin/mako-run) in front of %command%."""
    return _tidy(_MAKO_RUNNER.sub("", options))


def _mako_runner() -> str:
    return MAKO.installation_service.get_launch_script_path()


def _mako_game_only(appid) -> dict | None:
    """The game's entry in mako_scope.GAMES when it starts through a launcher MAKO must keep out of (XIVLauncher for
    FINAL FANTASY XIV), else None."""
    if appid is None or appid == "":
        return None
    try:
        appid = _valid_appid(appid)
    except ValueError:
        return None
    sc = shortcuts.find(HOME, appid) if int(appid) >= 0x80000000 else None
    return mako_scope.game_for(appid, sc)


def _mako_game_profile(appid: str, game: dict) -> None:
    """MAKO's profile for a game in mako_scope.GAMES set to match the game's executable (logged, never raised: the
    launch options are right either way and MAKO's own panel can still make the profile)."""
    try:
        record = _game_record(appid)
        r = mako_scope.ensure_profile(MAKO.configuration_service, appid, (record or {}).get("name") or "", game)
        if not r.get("ok"):
            decky.logger.warning(f"MAKO profile for {appid}: {r.get('error')}")
        elif r.get("changed"):
            decky.logger.info(f"MAKO profile {r.get('profile')} for {appid} now matches {game['processes']}")
    except Exception:
        decky.logger.exception(f"MAKO profile for {appid}")


def _with_mako(options: str, appid=None) -> str:
    """MAKO's launcher put in front of %command%, keeping everything else the game had. For a game whose launcher
    MAKO must keep out of (mako_scope.GAMES), with the MAKO_PROFILE that does that, and the game's MAKO profile set to
    match the game's executable."""
    runner = shlex.quote(_mako_runner())
    game = _mako_game_only(appid)
    if game:
        runner = f"{mako_scope.ASSIGNMENT} {runner}"
        _mako_game_profile(str(appid), game)
    base = _without_mako(options)
    if "%command%" in base:
        return base.replace("%command%", f"{runner} %command%", 1)
    return f"{runner} %command% {base}".strip()


def _mako_for_choice(choice: str, launch: str, appid=None) -> str:
    """Launch options with MAKO's launcher only when the game choice has MAKO (and MAKO is installed to start it)."""
    if "mako" not in choice.split("+"):
        return _without_mako(launch) if _MAKO_RUNNER.search(launch + " ") else launch
    return _with_mako(launch, appid) if Path(_mako_runner()).is_file() else launch


async def _clear_game(appid: str, folder: str, keep: str, launch: str) -> dict:
    """Removes every backend not in keep (a game choice, e.g. "optiscaler+mako") from the game, since they would
    conflict (OptiScaler and HelixSR use the same DLL slot), and puts MAKO's launcher in the launch options when keep
    has MAKO. Returns {ok, removed: [names], launch_options: what they become, or None if unchanged} or {ok: False}."""
    keeps = set(keep.split("+"))
    removed, new_launch = [], launch
    # ANR FG brings its own OptiScaler under a proxy DLL name, in the same slot as OptiScaler and HelixSR Scaler
    anr_dir = SETTINGS.game_value(appid, "anr_dir")
    # HelixSR's HLX FSR 4 inside ANR FG's OptiScaler goes unless the game keeps both
    if not {"anrfg", "helixsr"} <= keeps and anr_dir and Path(anr_dir, helix_opti.MOD_DIR).exists():
        await asyncio.to_thread(helix_opti.uninstall, anr_dir)
        removed.append("HelixSR (in ANR FG)")
    if "anrfg" not in keeps and ANR.installed_in(anr_dir):
        ANR.remove_fakenvapi(anr_dir)
        r = await asyncio.to_thread(ANR.uninstall, anr_dir)
        if not r.get("ok"):
            return {"ok": False, "error": f"Couldn't remove ANR FG: {r.get('error')}"}
        SETTINGS.clear_game_value(appid, "anr_dir")
        removed.append("ANR FG")
        new_launch = _without_overrides(new_launch)
    # FSR4 Injector's DLLs sit next to the game's FSR 3.1 DLL, which HelixSR's drop-in replaces
    if "fsr4injector" not in keeps and await asyncio.to_thread(FSR4.enabled, int(appid)):
        r = await asyncio.to_thread(FSR4.disable, int(appid), new_launch)
        removed.append("FSR4 Injector")
        new_launch = r["launch_options"] if r["launch_options"] is not None else new_launch
    in_opti = {"optiscaler", "helixsr"} <= keeps
    if not in_opti:
        target = await _opti_target(appid)
        if target and (await asyncio.to_thread(helix_opti.status, target))["installed"]:
            await asyncio.to_thread(helix_opti.uninstall, target)
            removed.append("HelixSR (in OptiScaler)")
    # also a patch whose OptiScaler DLL has gone (target_dir comes with any Framegen marker)
    if "optiscaler" not in keeps and (await OPTISCALER.get_game_status(appid)).get("target_dir"):
        r = await OPTISCALER.unpatch_game(appid)
        if r.get("status") != "success":
            return {"ok": False, "error": f"Couldn't remove OptiScaler: {r.get('message')}"}
        removed.append("OptiScaler")
        new_launch = r.get("launch_options") or ""
    # HelixSR's own install (FSR drop-in or HelixSR Scaler) goes when HelixSR runs inside OptiScaler (or ANR FG's) instead
    if ("helixsr" not in keeps or in_opti or "anrfg" in keeps) and HELIXSR.active():
        helix = await asyncio.to_thread(HELIXSR.game_status, folder)
        if helix.get("installed"):
            r = await asyncio.to_thread(_uninstall_helix, folder, helix)
            if not r.get("ok"):
                return {"ok": False, "error": f"Couldn't remove HelixSR: {r.get('error')}"}
            removed.append("HelixSR")
            if helix.get("current") == "scaler":
                new_launch = _without_overrides(new_launch)
    if not keeps & {"optiscaler", "helixsr"} and not ANR.installed_in(SETTINGS.game_value(appid, "anr_dir")):
        left = await asyncio.to_thread(_sweep_leftovers, appid)
        if left:
            decky.logger.info(f"Leftovers cleaned in {appid}: {left}")
            removed.append("leftover OptiScaler/HelixSR files")
    if "mako" not in keeps and _MAKO_RUNNER.search(new_launch + " "):
        removed.append("MAKO")
    new_launch = _mako_for_choice(keep, new_launch, appid)
    return {"ok": True, "removed": removed,
            "launch_options": new_launch if new_launch != launch else None}


def _uninstall_helix(folder: str, status: dict) -> dict:
    """HelixSR out of the game with its own removal, then any of the game's files it kept aside and didn't put back
    restored (and those backups deleted)."""
    r = HELIXSR.uninstall_game(folder)
    if r.get("ok"):
        if status.get("exe_folder"):
            helix_fg.cleanup(status["exe_folder"])
        restored = []
        for d in leftovers.helix_backup_folders(Path(folder), status.get("exe_folder")):
            restored += leftovers.restore_helix_backups(d)
        if restored:
            decky.logger.info(f"HelixSR backups restored in {folder}: {restored}")
    return r


# a game's "FSR 4 files" for OptiScaler (settings games[appid].opti_fsr4) -> the variant it's patched with
OPTI_FSR4_FILES = {
    "deck": FSR4_VARIANT,
    "lite": fsr4lite.VARIANT,
    "lossy": fsr4overrides.BY_FILES["lossy"]["id"],
    "lite-lossy": fsr4overrides.BY_FILES["lite-lossy"]["id"],
    "opti095": opti095.VARIANT,
    "plain": OPTI_PLAIN_VARIANT,
}
# options that need an upscaler OptiScaler can take over + DirectX 12 (same gate as AMD Lite)
OPTI_FSR4_LITE_LIKE = {"lite", "lite-lossy", "opti095"}


def _opti_variant(appid: str) -> str:
    """The FSR 4 files OptiScaler is patched in with: Decky Framegen's Valve RDNA2 4.1.1 build; AMD Lite; Cyboman
    Lossy/Lite Lossy builds; or stock OptiScaler 0.9.4 with FSR 4.0.2c."""
    return OPTI_FSR4_FILES[_opti_fsr4(appid)]


def _lite_unfit(appid: str) -> str | None:
    """Why FSR 4.1.2 Lite can't work in the game (no upscaler OptiScaler can take over, or not DirectX 12), or None
    when it can or the game's files can't be read."""
    game = _game_record(appid)
    if not game or not game.get("install_found"):
        return None
    found = game_files.detect(game["install_path"])
    if found is not None and not found & set(game_files.LITE_NEEDS):
        return game_files.lite_unfit(found, None)
    exe = None
    try:
        exe = OPTISCALER._guess_patch_target(game)[1]
    except Exception:
        decky.logger.exception("FSR 4.1.2 Lite: game exe")
    return game_files.lite_unfit(found, game_files.uses_dx12(game["install_path"], str(exe) if exe else None))


def _opti_fsr4(appid: str) -> str:
    files = SETTINGS.game_value(appid, "opti_fsr4")
    if files in OPTI_FSR4_FILES:
        return files
    return "plain" if _opti_plain(appid) else "deck"


def _opti_plain(appid: str) -> bool:
    return bool(SETTINGS.game_value(appid, "opti_plain", appid in OPTI_PLAIN_GAMES))


def _is_non_steam(appid: str) -> bool:
    try:
        game = _game_record(appid)
    except ValueError:
        return False
    return bool(game and game.get("non_steam"))


def _opti_launch(appid: str, managed: str, launch: str) -> str:
    """OptiScaler's launch options. Decky Framegen's replace whatever the game had; a non-Steam shortcut's launch options
    can be what starts the game (Heroic's "run com.heroicgameslauncher.hgl ... heroic://launch/..."), so there
    OptiScaler's settings go in front of them instead."""
    if not managed or not _is_non_steam(appid):
        return managed
    prefix = managed.split("%command%", 1)[0].strip()
    rest = re.sub(r"(^|\s)SteamDeck=\S*", " ", _OVERRIDES.sub("", launch or "")).strip()
    if "%command%" not in rest:
        rest = f"%command% {rest}".strip()
    return f"{prefix} {rest}".strip()


async def _auto_patch_opti(appid: str, dll_name: str, launch: str, keep: str) -> dict:
    """OptiScaler patched into a game just set to a choice with it: with the proxy DLL the game was last patched with,
    else dll_name (the panel's default for the game). Returns {ok, error?, dll_name, launch_options}."""
    known = None
    if not SETTINGS.game_value(appid, "opti_dll") and _is_non_steam(appid):
        game = _game_record(appid)
        known = game_files.default_proxy_dll(game["install_path"]) if game and game.get("install_found") else None
    dll = SETTINGS.game_value(appid, "opti_dll") or known or dll_name or "dxgi.dll"
    result = await OPTISCALER.patch_game(appid, dll, _without_mako(launch), _opti_variant(appid))
    if result.get("status") != "success":
        return {"ok": False, "error": result.get("message") or "Patching failed"}
    SETTINGS.set_game_value(appid, "opti_dll", dll)
    options = _opti_launch(appid, result.get("launch_options") or "", _without_mako(launch))
    if "mako" in keep.split("+") and Path(_mako_runner()).is_file():
        options = _with_mako(options, appid)
    return {"ok": True, "dll_name": dll, "launch_options": options}


async def _auto_install_helix(appid: str, folder: str, launch: str) -> dict | None:
    """Puts HelixSR in a game just set to HelixSR: HelixSR Scaler where the game can take it, else HelixSR's own pick.
    None when it's already in or HelixSR can't tell. In a game with anti-cheat it isn't put in: the result says so
    (ok False, skipped "anticheat") so the panel can tell the user straight away, and Game options offers it."""
    try:
        status = game_files.helix_ways(appid, await asyncio.to_thread(HELIXSR.game_status, folder))
    except Exception:
        decky.logger.exception("HelixSR status")
        return None
    if not status.get("ok") or not status.get("found") or status.get("installed"):
        return None
    if status.get("anticheat"):
        return {"ok": False, "skipped": "anticheat", "anticheat": list(status["anticheat"]),
                "error": f"the game uses {', '.join(status['anticheat'])}, so HelixSR isn't put in by itself. "
                         "To use it anyway, open Game options and press Install HelixSR (changing game files can get "
                         "you banned online)."}
    ways = status.get("ways") or []
    route = "scaler" if "scaler" in ways else status.get("route")
    if route not in ways:
        return None
    try:
        result = await asyncio.to_thread(HELIXSR.install_game, folder, route)
    except Exception as exc:
        decky.logger.exception("HelixSR install")
        result = {"ok": False, "error": str(exc)}
    return {**result, "route": result.get("route") or route}


def _fsr4_backend() -> dict:
    """FSR4 Injector's line in Backends: installed once its release is unpacked and AMD's library is fetched."""
    st = FSR4.status()
    notes = []
    gpu = st["gpu"]
    if st["unpacked"] and gpu:
        model = gpu.get("model_name") or "none: games stay on FSR 3"
        notes.append(f"GPU {gpu.get('arch')}: FSR 4 model {model}"
                     + ("" if gpu.get("verified") or not gpu.get("model") else " (beta: not yet confirmed by FSR4 Injector's author)"))
    elif st["unpacked"]:
        notes.append("No AMD GPU found: FSR 4 can't run here")
    if st["unpacked"] and not st["dll_ready"]:
        notes.append("AMD's FSR 4 library isn't downloaded yet")
    if st["recipe"] and st["dll_ready"]:
        notes.append(f"AMD FSR {st['recipe']['fsr']} from {st['recipe']['driver']}")
    return {"installed": st["ready"], "version": st["version"], "path": str(FSR4.base), "notes": notes}


def _sweep_leftovers(appid: str) -> list[str]:
    """leftovers.sweep in the folder OptiScaler and HelixSR go into (the game's .exe folder)."""
    game = OPTISCALER._game_record(appid)
    if not game or not Path(game["install_path"]).is_dir():
        return []
    target, _ = OPTISCALER._guess_patch_target(game)
    return leftovers.sweep(target, Path(HOME) / "fgmod")


async def _opti_target(appid: str) -> str | None:
    """The folder OptiScaler is patched into in this game, or None."""
    st = await OPTISCALER.get_game_status(appid)
    return st.get("target_dir") if st.get("patched") else None


def _helix_fg_blocked(appid: str, game: dict) -> str | None:
    """Why HelixSR's frame generation can't be switched on in this game, or None: it spoofs an NVIDIA GPU, which
    anti-cheat may flag, and with MAKO in the game's choice MAKO generates the frames (two frame generators must not
    run together)."""
    if game.get("anticheat"):
        return (f"Not in games with anti-cheat ({', '.join(game['anticheat'])}): it makes the game see an NVIDIA GPU, "
                "which can get you banned online.")
    if "mako" in SETTINGS.game_choice(appid).split("+"):
        return "Not with MAKO: MAKO does the frame generation in this game."
    return None


async def _opti_frame_generation_off(appid: str, helix: dict | None = None) -> None:
    """With MAKO in the game, OptiScaler's frame generation goes off: in the OptiScaler Decky Framegen put in, and in
    HelixSR Scaler (an OptiScaler build next to the game's .exe)."""
    try:
        target = await _opti_target(appid)
        if target:
            await asyncio.to_thread(helix_opti.frame_generation_off, target)
        if helix is None:
            try:
                helix = await _for_game(appid, HELIXSR.game_status)
            except Exception:
                helix = {}
        if helix.get("current") == "scaler" and helix.get("exe_folder"):
            # HelixSR's frame generation goes back off first, so its spoofing settings are restored too
            if await asyncio.to_thread(helix_fg.enabled, helix["exe_folder"]):
                await asyncio.to_thread(helix_fg.switch, helix["exe_folder"], False)
            await asyncio.to_thread(helix_opti.frame_generation_off, helix["exe_folder"])
    except Exception:
        decky.logger.exception("OptiScaler frame generation off")


async def _add_helix_to_opti(appid: str) -> dict:
    target = await _opti_target(appid)
    if not target:
        return {"ok": False, "error": "Patch the game with OptiScaler first."}
    tag = await asyncio.to_thread(HELIXSR.opti_release)
    if not tag:
        return {"ok": False, "needs": OPTI_RELEASE,
                "error": f"OptiScaler needs HelixSR {OPTI_RELEASE}: HelixSR 2.0 and newer only run in their own HelixSR Scaler."}
    return await asyncio.to_thread(helix_opti.install, HELIXSR.release_dir(tag), target, tag)


def _add_helix_to_anr(appid: str) -> dict:
    """HLX FSR 4 (HelixSR 3.x's FSR drop-in) into ANR FG's OptiScaler as its FSR 3.X upscaler."""
    target = SETTINGS.game_value(appid, "anr_dir")
    if not ANR.installed_in(target):
        return {"ok": False, "error": "ANR FG isn't in this game."}
    tag = HELIXSR.hlx_release()
    if not tag:
        return {"ok": False, "error": "Needs HelixSR 3.3 or newer (HLX FSR 4). Update HelixSR in Backends."}
    return helix_opti.install(HELIXSR.release_dir(tag), target, tag, HELIXSR.hlx_dll(tag))


async def _opti_ini_targets(appid: str) -> set[str]:
    """Every folder the game has an OptiScaler from the plugin in: Decky Framegen's OptiScaler, ANR FG's, and HelixSR
    Scaler's (next to the game's .exe). Folders without an OptiScaler.ini are left out by the callers."""
    targets = {await _opti_target(appid), SETTINGS.game_value(appid, "anr_dir")}
    game = OPTISCALER._game_record(appid)
    if game and Path(game["install_path"]).is_dir():
        try:
            targets.add(str(OPTISCALER._guess_patch_target(game)[0]))
        except Exception:
            pass
    return {t for t in targets if t}


def _reshade_blocked(appid: str) -> str | None:
    """Why Load ReShade can't be on in this game, or None: ReShade can be flagged by anti-cheat online."""
    game = OPTISCALER._game_record(appid)
    if not game or not Path(game["install_path"]).is_dir():
        return None
    found = find_anticheat(game["install_path"])
    if found:
        return f"Not in games with anti-cheat ({', '.join(found)}): ReShade can get you banned online."
    return None


def _apply_reshade_sync(appid: str, targets: set[str]) -> list[str]:
    """The game's Load ReShade switch in each OptiScaler it has from the plugin. Returns the folders it's on in."""
    want = bool(SETTINGS.game_value(appid, "reshade", False)) and not _reshade_blocked(appid)
    done = []
    for t in targets:
        if not (Path(t) / helix_opti.INI).is_file():
            continue
        if want:
            if not RESHADE.ready():
                RESHADE.fetch()
            if RESHADE.enable(t) != "no-optiscaler":
                done.append(t)
        else:
            RESHADE.disable(t)
    return done


async def _apply_reshade(appid: str) -> list[str]:
    try:
        return await asyncio.to_thread(_apply_reshade_sync, appid, await _opti_ini_targets(appid))
    except Exception:
        decky.logger.exception(f"ReShade in {appid}")
        return []


async def _apply_opti_prefs(appid: str) -> None:
    """The plugin's OptiScaler settings that a new or repatched OptiScaler.ini needs again: the start-up message and
    Load ReShade."""
    if SETTINGS.hide_opti_splash():
        await _apply_splash(appid)
    await _apply_reshade(appid)


async def _apply_splash(appid: str) -> int:
    """The Hide OptiScaler's start-up message switch, in every OptiScaler.ini the game has from the plugin: Decky
    Framegen's OptiScaler, ANR FG's, and HelixSR Scaler's (next to the game's .exe). Returns how many were set."""
    hide = SETTINGS.hide_opti_splash()
    targets = await _opti_ini_targets(appid)
    done = 0
    for t in targets - {None, ""}:
        if await asyncio.to_thread(helix_opti.splash_off, t, hide):
            done += 1
    return done


async def _apply_splash_all() -> int:
    done = 0
    for appid in SETTINGS.load().get("games", {}):
        try:
            done += await _apply_splash(appid)
            if SETTINGS.game_value(appid, "reshade", False):
                await _apply_reshade(appid)   # an OptiScaler.ini replaced since (HelixSR update, by hand) gets it again
        except Exception:
            decky.logger.exception(f"OptiScaler start-up message in {appid}")
    return done


def _anr_target(appid: str) -> str | None:
    """The folder ANR FG is in for the game, else where it would go (the game's .exe folder, as for OptiScaler)."""
    known = SETTINGS.game_value(appid, "anr_dir")
    if ANR.installed_in(known):
        return known
    game = OPTISCALER._game_record(appid)
    if not game or not Path(game["install_path"]).is_dir():
        return None
    return str(OPTISCALER._guess_patch_target(game)[0])


def _anr_games() -> list[str]:
    """App ids of the games ANR FG is in."""
    games = SETTINGS.load().get("games", {})
    return sorted(a for a, g in games.items() if ANR.installed_in(g.get("anr_dir")))


def _anr_on(appid: str, launch: str) -> dict:
    """ANR FG into the game; launch_options get its WINEDLLOVERRIDES in front."""
    target = _anr_target(appid)
    if not target:
        return {"ok": False, "error": "This game isn't installed"}
    # ANR's installer refuses while another OptiScaler folder is in the game (seen in Hogwarts Legacy after HelixSR
    # Scaler): one left behind once nothing else is patched in is swept first
    t = Path(target)
    if ((t / leftovers.OPTI_FOLDER).is_dir() and not leftovers.anr_owned(t / leftovers.OPTI_FOLDER)
            and not (t / leftovers.opti.MARKER_FILENAME).exists() and not (t / "HelixSR-Scaler.files").exists()):
        left = leftovers.sweep(t, Path(HOME) / "fgmod")
        decky.logger.info(f"Leftovers cleaned before ANR FG in {appid}: {left}")
    # a game whose anti-cheat refuses dxgi.dll (Silver Palace) gets the proxy name OptiScaler works under there
    known = None
    if _is_non_steam(appid):
        game = _game_record(appid)
        known = game_files.default_proxy_dll(game["install_path"]) if game and game.get("install_found") else None
    r = ANR.install(target, known)
    if r.get("ok"):
        ANR.add_fakenvapi(target, Path(HOME) / "fgmod")
        SETTINGS.set_game_value(appid, "anr_dir", target)
        r["launch_options"] = _with_overrides(launch or "", f"{r['overrides']} %command%")
    return r


def _anr_refresh_games() -> int:
    """After an update: the new ANR FG into every game it is in (install.sh again keeps the game's nr_fg.ini)."""
    done = 0
    for appid in _anr_games():
        try:
            if ANR.install(SETTINGS.game_value(appid, "anr_dir")).get("ok"):
                done += 1
                ANR.add_fakenvapi(SETTINGS.game_value(appid, "anr_dir"), Path(HOME) / "fgmod")
                # its install.sh put its own OptiScaler.ini back: HLX FSR 4 goes into it again
                if SETTINGS.game_choice(appid) == backends.ANRFG_HELIXSR:
                    _add_helix_to_anr(appid)
                if SETTINGS.hide_opti_splash():
                    helix_opti.splash_off(SETTINGS.game_value(appid, "anr_dir"), True)
                _apply_reshade_sync(appid, {SETTINGS.game_value(appid, "anr_dir")})
        except Exception:
            decky.logger.exception(f"ANR FG refresh in {appid}")
    return done


def _anr_backend() -> dict:
    st = ANR.status(_anr_games())
    notes = []
    if st["ready"]:
        notes.append("Beta. Runs in place of DLSS frame generation: only in DirectX 12 games that offer it")
    return {"installed": st["ready"], "version": st["version"], "path": str(ANR.base), "notes": notes}


GAME_UPDATE_POLL_S = 30
GAME_UPDATE_RETRY_S = 600   # after a failed repatch (logged), the next try
_repatch_failed: dict[str, float] = {}
# games Steam was seen updating or verifying (appmanifest not settled) since their last check: a verify keeps the
# buildid and update time, so this is how it's told apart from a mod put in by hand
_steam_busy: set[str] = set()


async def _repatch_updated_games() -> list[str]:
    """OptiScaler back in every game with it chosen that Steam has updated or verified since it was patched (the
    update puts the game's new files over OptiScaler's, so the game broke until it was unpatched and patched again).
    Waits while Steam is still busy with the game or it's running. Returns the names of the games patched again."""
    done = []
    for appid in SETTINGS.games_using("optiscaler"):
        try:
            game = _opti_record(appid)
            if game and not game.get("settled", True):
                _steam_busy.add(appid)
            if not game or not game.get("install_found") or not game.get("settled", True):
                continue
            if time.monotonic() - _repatch_failed.get(appid, -GAME_UPDATE_RETRY_S) < GAME_UPDATE_RETRY_S:
                continue
            result = await OPTISCALER.refresh_after_game_update(appid, _opti_variant(appid), appid in _steam_busy)
            if result and result.get("status") == "waiting":
                continue   # the game is running: Steam's update is still remembered for later
            _steam_busy.discard(appid)
            if not result:
                continue
            if result.get("status") == "success":
                _repatch_failed.pop(appid, None)
                done.append(game["name"])
                await _apply_opti_prefs(appid)
                await decky.emit("multifg_game_repatched", game["name"])
            else:
                _repatch_failed[appid] = time.monotonic()
                decky.logger.error(f"OptiScaler again after {game['name']} updated: {result.get('message')}")
        except Exception:
            decky.logger.exception(f"game update check for {appid}")
    return done


async def _watch_game_updates() -> None:
    while True:
        await _repatch_updated_games()
        await asyncio.sleep(GAME_UPDATE_POLL_S)


INSTALL_PING_DELAY_S = 20


async def _install_ping(delay: float = 0) -> None:
    """The anonymous install count's ping, sent only on a new install or a version change."""
    try:
        if delay:
            await asyncio.sleep(delay)
        if await asyncio.to_thread(telemetry.ping_if_needed, SETTINGS, decky.DECKY_PLUGIN_VERSION):
            decky.logger.info("install count: sent")
        if delay:
            await _share_fps(None)   # FPS results kept while offline, if sharing is on
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        decky.logger.warning(f"install count: {exc}")


async def _for_game(appid, work):
    """Runs work(folder) off the event loop for an installed game; errors come back as {ok: False, error}."""
    try:
        folder = _game_folder(appid)
        return await asyncio.to_thread(work, folder)
    except Exception as exc:
        decky.logger.exception("game action")
        return {"ok": False, "error": str(exc)}


class Plugin:
    async def get_backends(self) -> list[dict]:
        out = backends.all_status(HOME)
        # the release games get (the newest whose setup finished), not just the newest folder that looks like one
        active = await asyncio.to_thread(HELIXSR.active)
        for b in out:
            if b["id"] == backends.HELIXSR and active:
                b.update(installed=True, version=active)
                if not await asyncio.to_thread(HELIXSR.ready, active) \
                        and await asyncio.to_thread(HELIXSR.hlx_prebuilt, active):
                    b["notes"] = ["Not built (Build HelixSR is off): FSR drop-in (HLX FSR 4) only",
                                  *(b.get("notes") or [])]
            # MAKO's optional LSFG models need Lossless Scaling's DLL: found the way MAKO looks for it (any Steam library)
            if b["id"] == backends.MAKO:
                try:
                    found = (await MAKO.check_lossless_scaling_dll("")).get("detected")
                    b["lossless_scaling"] = bool(found) or b.get("lossless_scaling", False)
                except Exception:
                    decky.logger.exception("Lossless Scaling check")
            # MAKO's launcher can be there without the MAKO Renderer it starts (removed, or a partial install)
            if b["id"] == backends.MAKO and b.get("installed"):
                b["version"] = updates.MAKO_VENDORED   # MAKO Decky's controls this plugin carries
                try:
                    r = await MAKO.check_mako_installed()
                    b["renderer_installed"] = bool(r.get("installed"))
                    have, want = r.get("installed_engine_version"), r.get("expected_engine_version")
                    if r.get("installed"):
                        line = f"MAKO Renderer {have or 'installed (version unknown)'}"
                        if r.get("engine_update_required") and want:
                            line += f": {want} is available, update it under Check for updates"
                        b["notes"] = [line, *(b.get("notes") or [])]
                except Exception:
                    decky.logger.exception("MAKO Renderer check")
        out.append({"id": backends.FSR4INJECTOR, **backends.UPSTREAM[backends.FSR4INJECTOR],
                    **await asyncio.to_thread(_fsr4_backend)})
        out.append({"id": backends.ANRFG, **backends.UPSTREAM[backends.ANRFG], **await asyncio.to_thread(_anr_backend)})
        return out

    async def plugin_version(self) -> str:
        """This plugin's version as Decky loaded it (a test build reads e.g. 0.9.0-test.64)."""
        return decky.DECKY_PLUGIN_VERSION

    async def list_installed_games(self) -> dict:
        try:
            libraries = await asyncio.to_thread(steam_library.library_paths, HOME)
            decky.logger.info(f"Steam libraries: {', '.join(map(str, libraries))}")
            games = [{"appid": g["appid"], "name": g["name"]}
                     for g in steam_library.installed_games(HOME) if g["install_found"]]
            # non-Steam games, also those whose folder hasn't been chosen yet (it's chosen in the panel)
            extra = await asyncio.to_thread(_non_steam_games)
            games += sorted(({"appid": g["appid"], "name": g["name"], "non_steam": True} for g in extra),
                            key=lambda g: g["name"].lower())
            return {"ok": True, "games": games}
        except Exception as exc:
            decky.logger.error(f"list_installed_games: {exc}")
            return {"ok": False, "message": str(exc), "games": []}

    async def get_game(self, appid: str) -> dict:
        try:
            appid = _valid_appid(appid)
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        game = await asyncio.to_thread(_game_record, appid)
        current = SETTINGS.game_choice(appid)
        running = await asyncio.to_thread(game_files.running_exes)
        learned = await asyncio.to_thread(_learn_evolution_folder, appid, game, running, current)
        if learned:
            game = await asyncio.to_thread(_game_record, appid)
        await asyncio.to_thread(_note_evolution_args, appid, game, running)
        installed = bool(game and game["install_found"])
        # only the choices that can work with the upscalers the game ships (and whatever it is set to now)
        found = files = None
        if installed:
            try:
                found = await asyncio.to_thread(game_files.detect, game["install_path"])
                files = await asyncio.to_thread(game_files.listing, game["install_path"])
            except Exception:
                decky.logger.exception("game_files.detect")
        key = game_files.exe_key(game["install_path"]) if installed and game.get("non_steam") else None
        # Build HelixSR off: OptiScaler + HelixSR needs a built HelixSR 1.x, which only the build makes
        no_build = None
        if not HELIXSR.build_wanted() and not await asyncio.to_thread(HELIXSR.opti_release):
            no_build = "needs Build HelixSR on in Backends"
        # ANR FG + HelixSR needs HLX FSR 4 (HelixSR 3.3 on ships it built): no reason while HelixSR isn't there at
        # all, since picking it installs the newest
        no_hlx = None
        if HELIXSR.active() and not await asyncio.to_thread(HELIXSR.hlx_release):
            no_hlx = "needs HelixSR 3.3 or newer"
        why = lambda c: game_files.not_working(appid, c, key) or (
            no_build if c.startswith("optiscaler+helixsr") else no_hlx if c == backends.ANRFG_HELIXSR else None)
        choices = [c for c in backends.GAME_CHOICES
                   if c == current or (game_files.fits(c, found) and not why(c))]
        hidden = [{"choice": c, "needs": game_files.labels(set(game_files.needs(c))), "reason": why(c)}
                  for c in backends.GAME_CHOICES if c not in choices]
        return {
            "ok": True,
            "appid": appid,
            "name": game["name"] if game else None,
            "installed": installed,
            "install_path": game["install_path"] if game else None,
            "backend": current,
            "choices": choices,
            "all_choices": list(backends.GAME_CHOICES),   # for the panel's "Show all Use options"
            "upscalers": game_files.labels(found) if found is not None else None,
            "files": files,
            "notes_key": key,   # a non-Steam game known by its .exe: its GAME_NOTES key (src/gameNotes.ts)
            "running_exes": running,   # Windows programs running now, to find a game .exe outside its folder
            "hidden": hidden,
            "non_steam": bool(game and game.get("non_steam")),
            # non-Steam games: where the folder came from ("shortcut", "heroic", "lutris", "picked" or None) and what
            # starts the game when it isn't its own .exe (Heroic, EA app, ...)
            "folder_source": game.get("folder_source") if game else None,
            "launcher": game.get("launcher") if game else None,
            "browse_start": game.get("browse_start") if game else None,
        }

    async def set_game_folder(self, appid: str, folder: str = "") -> dict:
        """The folder a non-Steam game is in, chosen in the panel ("" goes back to the one found from its shortcut).
        Only while Use is Off, since the backends' files are in the old folder."""
        try:
            appid = _valid_appid(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        game = await asyncio.to_thread(_game_record, appid)
        if not game or not game.get("non_steam"):
            return {"ok": False, "error": "Only non-Steam games need a folder chosen."}
        # with no folder known nothing can have been patched in, so a Use chosen before is just reset
        reset = False
        if SETTINGS.game_choice(appid) != "none":
            if game["install_found"]:
                return {"ok": False,
                        "error": "Set Use to Off first: the game's files are patched in the current folder."}
            SETTINGS.set_game_choice(appid, "none")
            reset = True
        if folder:
            path = Path(folder).expanduser()
            try:
                path = path.resolve()
            except OSError:
                pass
            if not path.is_dir():
                return {"ok": False, "error": "That folder doesn't exist."}
            # whole drives, the home folder or a prefix's C: drive would be scanned file by file
            broad = {Path("/"), HOME.resolve(), HOME.resolve().parent, Path("/run/media"), Path("/home")}
            if path in broad or path.name == "drive_c" or os.path.ismount(path):
                return {"ok": False, "error": "Choose the game's own folder (where its .exe is), not a whole drive."}
            SETTINGS.set_game_value(appid, "folder", str(path))
        else:
            SETTINGS.clear_game_value(appid, "folder")
        return {"ok": True, "folder": str(path) if folder else None, "use_reset": reset}

    async def set_game_backend(self, appid: str, backend: str, current_launch_options: str | None = None,
                               dll_name: str = "") -> dict:
        """Saves the game's choice and, given its launch options, takes the other backends out of the game and puts
        the chosen ones in (OptiScaler, patched with dll_name unless the game had another before; HelixSR; FSR4
        Injector)."""
        try:
            appid = _valid_appid(appid)
        except ValueError as exc:
            return {"ok": False, "message": str(exc)}
        if backend not in backends.GAME_CHOICES:
            return {"ok": False, "message": f"Unknown backend: {backend}"}
        cleared = {"removed": [], "launch_options": None}
        folder = None
        if current_launch_options is not None:
            try:
                folder = _game_folder(appid)
            except ValueError:
                folder = None
            if folder:
                cleared = await _clear_game(appid, folder, backend, current_launch_options)
                if not cleared["ok"]:
                    return {"ok": False, "message": cleared["error"]}
            else:
                # not installed: no files to change, but Steam keeps the launch options through an uninstall and
                # reinstall, so MAKO's launcher must still go (or come) with the choice
                new = _mako_for_choice(backend, current_launch_options, appid)
                if new != current_launch_options:
                    cleared["launch_options"] = new
                    if "mako" not in backend.split("+"):
                        cleared["removed"].append("MAKO")
        SETTINGS.set_game_choice(appid, backend)
        # OptiScaler is patched in as soon as the game is set to a choice with it
        opti = None
        if "optiscaler" in backend.split("+") and folder and (HOME / "fgmod" / "OptiScaler.dll").is_file() \
                and not await _opti_target(appid):
            launch = cleared["launch_options"] if cleared["launch_options"] is not None else current_launch_options
            opti = await _auto_patch_opti(appid, dll_name, launch or "", backend)
            if opti["ok"]:
                cleared["launch_options"] = opti["launch_options"]
        # FSR4 Injector has nothing to pick per game: it goes in as soon as the game is set to it
        fsr4 = None
        if "fsr4injector" in backend.split("+") and folder and await asyncio.to_thread(FSR4.ready) \
                and not await asyncio.to_thread(FSR4.enabled, int(appid)):
            launch = cleared["launch_options"] if cleared["launch_options"] is not None else current_launch_options
            fsr4 = await asyncio.to_thread(FSR4.enable, int(appid), folder, launch or "",
                                           SETTINGS.game_value(appid, "fsr4_watermark", False))
            if fsr4.get("ok"):
                cleared["launch_options"] = fsr4["launch_options"]
        # ANR FG goes in as soon as the game is set to it
        anr = None
        if backend.split("+")[0] == "anrfg" and folder and ANR.ready() \
                and not ANR.installed_in(SETTINGS.game_value(appid, "anr_dir")):
            launch = cleared["launch_options"] if cleared["launch_options"] is not None else current_launch_options
            try:
                anr = await asyncio.to_thread(_anr_on, appid, launch or "")
            except Exception as exc:
                decky.logger.exception("ANR FG install")
                anr = {"ok": False, "error": str(exc)}
            if anr.get("ok"):
                cleared["launch_options"] = anr["launch_options"]
        # HelixSR (on its own or with MAKO) goes in as HelixSR Scaler as soon as the game is set to it
        helix = None
        if backend in ("helixsr", "helixsr+mako") and folder and HELIXSR.active() \
                and await asyncio.to_thread(HELIXSR.usable, HELIXSR.active()):
            launch = cleared["launch_options"] if cleared["launch_options"] is not None else current_launch_options
            helix = await _auto_install_helix(appid, folder, launch or "")
            if helix and helix.get("ok") and helix.get("launch_options"):
                cleared["launch_options"] = _with_overrides(launch or "", helix["launch_options"])
        added = None
        if {"optiscaler", "helixsr"} <= set(backend.split("+")) and await _opti_target(appid):
            added = await _add_helix_to_opti(appid)
        if backend == backends.ANRFG_HELIXSR and ANR.installed_in(SETTINGS.game_value(appid, "anr_dir")):
            added = await asyncio.to_thread(_add_helix_to_anr, appid)
        if "mako" in backend.split("+"):
            await _opti_frame_generation_off(appid, None if "helixsr" in backend.split("+") else {})
        if current_launch_options is not None:
            now = cleared["launch_options"] if cleared["launch_options"] is not None else current_launch_options
            direct = await asyncio.to_thread(_direct_start, appid, backend, now)
            if direct != current_launch_options:
                cleared["launch_options"] = direct
        await _apply_opti_prefs(appid)
        return {"ok": True, "appid": appid, "backend": backend, "helix_in_opti": added, "fsr4": fsr4, "helix": helix,
                "opti": opti, "anr": anr,
                "removed": cleared["removed"],
                "launch_options": cleared["launch_options"]}

    # --- MAKO (its own controls are the mako_* methods at the end) ---

    async def mako_games(self) -> list[str]:
        """Games set to a choice with MAKO (their launch options carry MAKO's launcher)."""
        return SETTINGS.games_using("mako")

    async def mako_game_launch_options(self, current_launch_options: str, enable: bool, appid: str = "") -> dict:
        """The launch options with MAKO's launcher added or taken out (for appid: see _with_mako)."""
        installed = Path(_mako_runner()).is_file()
        if enable and not installed:
            return {"ok": False, "error": "Install MAKO first", "installed": False}
        new = await asyncio.to_thread(_with_mako, current_launch_options, appid) if enable \
            else _without_mako(current_launch_options)
        return {"ok": True, "installed": installed, "launch_options": new,
                "enabled": bool(_MAKO_RUNNER.search(new + " ")), "runner": _mako_runner(),
                "game_only": bool(_mako_game_only(appid))}

    # --- HelixSR ---

    async def helixsr_status(self) -> dict:
        return await asyncio.to_thread(HELIXSR.status)

    async def helixsr_log(self, lines: int = 80) -> dict:
        return await asyncio.to_thread(HELIXSR.setup_log, lines)

    async def helixsr_install(self, tag: str = "") -> dict:
        return await asyncio.to_thread(HELIXSR.start_install, tag or None)

    async def helixsr_set_prereleases(self, on: bool) -> dict:
        """Whether HelixSR's pre-releases are offered as updates (HelixSR 3.0.0 came out as one)."""
        return await asyncio.to_thread(HELIXSR.set_prereleases, bool(on))

    async def helixsr_set_build(self, on: bool) -> dict:
        """Build HelixSR on or off (on by default). Off, HelixSR 3.3 on is only downloaded: FSR drop-in only."""
        return await asyncio.to_thread(HELIXSR.set_build, bool(on))

    async def helixsr_set_extra(self, name: str, on: bool) -> dict:
        """An optional extra of HelixSR's setup (preset_k, vulkan) on or off; with HelixSR set up it is built now."""
        return await asyncio.to_thread(HELIXSR.set_extra, str(name), bool(on))

    async def helixsr_remove(self) -> dict:
        """HelixSR out of every game, then its files deleted."""
        try:
            games = _all_games()
            for g in games:
                target = await _opti_target(g["appid"])
                if target:
                    await asyncio.to_thread(helix_opti.uninstall, target)
                anr_dir = SETTINGS.game_value(g["appid"], "anr_dir")
                if anr_dir:
                    await asyncio.to_thread(helix_opti.uninstall, anr_dir)
            return await asyncio.to_thread(HELIXSR.remove, [g["install_path"] for g in games])
        except Exception as exc:
            decky.logger.exception("helixsr_remove")
            return {"ok": False, "error": str(exc)}

    async def helixsr_game_status(self, appid: str) -> dict:
        return game_files.helix_ways(appid, await _for_game(appid, HELIXSR.game_status))

    async def helixsr_install_game(self, appid: str, route: str = "", current_launch_options: str = "") -> dict:
        """Installs HelixSR into the game, taking OptiScaler out first if it's there. base_launch_options, when set, are
        the launch options to apply before HelixSR's own (OptiScaler's were removed)."""
        try:
            folder = _game_folder(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        # nothing is taken out of the game when the way asked for would break it
        banned = game_files.NO_HELIX_WAYS.get(str(appid), {})
        if route in banned:
            return {"ok": False, "error": banned[route]}
        if not route and banned:
            # HelixSR's automatic pick could be a way that breaks this game
            status = game_files.helix_ways(appid, await _for_game(appid, HELIXSR.game_status))
            route = status.get("route") if status.get("route") in ("direct", "scaler") else ""
            if not route:
                return {"ok": False, "error": next(iter(banned.values()))}
        # with HelixSR + MAKO chosen, MAKO stays and its launcher stays in the launch options
        choice = SETTINGS.game_choice(str(appid)).split("+")
        keep = "helixsr+mako" if "mako" in choice and "optiscaler" not in choice else "helixsr"
        cleared = await _clear_game(str(appid), folder, keep, current_launch_options or "")
        if not cleared["ok"]:
            return cleared
        # switching to another way: the current one goes first, so the game's files it kept aside are back before
        # the new way keeps them again
        if route:
            now = await _for_game(appid, HELIXSR.game_status)
            if now.get("installed") and now.get("current") != route:
                r = await _for_game(appid, lambda folder: _uninstall_helix(folder, now))
                if not r.get("ok"):
                    return {"ok": False, "error": f"Couldn't remove HelixSR's {now.get('current')}: {r.get('error')}"}
                if now.get("current") == "scaler":
                    cleared["launch_options"] = _without_overrides(
                        cleared["launch_options"] if cleared["launch_options"] is not None
                        else current_launch_options or "")
        result = await _for_game(appid, lambda folder: HELIXSR.install_game(folder, route or None))
        if result.get("ok") and keep == "helixsr+mako":
            await _opti_frame_generation_off(str(appid), result)
        base = cleared["launch_options"]
        if result.get("ok"):
            now = base if base is not None else current_launch_options or ""
            direct = await asyncio.to_thread(_direct_start, str(appid), keep, now)
            if direct != (current_launch_options or ""):
                base = direct
            await _apply_opti_prefs(str(appid))
        return {**result, "removed": cleared["removed"], "base_launch_options": base}

    async def optiscaler_plain(self, appid: str, on: bool | None = None) -> bool:
        """Whether the game is patched without the FSR 4.1.1 Deck files (see _opti_variant); set when on is given. The
        panel repatches the game after a change."""
        appid = _valid_appid(appid)
        if on is not None:
            SETTINGS.set_game_value(appid, "opti_plain", bool(on))
            SETTINGS.set_game_value(appid, "opti_fsr4", "plain" if on else "deck")
        return _opti_fsr4(appid) == "plain"

    async def optiscaler_fsr4_files(self, appid: str, files: str | None = None) -> dict:
        """The game's FSR 4 files for OptiScaler: deck / lite / Cyboman lossy|lite-lossy / opti095 (0.9.5) /
        plain; set when files is given. The panel repatches after a change.
        Returns {files, options, lite_unfit}: Lite-like options are only offered where the game can run them
        (see _lite_unfit), or when the game is already set to one."""
        appid = _valid_appid(appid)
        unfit = await asyncio.to_thread(_lite_unfit, appid)

        def _options(current: str) -> list[str]:
            out: list[str] = []
            for key in OPTI_FSR4_FILES:
                if key in OPTI_FSR4_LITE_LIKE and unfit and current != key:
                    continue
                out.append(key)
            return out

        if files is not None:
            if files not in OPTI_FSR4_FILES:
                raise ValueError(f"Unknown FSR 4 files: {files!r}")
            if files in OPTI_FSR4_LITE_LIKE and unfit and _opti_fsr4(appid) != files:
                label = FSR4_VARIANTS[OPTI_FSR4_FILES[files]]["label"]
                return {"ok": False, "error": f"{label} {unfit}", "files": _opti_fsr4(appid),
                        "options": _options(_opti_fsr4(appid)), "lite_unfit": unfit}
            SETTINGS.set_game_value(appid, "opti_fsr4", files)
            SETTINGS.set_game_value(appid, "opti_plain", files == "plain")
        current = _opti_fsr4(appid)
        return {"ok": True, "files": current, "options": _options(current), "lite_unfit": unfit}

    async def optiscaler_logging(self, appid: str, on: bool | None = None) -> dict:
        """OptiScaler's log file (off by default) in the game's OptiScaler.ini: switched when on is given."""
        try:
            target = await _opti_target(_valid_appid(appid))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if not target:
            return {"ok": False, "error": "Patch the game with OptiScaler first"}
        logging = await asyncio.to_thread(helix_opti.opti_logging, target, None if on is None else bool(on))
        log = await asyncio.to_thread(helix_opti.opti_log, target)
        return {"ok": logging is not None, "logging": logging, "path": str(Path(target) / "OptiScaler.log"), "log": log}

    async def helixsr_scaler_logging(self, appid: str, on: bool) -> dict:
        """OptiScaler's log file on or off for HelixSR Scaler in the game (off by default: without it a game that stops
        before HelixSR loads leaves no log at all)."""
        game = await _for_game(appid, HELIXSR.game_status)
        if game.get("current") != "scaler" or not game.get("exe_folder"):
            return {"ok": False, "error": "HelixSR Scaler isn't installed in this game"}
        logging = await asyncio.to_thread(helix_opti.opti_logging, game["exe_folder"], bool(on))
        return {"ok": logging is not None, "logging": logging}

    async def reshade_status(self, appid: str) -> dict:
        """The game's Load ReShade switch: whether the game has an OptiScaler from the plugin to load ReShade, whether
        it's on there, and why it can't be (anti-cheat)."""
        try:
            appid = _valid_appid(appid)
            _game_folder(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            targets = await _opti_ini_targets(appid)
            states = [await asyncio.to_thread(RESHADE.status, t) for t in targets]
            states = [st for st in states if st["optiscaler"]]
            return {"ok": True, "available": bool(states), "wanted": bool(SETTINGS.game_value(appid, "reshade", False)),
                    "on": any(st["on"] for st in states), "own_dll": any(st["own_dll"] for st in states),
                    "blocked": await asyncio.to_thread(_reshade_blocked, appid),
                    "downloaded": await asyncio.to_thread(RESHADE.ready), "version": RESHADE_RELEASE["version"]}
        except Exception as exc:
            decky.logger.exception("reshade_status")
            return {"ok": False, "error": str(exc)}

    async def set_reshade(self, appid: str, on: bool) -> dict:
        """Load ReShade on or off for the game (kept per game, put in again whenever OptiScaler is patched in again).
        Downloads ReShade and its effects the first time."""
        try:
            appid = _valid_appid(appid)
            _game_folder(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if on:
            blocked = await asyncio.to_thread(_reshade_blocked, appid)
            if blocked:
                return {"ok": False, "error": blocked}
            try:
                await asyncio.to_thread(RESHADE.fetch)
            except (ReShadeError, OSError) as exc:
                decky.logger.exception("ReShade download")
                return {"ok": False, "error": str(exc)}
        SETTINGS.set_game_value(appid, "reshade", bool(on))
        try:
            done = await asyncio.to_thread(_apply_reshade_sync, appid, await _opti_ini_targets(appid))
        except Exception as exc:
            decky.logger.exception("set_reshade")
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "on": bool(on), "games": len(done)}

    async def helixsr_fg(self, appid: str, on: bool | None = None) -> dict:
        """HelixSR's frame generation in a game with HelixSR Scaler: switched when on is given, then its status
        (multifg.helix_fg)."""
        game = await _for_game(appid, HELIXSR.game_status)
        folder = game.get("exe_folder")
        if game.get("current") != "scaler" or not folder:
            return {"ok": False, "error": "HelixSR Scaler isn't installed in this game"}
        blocked = _helix_fg_blocked(appid, game)
        if on is not None:
            if on and blocked:
                return {"ok": False, "error": blocked, "blocked": blocked}
            if on and not await asyncio.to_thread(helix_fg.available, folder):
                return {"ok": False, "error": "HelixSR's frame generation isn't in this game: install HelixSR again "
                                              "after its setup built it (HelixSR 3.4 or newer)"}
            await asyncio.to_thread(helix_fg.switch, folder, bool(on))
        return {"ok": True, "blocked": blocked, **await asyncio.to_thread(helix_fg.status, folder)}

    async def helixsr_dlss(self, appid: str, deep_reuse: str = "", network_resolution: str = "") -> dict:
        """HLX DLSS's speed settings (HelixSR 3.4+) in the game: helixsr.ini next to HelixSR's DLL, and for HelixSR
        Scaler also [HelixSR] DeepReuse in OptiScaler.ini. Read when neither value is set, else set the ones given
        ("default": HelixSR's own default again)."""
        try:
            appid = _valid_appid(appid)
            folder = _game_folder(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            game = await asyncio.to_thread(HELIXSR.game_status, folder)
        except Exception as exc:
            decky.logger.exception("helixsr_dlss")
            return {"ok": False, "error": str(exc)}
        if game.get("ok") and game.get("installed") and game.get("current") in ("scaler", "direct"):
            route = game["current"]
            version = game.get("installed_version")
            if version and not helix_dlss.supports(version):
                return {"ok": False, "error": f"HLX DLSS needs HelixSR 3.4 or newer (this game has {version})."}
            exe = game.get("exe_folder") or folder
            # 2.0+ bridge: the direct drop-in's helixsr.ini; 1.x has no settings_path and resolves from fsr_targets
            hint = game.get("settings_path") if route == "direct" else None
            return await asyncio.to_thread(
                helix_dlss.apply, exe, route, game.get("fsr_targets"), hint,
                deep_reuse or None, network_resolution or None)
        try:
            target = await _opti_target(appid)
            st = await asyncio.to_thread(helix_opti.status, target) if target else None
        except Exception as exc:
            decky.logger.exception("helixsr_dlss")
            return {"ok": False, "error": str(exc)}
        if st and st.get("installed"):
            version = st.get("helixsr")
            if not helix_dlss.supports(version):
                return {"ok": False, "error": "HLX DLSS needs HelixSR 3.4 or newer: OptiScaler + HelixSR uses "
                                              f"HelixSR {version or '(an older version)'}. Use HelixSR Scaler."}
            return await asyncio.to_thread(
                helix_dlss.apply, target, "optiscaler", None, None,
                deep_reuse or None, network_resolution or None)
        return {"ok": False, "error": "HelixSR isn't installed in this game"}

    async def helixsr_fix_streamline(self, appid: str) -> dict:
        """Adds the Streamline plugins OptiScaler's Streamline folder lacks (from NVIDIA's SDK of its version)."""
        game = await _for_game(appid, HELIXSR.game_status)
        folder = game.get("exe_folder")
        if game.get("current") != "scaler" or not folder:
            return {"ok": False, "error": "HelixSR Scaler isn't installed in this game"}
        if game.get("anticheat"):
            return {"ok": False, "error": _helix_fg_blocked(appid, game)}
        return await asyncio.to_thread(helix_fg.fix_streamline, folder)

    async def helixsr_uninstall_game(self, appid: str) -> dict:
        return await _for_game(appid, lambda folder: _uninstall_helix(folder, HELIXSR.game_status(folder)))

    # HelixSR inside OptiScaler (game choice optiscaler+helixsr)

    async def helixsr_opti_status(self, appid: str) -> dict:
        try:
            target = await _opti_target(_valid_appid(appid))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if not target:
            return {"ok": True, "patched": False, "installed": False}
        tag = await asyncio.to_thread(HELIXSR.opti_release)
        return {**await asyncio.to_thread(helix_opti.status, target), "patched": True, "active": tag,
                "needs": None if tag else OPTI_RELEASE}

    async def helixsr_opti_add(self, appid: str) -> dict:
        try:
            return await _add_helix_to_opti(_valid_appid(appid))
        except Exception as exc:
            decky.logger.exception("helixsr_opti_add")
            return {"ok": False, "error": str(exc)}

    async def helixsr_opti_remove(self, appid: str) -> dict:
        try:
            target = await _opti_target(_valid_appid(appid))
            return await asyncio.to_thread(helix_opti.uninstall, target) if target else {"ok": True, "removed": False}
        except Exception as exc:
            decky.logger.exception("helixsr_opti_remove")
            return {"ok": False, "error": str(exc)}

    # --- FSR4 Injector ---

    async def fsr4_status(self) -> dict:
        return await asyncio.to_thread(FSR4.status)

    async def fsr4_install(self) -> dict:
        """Downloads (or updates to) FSR4 Injector's latest release, then AMD's library; fsr4_status shows progress."""
        return FSR4.start_install()

    async def fsr4_remove(self) -> dict:
        return await asyncio.to_thread(FSR4.remove)

    async def fsr4_game_status(self, appid: str) -> dict:
        try:
            appid = _valid_appid(appid)
            folder = _game_folder(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        watermark = SETTINGS.game_value(appid, "fsr4_watermark", False)
        try:
            return await asyncio.to_thread(FSR4.game_status, int(appid), folder, watermark)
        except Exception as exc:
            decky.logger.exception("fsr4_game_status")
            return {"ok": False, "error": str(exc)}

    async def fsr4_game_on(self, appid: str, current_launch_options: str) -> dict:
        """FSR4 Injector into the game; launch_options are the game's new ones."""
        try:
            appid = _valid_appid(appid)
            folder = _game_folder(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            return await asyncio.to_thread(FSR4.enable, int(appid), folder, current_launch_options or "",
                                           SETTINGS.game_value(appid, "fsr4_watermark", False))
        except Exception as exc:
            decky.logger.exception("fsr4_game_on")
            return {"ok": False, "error": str(exc)}

    async def fsr4_game_off(self, appid: str, current_launch_options: str) -> dict:
        """FSR4 Injector out of the game; launch_options are the game's own again (None when unchanged)."""
        try:
            return await asyncio.to_thread(FSR4.disable, int(_valid_appid(appid)), current_launch_options or "")
        except Exception as exc:
            decky.logger.exception("fsr4_game_off")
            return {"ok": False, "error": str(exc)}

    async def fsr4_watermark(self, appid: str, on: bool, current_launch_options: str) -> dict:
        """AMD's FSR 4 watermark for the game: remembered, and in its launch options when FSR4 Injector is in it."""
        try:
            appid = _valid_appid(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        SETTINGS.set_game_value(appid, "fsr4_watermark", bool(on))
        new = await asyncio.to_thread(FSR4.set_watermark, int(appid), current_launch_options or "", bool(on))
        return {"ok": True, "watermark": bool(on), "launch_options": new}

    async def fsr4_details(self) -> dict:
        """Everything FSR4 Injector's own panel shows (the full view under Backends)."""
        try:
            names = {g["appid"]: g["name"] for g in steam_library.installed_games(HOME) + _non_steam_games()}
            return await asyncio.to_thread(FSR4.details, names)
        except Exception as exc:
            decky.logger.exception("fsr4_details")
            return {"ok": False, "error": str(exc)}

    async def fsr4_compatible_games(self) -> dict:
        """Installed games FSR4 Injector can go in (they ship FSR 3.1 or newer)."""
        try:
            steam = HOME / ".local" / "share" / "Steam"
            return {"ok": True, "games": await asyncio.to_thread(FSR4.compatible, str(steam))}
        except Exception as exc:
            decky.logger.exception("fsr4_compatible_games")
            return {"ok": False, "error": str(exc), "games": []}

    async def fsr4_games(self) -> list[str]:
        """Games FSR4 Injector is in (to take it out of all of them before it's removed)."""
        return (await asyncio.to_thread(FSR4.status))["games"]

    # --- ANR FG (Apex Neural Rendering) ---

    async def anr_status(self) -> dict:
        return await asyncio.to_thread(lambda: ANR.status(_anr_games()))

    async def anr_install(self) -> dict:
        """Downloads (or updates to) ANR FG's latest release; games it is in get the new one. anr_status shows progress."""
        return ANR.start_install(_anr_refresh_games)

    async def anr_remove(self) -> dict:
        return await asyncio.to_thread(lambda: ANR.remove(_anr_games()))

    async def anr_game_status(self, appid: str) -> dict:
        try:
            appid = _valid_appid(appid)
            _game_folder(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        def work():
            target = _anr_target(appid)
            on = ANR.installed_in(target) and SETTINGS.game_value(appid, "anr_dir") == target
            return {"ok": True, "ready": ANR.ready(), "enabled": on, "target_dir": target,
                    "launch_option": f"{ANR.overrides(target)} %command%" if on else None,
                    "model_size": ANR.model_size(target) if on else None,
                    "log": ANR.newest_log(target) if on else None}
        try:
            return await asyncio.to_thread(work)
        except Exception as exc:
            decky.logger.exception("anr_game_status")
            return {"ok": False, "error": str(exc)}

    async def anr_game_on(self, appid: str, current_launch_options: str) -> dict:
        """ANR FG into the game (again); launch_options are the game's new ones."""
        try:
            appid = _valid_appid(appid)
            _game_folder(appid)
            r = await asyncio.to_thread(_anr_on, appid, current_launch_options or "")
            if r.get("ok") and SETTINGS.game_choice(appid) == backends.ANRFG_HELIXSR:
                r["helix"] = await asyncio.to_thread(_add_helix_to_anr, appid)
            if r.get("ok"):
                await _apply_opti_prefs(appid)
            return r
        except Exception as exc:
            decky.logger.exception("anr_game_on")
            return {"ok": False, "error": str(exc)}

    async def anr_game_off(self, appid: str, current_launch_options: str) -> dict:
        """ANR FG out of the game; launch_options are without its WINEDLLOVERRIDES (None when it wasn't in)."""
        try:
            appid = _valid_appid(appid)
            target = SETTINGS.game_value(appid, "anr_dir")
            if target:
                await asyncio.to_thread(helix_opti.uninstall, target)
            ANR.remove_fakenvapi(target)
            r = await asyncio.to_thread(ANR.uninstall, target) if target else {"ok": True, "was_on": False}
            if r.get("ok"):
                SETTINGS.clear_game_value(appid, "anr_dir")
                r["launch_options"] = _without_overrides(current_launch_options or "") if r.get("was_on") else None
            return r
        except Exception as exc:
            decky.logger.exception("anr_game_off")
            return {"ok": False, "error": str(exc)}

    async def anr_model_size(self, appid: str, size: str) -> dict:
        """ANR FG's model size in the game's nr_fg.ini (auto, large or small); the game reads it on its next start."""
        try:
            appid = _valid_appid(appid)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        target = SETTINGS.game_value(appid, "anr_dir")
        if not ANR.installed_in(target):
            return {"ok": False, "error": "ANR FG isn't in this game."}
        ok = await asyncio.to_thread(ANR.set_model_size, target, size)
        return {"ok": ok, "model_size": ANR.model_size(target)} if ok else {"ok": False, "error": "Couldn't change it."}

    async def anr_games(self) -> list[str]:
        return await asyncio.to_thread(_anr_games)

    # --- OptiScaler (Decky Framegen) ---

    async def optiscaler_status(self) -> dict:
        status = await OPTISCALER.check_fgmod_path()
        status["job"] = OPTI_JOB.status()
        # an install from an earlier Decky Framegen: the files it needs now aren't all there
        status["legacy"] = not status.get("exists") and backends.optiscaler_status(HOME)["installed"]
        return status

    async def optiscaler_install(self, fsr4_variant: str = "") -> dict:
        """Starts the install; optiscaler_status reports its progress and result."""
        return OPTI_JOB.start(FSR4_VARIANT)

    async def optiscaler_uninstall(self) -> dict:
        if OPTI_JOB.running():
            return {"status": "error", "message": "Wait for the install to finish"}
        return await OPTISCALER.run_uninstall_fgmod()

    async def optiscaler_game_status(self, appid: str) -> dict:
        try:
            return await OPTISCALER.get_game_status(_valid_appid(appid))
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}

    async def optiscaler_patch_game(self, appid: str, dll_name: str, current_launch_options: str,
                                    fsr4_variant: str = "") -> dict:
        try:
            folder = _game_folder(appid)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        # with OptiScaler + MAKO chosen, MAKO stays and its launcher goes into OptiScaler's launch options
        choice = SETTINGS.game_choice(str(appid))
        keep = choice if "optiscaler" in choice.split("+") else "optiscaler"
        cleared = await _clear_game(str(appid), folder, keep, current_launch_options or "")
        if not cleared["ok"]:
            return {"status": "error", "message": cleared["error"]}
        launch = cleared["launch_options"] if cleared["launch_options"] is not None else current_launch_options or ""
        result = await OPTISCALER.patch_game(str(appid), dll_name, launch, _opti_variant(str(appid)))
        if result.get("status") == "success":
            SETTINGS.set_game_value(str(appid), "opti_dll", dll_name)
            result["launch_options"] = _opti_launch(str(appid), result.get("launch_options") or "",
                                                    _without_mako(launch))
        if result.get("launch_options") and "mako" in keep.split("+") and Path(_mako_runner()).is_file():
            result["launch_options"] = _with_mako(result["launch_options"], appid)
        if result.get("status") == "success":
            result["launch_options"] = await asyncio.to_thread(
                _direct_start, str(appid), keep, result.get("launch_options") or launch)
        if result.get("status") == "success" and "mako" in keep.split("+"):
            await _opti_frame_generation_off(str(appid), {})
        if result.get("status") == "success" and {"optiscaler", "helixsr"} <= set(keep.split("+")):
            result["helix_in_opti"] = await _add_helix_to_opti(str(appid))
        if result.get("status") == "success":
            await _apply_opti_prefs(str(appid))
        return {**result, "removed": cleared["removed"]}

    async def optiscaler_unpatch_game(self, appid: str) -> dict:
        try:
            target = await _opti_target(_valid_appid(appid))
            if target:
                await asyncio.to_thread(helix_opti.uninstall, target)
            result = await OPTISCALER.unpatch_game(_valid_appid(appid))
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        if result.get("status") == "success" and "mako" in SETTINGS.game_choice(str(appid)).split("+") \
                and Path(_mako_runner()).is_file():
            result["launch_options"] = _with_mako(result.get("launch_options") or "", appid)
        return result

    # --- updates ---

    async def get_hide_opti_splash(self) -> bool:
        return SETTINGS.hide_opti_splash()

    async def set_hide_opti_splash(self, on: bool) -> dict:
        """Hide OptiScaler's start-up message on or off; set in every game's OptiScaler.ini at once."""
        await asyncio.to_thread(SETTINGS.set_hide_opti_splash, bool(on))
        return {"ok": True, "on": bool(on), "games": await _apply_splash_all()}

    async def get_test_builds(self) -> bool:
        """Whether MultiFrameGen updates from the "test" prerelease instead of its releases."""
        return SETTINGS.test_builds(decky.DECKY_PLUGIN_VERSION)

    async def set_test_builds(self, on: bool) -> bool:
        await asyncio.to_thread(SETTINGS.set_test_builds, bool(on))
        return bool(on)

    # --- anonymous install count ---

    async def get_install_count(self) -> dict:
        """The install count switch, whether its one-time notice was seen, and the last ping sent."""
        return await asyncio.to_thread(telemetry.status, SETTINGS)

    async def set_install_count(self, on: bool) -> dict:
        await asyncio.to_thread(telemetry.set_enabled, SETTINGS, bool(on))
        if on:
            asyncio.get_event_loop().create_task(_install_ping())
        return await asyncio.to_thread(telemetry.status, SETTINGS)

    async def set_install_notice_seen(self) -> None:
        await asyncio.to_thread(telemetry.set_notice_seen, SETTINGS)

    # --- FPS sharing and community FPS (both off unless switched on) ---

    async def get_fps_sharing(self) -> dict:
        return await asyncio.to_thread(telemetry.fps_sharing, SETTINGS)

    async def set_fps_share(self, on: bool) -> dict:
        return await asyncio.to_thread(telemetry.set_fps_share, SETTINGS, bool(on))

    async def set_fps_community(self, on: bool) -> dict:
        return await asyncio.to_thread(telemetry.set_fps_community, SETTINGS, bool(on))

    async def fps_community(self, appid: str) -> dict:
        """Other players' average FPS for this game on this device type (only for people who share their own)."""
        appid = _valid_appid(appid)
        return await asyncio.to_thread(telemetry.community, SETTINGS, appid, FPS.device)

    async def get_setup_done(self) -> bool:
        """Whether the first-time install setup was finished or skipped."""
        return await asyncio.to_thread(SETTINGS.setup_done)

    async def set_setup_done(self, done: bool) -> bool:
        await asyncio.to_thread(SETTINGS.set_setup_done, bool(done))
        return bool(done)

    async def check_updates(self) -> dict:
        """What can be updated: this plugin (a new release), and each installed backend (the version this plugin
        brings, or for HelixSR its newest release). Upstream releases of Decky Framegen and MAKO newer than the ones
        vendored here are reported too: they reach the plugin through its own next release."""
        async def guard(work):
            try:
                return await work()
            except Exception as exc:
                decky.logger.warning(f"update check: {exc}")
                if updates.is_rate_limited(exc):
                    return {"update_available": False}   # nothing kept to answer from yet: the next check will
                return {"error": str(exc)}

        async def plugin():
            current = decky.DECKY_PLUGIN_VERSION
            return await asyncio.to_thread(updates.self_update, current, SETTINGS.test_builds(current))

        async def optiscaler():
            installed = backends.optiscaler_status(HOME)["version"]
            bundled = OPTISCALER_ARCHIVE_ASSET["version"]
            up = await asyncio.to_thread(updates.upstream, updates.OPTISCALER_REPO, updates.OPTISCALER_VENDORED)
            return {"installed": installed, "available": bundled,
                    "update_available": bool(installed) and installed != bundled, **up}

        async def helixsr():
            await asyncio.to_thread(HELIXSR.releases, True)
            st = await asyncio.to_thread(HELIXSR.status)
            return {"installed": st["active"], "available": (st["latest"] or {}).get("tag"),
                    "update_available": bool(st["active"]) and st["update_available"]}

        async def mako():
            check = await MAKO.check_mako_installed()
            up = await asyncio.to_thread(updates.upstream, updates.MAKO_REPO, updates.MAKO_VENDORED, "plugin-v")
            return {"installed": check.get("installed_engine_version") if check.get("installed") else None,
                    "available": check.get("expected_engine_version"),
                    "update_available": bool(check.get("installed")) and bool(check.get("engine_update_required")),
                    **up}

        async def fsr4injector():
            installed = FSR4.version()
            if not installed:
                return {"installed": None, "available": None, "update_available": False}
            rel = await asyncio.to_thread(FSR4.latest, True)
            available = rel["version"] if rel else None
            return {"installed": installed, "available": available,
                    "update_available": bool(installed) and updates.newer(available, installed)}

        async def anrfg():
            installed = ANR.version()
            if not installed:
                return {"installed": None, "available": None, "update_available": False}
            rel = await asyncio.to_thread(ANR.latest, True)
            available = rel["version"] if rel else None
            return {"installed": installed, "available": available,
                    "update_available": bool(available) and available != installed}

        results = await asyncio.gather(guard(plugin), guard(optiscaler), guard(helixsr), guard(mako),
                                       guard(fsr4injector), guard(anrfg))
        return dict(zip(("plugin", "optiscaler", "helixsr", "mako", "fsr4injector", "anrfg"), results))

    async def fps_watch(self, appid: str = "") -> None:
        """The game running now ("" for none), from the frontend: measuring follows it."""
        appid = str(appid or "")
        if appid and not _APPID.fullmatch(appid):
            return
        if not _fps_capture():
            appid = ""
        ended = FPS.session.appid if FPS.session and FPS.session.appid != appid else None
        FPS.watch(appid, SETTINGS.game_choice(appid) if appid else "none")
        if ended and _fps_capture():
            # the game closed: now its folders can be searched for its settings files without slowing it
            asyncio.get_event_loop().create_task(_ingame_detect(ended, fresh=True))

    async def fps_menu(self, open: bool) -> None:
        """Steam's Quick Access Menu opened or closed: frame generation pauses while it's open, so FPS isn't
        sampled then."""
        FPS.menu_open = bool(open)

    async def set_fps_capture(self, on: bool, running_appid: str = "") -> bool:
        """The panel's "Measure FPS" switch (on unless switched off). Off ends the running game's session (what it
        measured so far is kept) and stops all FPS and frame gen checks."""
        data = SETTINGS.load()
        data["fps_capture"] = bool(on)
        SETTINGS.save(data)
        await self.fps_watch(running_appid if on else "")
        return _fps_capture()

    async def fps_status(self, appid: str) -> dict:
        appid = _valid_appid(appid)
        out = FPS.game_status(appid)   # the panel asks every few seconds, only while the menu is open
        if out.get("live") is not None and FPS.session:
            # MAKO / HelixSR settings can only change in the menu, so this is when they're read again
            await _plugin_fg_label(appid, FPS.session.choice)
            label = await _fg_label(appid, FPS.session.choice)
            FPS.session.fg_now = label
            out["live"]["fg"] = label or out["live"]["fg"]
        scan = _INGAME_SCANS.get(appid)
        detected = {k: scan[k] for k in ("guess", "hits")} if scan else None
        return {**out, "capture": _fps_capture(), "ingame_fg": SETTINGS.game_value(appid, "ingame_fg") or "", "ingame_fg_options": INGAME_FG,
                "ingame_detected": detected}

    async def detect_ingame_fg(self, appid: str) -> dict:
        """Searches the game's settings files for its own frame generation now (the panel's game, also when it
        isn't running)."""
        appid = _valid_appid(appid)
        if not _fps_capture():
            r = _INGAME_SCANS.get(appid) or {"guess": "", "hits": []}
            return {"guess": r["guess"], "hits": r["hits"]}
        r = await _ingame_detect(appid, fresh=True)
        return {"guess": r["guess"], "hits": r["hits"]}

    async def set_ingame_fg(self, appid: str, value: str = "") -> str:
        """The game's own frame generation as set in the game ("" for off), kept with the FPS results."""
        appid = _valid_appid(appid)
        if value in INGAME_FG:
            SETTINGS.set_game_value(appid, "ingame_fg", value)
        else:
            SETTINGS.clear_game_value(appid, "ingame_fg")
        return SETTINGS.game_value(appid, "ingame_fg") or ""

    async def log_error(self, message: str) -> None:
        decky.logger.error(f"frontend: {message}")

    async def _main(self):
        decky.logger.info("DeckyMultiFrameGen loaded")
        self._update_watch = asyncio.get_event_loop().create_task(_watch_game_updates())
        # games set up before the start-up message switch (or by hand since) get its setting
        self._splash = asyncio.get_event_loop().create_task(_apply_splash_all())
        # after a short wait, so the network is up when Steam has just started
        self._install_ping = asyncio.get_event_loop().create_task(_install_ping(INSTALL_PING_DELAY_S))
        try:
            await MAKO._main()
        except Exception:
            decky.logger.exception("MAKO startup")

    async def _unload(self):
        watch = getattr(self, "_update_watch", None)
        if watch:
            watch.cancel()
        ping = getattr(self, "_install_ping", None)
        if ping:
            ping.cancel()
        FPS.stop()
        try:
            await MAKO._unload()
        except Exception:
            decky.logger.exception("MAKO unload")
        decky.logger.info("DeckyMultiFrameGen unloaded")

    async def _uninstall(self):
        """Decky calls this when the plugin is uninstalled: the install count records the removal (if online)."""
        try:
            await asyncio.to_thread(telemetry.remove, SETTINGS, "uninstalled", timeout=3)
        except Exception:
            decky.logger.exception("install count removal")


async def _mako_install_mako():
    try:
        await asyncio.to_thread(mako_payload.ensure_renderer)
    except Exception as exc:
        decky.logger.exception("MAKO Renderer download")
        return {"success": False, "error": str(exc), "message": ""}
    return await MAKO.install_mako()


async def _mako_install_flatpak_extension(version: str):
    try:
        await asyncio.to_thread(mako_payload.ensure_flatpaks)
    except Exception as exc:
        decky.logger.exception("MAKO Flatpak download")
        return {"success": False, "error": str(exc)}
    return await MAKO.install_flatpak_extension(version)


# The frontend calls MAKO's methods as mako_<name> (src/mako/api/makoApi.ts), so they can't collide with ours.
# Two of them first download the MAKO Renderer files they install.
_MAKO_OVERRIDES = {"install_mako": _mako_install_mako, "install_flatpak_extension": _mako_install_flatpak_extension}


def _mako_method(name):
    target = _MAKO_OVERRIDES.get(name) or getattr(MAKO, name)

    async def call(self, *args, **kwargs):
        return await target(*args, **kwargs)

    call.__name__ = f"mako_{name}"
    return call


for _name, _method in inspect.getmembers(MakoPlugin, inspect.iscoroutinefunction):
    if not _name.startswith("_"):
        setattr(Plugin, f"mako_{_name}", _mako_method(_name))
