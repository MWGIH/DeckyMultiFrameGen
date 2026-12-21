"""MAKO for games started by a launcher that draws its own window with Vulkan.

MAKO's launcher (~/.local/bin/mako-run) exports MAKO's Vulkan layer and a profile for everything it starts, so the
layer also loads into the game's launcher. MAKO's Renderer keeps out of a few Windows launchers by name (Ubisoft
Connect, EA app, ...), but not out of XIVLauncher, which FINAL FANTASY XIV players on the Deck use (through XLM, the
"XLCore [XLM]" compatibility tool, or the XIVLauncher Flatpak). XIVLauncher.Core is a Linux program whose window is
drawn with SDL3's GPU API, which is Vulkan on Linux, so MAKO took over the launcher's own window and the launcher
didn't start.

For these games MAKO's launcher is started with MAKO_PROFILE set to a profile that doesn't exist. The Renderer then
skips its fallback profile (findProfile in MAKO's engine: an unknown MAKO_PROFILE matches nothing, and MAKO's wrapper
only sets MAKO_PROFILE_FALLBACK when MAKO_PROFILE is empty) and picks a profile by the process's own executable
instead: the launcher matches none and runs untouched, and the game's executable matches the game's MAKO profile,
whose matched processes ("active_in") are set to the game's executable here.
"""

import re

# MAKO_PROFILE for these games: no MAKO profile can have this name ("/" isn't allowed in one: validate_profile_name)
NO_PROFILE = "multifg/game-only"
# Through env, so it reaches MAKO's launcher wherever that sits: a shell assignment only works at the start of the
# launch options, and another tool's launcher in front (e.g. "~/.dlo/run %command%") would take it as its program
ASSIGNMENT = f"env MAKO_PROFILE={NO_PROFILE}"
# the setting as it appears in launch options, quoted or not, with env or as 1.22.0's bare assignment
ASSIGNMENT_RE = r"""(?:env\s+)?MAKO_PROFILE=(?:'multifg/game-only'|"multifg/game-only"|multifg/game-only)\s+"""

GAMES = [
    {
        "name": "FINAL FANTASY XIV Online",
        # Steam's FINAL FANTASY XIV Online and its Free Trial (XLM is set as their compatibility tool)
        "appids": {"39210", "312060"},
        # a non-Steam shortcut to XIVLauncher (Flatpak dev.goats.xivlauncher, XIVLauncher.Core, XLM)
        "shortcut": re.compile(r"xivlauncher|xlcore|(^|[/\s])xlm(\s|$)", re.IGNORECASE),
        "processes": ["ffxiv_dx11.exe"],
        # matched processes MAKO's own capture may have saved for the game that are its launchers: kept out, or
        # the launcher would match the profile again
        "launchers": re.compile(r"^(xivlauncher.*|xlcore.*|xlm|xlm\.sh|ffxivboot(64)?\.exe|ffxivlauncher(64)?\.exe)$",
                                re.IGNORECASE),
    },
]


def game_for(appid: str, shortcut: dict | None = None) -> dict | None:
    """The entry of GAMES for a Steam game's appid, or for a non-Steam shortcut ({exe, launch}) that starts
    XIVLauncher; None for any other game."""
    for game in GAMES:
        if str(appid) in game["appids"]:
            return game
        if shortcut and game["shortcut"].search(f"{shortcut.get('exe') or ''} {shortcut.get('launch') or ''}"):
            return game
    return None


def _processes(service, config: dict) -> list[str]:
    return list(service._processes_for_config(config))


def ensure_profile(service, appid: str, display_name: str, game: dict) -> dict:
    """Makes MAKO's profile for the game match the game's executable and not its launcher: the game's profile
    (bound to its appid) gets the game's processes added and launcher names taken out; with no profile for the game
    yet, one is made the way MAKO's own "save profile for this game" makes one (a copy of the current profile).
    service is MAKO's ConfigurationService. Returns {ok, profile, changed} or {ok: False, error}."""
    from mako_plugin import configuration, profile_storage

    appid = str(appid)
    wanted = list(game["processes"])
    profile_data = service._get_profile_data()
    service.migrate_profile_metadata_if_needed()
    metadata = service._read_profile_metadata(profile_data)
    target = next((name for name in metadata
                   if profile_storage.metadata_steam_app_id(metadata, name) == appid
                   and name in profile_data["profiles"]), None)
    if target is None:
        # MAKO's capture with the game's processes in place of the running ones it would look for
        detect = configuration.detect_processes_for_steam_app
        configuration.detect_processes_for_steam_app = lambda _appid: list(wanted)
        try:
            r = service.capture_game_profile(appid, display_name or game["name"])
        finally:
            configuration.detect_processes_for_steam_app = detect
        if not r.get("success"):
            return {"ok": False, "error": r.get("error") or "Couldn't make a MAKO profile for the game"}
        target = r.get("profile_name")
        profile_data = service._get_profile_data()
        changed = True
    else:
        changed = False
    config = profile_data["profiles"][target]
    current = _processes(service, config)
    kept = [name for name in current if not game["launchers"].match(name.strip())]
    known = {name.casefold() for name in kept}
    kept += [name for name in wanted if name.casefold() not in known]
    if kept != current:
        config["active_in"] = ", ".join(kept)
        service._save_profile_data(profile_data)
        script = service.update_mako_script_from_profile_data(profile_data)
        if not script.get("success"):
            return {"ok": False, "error": script.get("error") or "Couldn't update MAKO's launcher"}
        changed = True
    return {"ok": True, "profile": target, "changed": changed}
