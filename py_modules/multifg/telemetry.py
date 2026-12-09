"""Anonymous install count: one small ping when the plugin is installed or updated, nothing at other times.

What is sent: a random install ID made on this device, the plugin version, whether it's a test build, the device type
and the OS version. No games, settings, Steam account or file paths. The user can turn it off in Backends: the plugin
then tells the server to mark its record as removed (deleted for good 30 days later) and forgets its ID. Uninstalling
the plugin sends the same removal, with reason "uninstalled", but keeps the ID: Decky uninstalls a plugin before it
installs an update, and the update's ping restores the record.

State lives in the plugin's settings.json: install_count (off only when False), install_id, last_ping_version,
last_ping (the last body sent, shown by "What gets sent") and install_notice_seen.
"""

import json
import os
import re
import subprocess
import uuid
from pathlib import Path

from . import fps

ENDPOINT = "https://europe-west2-steamstats-b40dd.cloudfunctions.net"
TIMEOUT_S = 5
_OS_RELEASE = Path("/etc/os-release")
_SAFE = re.compile(r"[^\w .()+-]")


def _clean(text: str, default: str = "Other") -> str:
    text = _SAFE.sub("", text or "").strip()[:48]
    return text or default


def os_name(path: Path = _OS_RELEASE) -> str:
    """e.g. "SteamOS 3.7.13", "Bazzite 42"; "Other" when it can't be read."""
    values = {}
    try:
        for line in path.read_text().splitlines():
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"')
    except OSError:
        return "Other"
    name = values.get("NAME") or values.get("ID") or ""
    version = values.get("VERSION_ID") or ""
    return _clean(f"{name} {version}")


def enabled(settings) -> bool:
    return settings.load().get("install_count", True) is not False


def payload(install_id: str, version: str) -> dict:
    return {
        "install_id": install_id,
        "version": version,
        "channel": "test" if "-test." in (version or "") else "main",
        "device": _clean(fps.device_name()),
        "os": os_name(),
    }


def _env() -> dict:
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG", "")
    return env


def _post(path: str, body: dict, timeout: float = TIMEOUT_S) -> bool:
    """POSTs body as JSON with curl (Decky's bundled Python has no CA certificates, the other downloads use curl too).
    True on a 2xx answer."""
    result = subprocess.run(
        ["curl", "-fsS", "-m", str(int(timeout)), "-A", "DeckyMultiFrameGen", "-H", "Content-Type: application/json",
         "--data-binary", "@-", f"{ENDPOINT}/{path}"],
        input=json.dumps(body), capture_output=True, text=True, env=_env(), timeout=timeout + 2,
    )
    if result.returncode != 0:
        raise OSError(f"{path}: {(result.stderr or '').strip()[-200:]}")
    return True


def _post_json(path: str, body: dict, timeout: float = TIMEOUT_S) -> dict:
    """Like _post, returning the answer's JSON ({} when it has none)."""
    result = subprocess.run(
        ["curl", "-fsS", "-m", str(int(timeout)), "-A", "DeckyMultiFrameGen", "-H", "Content-Type: application/json",
         "--data-binary", "@-", f"{ENDPOINT}/{path}"],
        input=json.dumps(body), capture_output=True, text=True, env=_env(), timeout=timeout + 2,
    )
    if result.returncode != 0:
        raise OSError(f"{path}: {(result.stderr or '').strip()[-200:]}")
    try:
        out = json.loads(result.stdout or "{}")
        return out if isinstance(out, dict) else {}
    except ValueError:
        return {}


def ping_if_needed(settings, version: str, post=_post) -> bool:
    """Sends the ping on a new install or a version change. True if one was sent. Errors are left to the caller,
    which logs them: the next Steam start tries again, because last_ping_version is saved only after a send works."""
    if not enabled(settings):
        return False
    data = settings.load()
    if data.get("last_ping_version") == version and data.get("install_id"):
        return False
    install_id = data.get("install_id") or str(uuid.uuid4())
    if install_id != data.get("install_id"):
        data["install_id"] = install_id
        settings.save(data)
    body = payload(install_id, version)
    if not post("ping", body):
        return False
    data = settings.load()
    data["last_ping_version"] = version
    data["last_ping"] = body
    settings.save(data)
    return True


def remove(settings, reason: str, post=_post, timeout: float = TIMEOUT_S) -> bool:
    """Tells the server this install is gone (reason "disabled" or "uninstalled").

    "disabled" (the switch turned off) forgets the ID here, even when the request fails, so nothing more is sent.
    "uninstalled" keeps it: Decky uninstalls a plugin before installing its update (and keeps its settings folder),
    so the updated plugin's next ping carries the same ID, and the server puts that record back instead of counting a
    new install. A real uninstall leaves the record removed."""
    data = settings.load()
    install_id = data.get("install_id")
    sent = False
    if install_id:
        try:
            sent = post("forget", {"install_id": install_id, "reason": reason}, timeout)
        except Exception:
            sent = False
    keys = ("last_ping_version",) if reason == "uninstalled" else ("install_id", "last_ping_version", "last_ping")
    for key in keys:
        data.pop(key, None)
    settings.save(data)
    return sent


def set_enabled(settings, on: bool) -> None:
    """The Backends switch. Turning it off removes this install; turning it on makes a new ID at the next ping."""
    if not on:
        remove(settings, "disabled")
    data = settings.load()
    data["install_count"] = bool(on)
    data["install_notice_seen"] = True
    settings.save(data)


def status(settings) -> dict:
    data = settings.load()
    return {
        "enabled": enabled(settings),
        "notice_seen": bool(data.get("install_notice_seen")),
        "last_ping": data.get("last_ping"),
    }


# --- FPS sharing (off unless the user turns it on) ---------------------------------------------------------------

MIN_SHARE_S = 120          # a session needs this much counted gameplay to be shared
OUTBOX_MAX = 50            # results kept to send later when offline
COMMUNITY_CACHE_S = 86400
_FG_SAFE = re.compile(r"[^\w .()+:-]")


def fps_sharing(settings) -> dict:
    data = settings.load()
    share = data.get("fps_share") is True
    return {"share": share, "community": share and data.get("fps_community") is True}


def set_fps_share(settings, on: bool) -> dict:
    """Turning sharing off also turns community FPS off (it's only for people who share) and drops unsent results."""
    data = settings.load()
    data["fps_share"] = bool(on)
    if not on:
        data["fps_community"] = False
        data.pop("fps_outbox", None)
        data.pop("fps_share_key", None)
    settings.save(data)
    return fps_sharing(settings)


def set_fps_community(settings, on: bool) -> dict:
    data = settings.load()
    data["fps_community"] = bool(on) and data.get("fps_share") is True
    settings.save(data)
    return fps_sharing(settings)


def fps_report(summary: dict, device: str, version: str) -> dict | None:
    """What one finished session shares, or None when it isn't shared: a non-Steam game (app ID 2^31 and up, its
    name could be personal), or too little gameplay counted."""
    appid = str(summary.get("appid") or "")
    if not appid.isdigit() or not 0 < int(appid) < 2 ** 31:
        return None
    if summary.get("avg_fps") is None or (summary.get("counted_s") or 0) < MIN_SHARE_S:
        return None
    out = {
        "appid": appid,
        "choice": summary.get("choice") or "none",
        "fg": _FG_SAFE.sub("", summary.get("fg") or "").strip()[:48],
        "avg_fps": round(float(summary["avg_fps"]), 1),
        "counted_s": round(float(summary["counted_s"])),
        "device": _clean(device),
        "version": version,
    }
    low = summary.get("low1_fps")
    if low is not None and 0 < float(low) <= float(summary["avg_fps"]):
        out["low1_fps"] = round(float(low), 1)
    return out


def share_fps(settings, summary: dict, device: str, version: str, post=_post_json) -> int:
    """Sends a finished session's result (and any kept from offline times) when sharing is on. Returns how many
    were sent; what couldn't be sent stays in fps_outbox for the next time.

    Each send carries the device's sharing key (fps_share_key; the server makes one with the first result). The
    server doesn't keep it with the results: it only lets this device read community results."""
    if not fps_sharing(settings)["share"]:
        return 0
    data = settings.load()
    outbox = list(data.get("fps_outbox") or [])
    report = fps_report(summary, device, version) if summary else None
    if report:
        outbox.append(report)
    key = data.get("fps_share_key")
    sent, left = 0, []
    for item in outbox:
        if left:
            left.append(item)   # offline: keep the rest without trying each
            continue
        try:
            answer = post("fps", {**item, "share_key": key} if key else item)
            key = (answer or {}).get("share_key") if isinstance(answer, dict) else None
            key = key if isinstance(key, str) and re.fullmatch(r"[0-9a-f]{32}", key) else data.get("fps_share_key")
            sent += 1
        except Exception:
            left.append(item)
    data = settings.load()
    if key and data.get("fps_share") is True:
        data["fps_share_key"] = key
    if left:
        data["fps_outbox"] = left[-OUTBOX_MAX:]
    else:
        data.pop("fps_outbox", None)
    settings.save(data)
    return sent


def _get_json(path: str, key: str = "", timeout: float = TIMEOUT_S) -> dict:
    result = subprocess.run(
        ["curl", "-fsS", "-m", str(int(timeout)), "-A", "DeckyMultiFrameGen", "-H", f"X-Share-Key: {key}",
         f"{ENDPOINT}/{path}"],
        capture_output=True, text=True, env=_env(), timeout=timeout + 2,
    )
    if result.returncode != 0:
        raise OSError(f"{path.split('?')[0]}: {(result.stderr or '').strip()[-200:]}")
    return json.loads(result.stdout)


_community_cache: dict = {}


def community(settings, appid: str, device: str, get=_get_json, now=None) -> dict:
    """Other players' averages for one game on this device type, only while sharing and Show community FPS are both
    on. Cached for a day. {"results": [{choice, fg, device, count, avg}], "error": ""}"""
    import time
    from urllib.parse import urlencode
    state = fps_sharing(settings)
    if not state["community"]:
        return {"results": [], "error": "", "off": True}
    share_key = settings.load().get("fps_share_key") or ""
    if not share_key:
        # the server hands out the key with this device's first shared result
        return {"results": [], "error": "", "needs_share": True}
    now = time.time() if now is None else now
    key = (appid, _clean(device))
    hit = _community_cache.get(key)
    if hit and now - hit[0] < COMMUNITY_CACHE_S:
        return hit[1]
    try:
        data = get("community?" + urlencode({"appid": appid, "device": _clean(device)}), share_key)
        out = {"results": [r for r in data.get("results", []) if isinstance(r, dict)], "error": ""}
        _community_cache[key] = (now, out)
        return out
    except Exception as e:
        return {"results": hit[1]["results"] if hit else [], "error": str(e)}


def set_notice_seen(settings) -> None:
    data = settings.load()
    data["install_notice_seen"] = True
    settings.save(data)
