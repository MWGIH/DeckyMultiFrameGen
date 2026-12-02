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


def set_notice_seen(settings) -> None:
    data = settings.load()
    data["install_notice_seen"] = True
    settings.save(data)
