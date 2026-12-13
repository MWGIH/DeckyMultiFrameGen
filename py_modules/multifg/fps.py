"""Average output FPS of the running game, measured from gamescope, and the device it runs on.

The frame times come from gamescope's own control protocol (gamescope_control v6 request_app_performance_stats,
the query Steam itself uses): every reply is the time between the game's two most recent frames on screen, so with
frame generation the generated frames count too ("output FPS"). Each client gets its own replies, so nothing is
taken away from Steam or MangoHud's overlay. Without gamescope (desktop mode) nothing is measured.

Results are kept only in the plugin's settings folder (fps.json), per game and Use choice. Nothing is sent anywhere.
"""

import asyncio
import json
import math
import os
import pwd
import statistics
import struct
import time
from pathlib import Path

# --- device -----------------------------------------------------------------------------------------------------

_DMI = Path("/sys/class/dmi/id")
# product_name -> name, for devices whose DMI name isn't readable as it is
_DEVICE_NAMES = {
    "Jupiter": "Steam Deck LCD",
    "Galileo": "Steam Deck OLED",
}


def _dmi(field: str, root: Path = _DMI) -> str:
    try:
        return (root / field).read_text().strip()
    except OSError:
        return ""


def device_name(root: Path = _DMI) -> str:
    """e.g. "Steam Deck OLED", "ROG Ally RC71L", "Legion Go 8APU1"; "" if the firmware doesn't say."""
    product = _dmi("product_name", root)
    vendor = _dmi("sys_vendor", root)
    version = _dmi("product_version", root)
    if product in _DEVICE_NAMES:
        return _DEVICE_NAMES[product]
    # Lenovo puts a model number in product_name and the name in product_version ("Legion Go 8APU1")
    if vendor.upper().startswith("LENOVO") and version and version.lower() not in ("none", "default string"):
        return version
    junk = ("", "default string", "to be filled by o.e.m.", "system product name")
    if product.lower() in junk:
        return ""
    name = product
    short_vendor = vendor.split()[0] if vendor else ""
    if short_vendor and not product.lower().startswith(short_vendor.lower()) and vendor.lower() not in junk:
        if "asus" not in short_vendor.lower():   # ASUS products already say "ROG Ally ..."
            name = f"{short_vendor} {product}"
    return name


# --- what counts as gameplay ------------------------------------------------------------------------------------

WINDOW_S = 1.0          # frame times are grouped into windows of about a second
WARMUP_S = 30.0         # the first seconds after the game starts (splash screens, shader loading) are left out
STALL_FPS = 5.0         # windows below this are loading screens or a paused game that stopped drawing
PINNED_SHARE = 0.95     # a window within 5% of the session's top FPS sits at the cap (refresh rate or FPS limit)
PINNED_RUN_S = 10.0     # ...for at least this many seconds in a row: a menu or pause screen
DIP_RATIO = 0.8         # gameplay stretches are at most 80% of the top FPS ("big dips")
MIN_GAMEPLAY_S = 30.0   # pinned stretches are only left out when the dips add up to at least this much
MIN_SEGMENT_S = 60.0    # after a frame gen change, a stretch needs this much counted to be kept


LOW_SHARE = 0.01        # "1% low": the frame time the slowest 1% of counted frames reach (99th percentile)


def frame_pacing(times_ms: list[float]) -> dict:
    """Smoothness of the counted frames. The average frame time only restates the average FPS (1000 / FPS), so
    the 1% low is what tells a smooth 60 from a stuttery one: the slowest 1% of frames take at least
    low1_ms, which feels like low1_fps."""
    if len(times_ms) < 100:
        return {"low1_ms": None, "low1_fps": None}
    ordered = sorted(times_ms)
    p99 = ordered[min(len(ordered) - 1, int(len(ordered) * (1 - LOW_SHARE)))]
    return {"low1_ms": round(p99, 1), "low1_fps": round(1000.0 / p99, 1) if p99 > 0 else None}


MENU_RATIO = 1.8        # menus that aren't capped: a stretch running this many times faster than the gameplay around it
TIMELINE_STEP_S = 30.0  # the saved timeline averages this many seconds per point


def _runs(flags: list[bool], secs: list[float], min_s: float) -> list[bool]:
    """flags kept only where they form runs of at least min_s seconds in a row."""
    out = [False] * len(flags)
    i = 0
    while i < len(flags):
        if flags[i]:
            j = i
            while j < len(flags) and flags[j]:
                j += 1
            if sum(secs[i:j]) >= min_s:
                out[i:j] = [True] * (j - i)
            i = j
        else:
            i += 1
    return out


def _split(rates: list[float], secs: list[float]) -> float | None:
    """The FPS that best splits the windows in two groups (Otsu's method on log FPS, weighted by time):
    windows at or above it are the fast group. None when there's nothing to split."""
    pts = sorted(zip((math.log(r) for r in rates), secs))
    total = sum(w for _, w in pts)
    mean_all = sum(v * w for v, w in pts) / total
    best, cut, w0, s0 = 0.0, None, 0.0, 0.0
    for i in range(len(pts) - 1):
        w0 += pts[i][1]
        s0 += pts[i][0] * pts[i][1]
        if pts[i][0] == pts[i + 1][0]:
            continue
        w1 = total - w0
        m0, m1 = s0 / w0, (mean_all * total - s0) / w1
        between = w0 * w1 * (m0 - m1) ** 2
        if between > best:
            best, cut = between, math.exp((pts[i][0] + pts[i + 1][0]) / 2)
    return cut


def _median(values: list[tuple[float, float]]) -> float:
    """Time-weighted median of (value, seconds)."""
    values = sorted(values)
    half, acc = sum(w for _, w in values) / 2, 0.0
    for v, w in values:
        acc += w
        if acc >= half:
            return v
    return values[-1][0]


def summarize(windows: list[tuple]) -> dict:
    """windows: (seconds since the session started, frames, seconds of frames[, frame times in ms]) per window,
    in order. The frame times, where a window has them, give the 1% low (frame_pacing).

    Menus and pause screens leave the gameplay's FPS behind, so they're left out in two ways:
    - pinned: long stretches at the session's top FPS (the refresh rate or an FPS cap) when the session also has
      big dips below it. A game that sits at the top the whole time keeps everything.
    - fast: menus that aren't capped. When the windows fall in two groups, the fast one running MENU_RATIO times the
      slow one's FPS or more, stretches of PINNED_RUN_S or more in the fast group are menus (Ace Combat 8's run
      around 60 FPS next to 20 FPS gameplay). Short peaks in gameplay stay."""
    out = {"avg_fps": None, "counted_s": 0.0, "ignored_s": 0.0, "warmup_s": 0.0, "stalled_s": 0.0,
           "menus_s": 0.0, "top_fps": None, "menus_left_out": False, "menu_fps": None, "avg_ms": None,
           "low1_ms": None, "low1_fps": None, "timeline": []}
    rest, times, starts = [], [], []
    for w in windows:
        start, frames, secs = w[0], w[1], w[2]
        if secs <= 0:
            continue
        if start < WARMUP_S:
            out["warmup_s"] += secs
        elif frames / secs < STALL_FPS:
            out["stalled_s"] += secs
        else:
            rest.append((frames, secs))
            times.append(w[3] if len(w) > 3 else [])
            starts.append(start)
    if rest:
        rates_by_win = [f / s for f, s in rest]
        secs_by_win = [s for _, s in rest]
        rates = sorted(rates_by_win)
        top = rates[min(len(rates) - 1, int(len(rates) * 0.95))]
        out["top_fps"] = round(top, 1)
        # pinned at the top for PINNED_RUN_S or more: a capped menu (a short peak in gameplay doesn't count)
        pinned = _runs([r >= top * PINNED_SHARE for r in rates_by_win], secs_by_win, PINNED_RUN_S)
        dips_s = sum(s for r, s in zip(rates_by_win, secs_by_win) if r <= top * DIP_RATIO)
        menu = pinned if any(pinned) and dips_s >= MIN_GAMEPLAY_S else [False] * len(rest)
        # uncapped menus: a fast group well above the slow (gameplay) group
        cut = _split(rates_by_win, secs_by_win)
        if cut is not None:
            slow = [(r, s) for r, s in zip(rates_by_win, secs_by_win) if r < cut]
            fast = [(r, s) for r, s in zip(rates_by_win, secs_by_win) if r >= cut]
            if slow and fast and sum(s for _, s in slow) >= MIN_GAMEPLAY_S \
                    and _median(fast) >= MENU_RATIO * _median(slow):
                runs = _runs([r >= cut for r in rates_by_win], secs_by_win, PINNED_RUN_S)
                menu = [a or b for a, b in zip(menu, runs)]
        if any(menu):
            out["menus_left_out"] = True
            out["menus_s"] = sum(s for s, m in zip(secs_by_win, menu) if m)
            mf = sum(f for (f, _), m in zip(rest, menu) if m)
            out["menu_fps"] = round(mf / out["menus_s"], 1) if out["menus_s"] else None
        # a coarse timeline for the i dialog: average FPS per TIMELINE_STEP_S, and whether it was mostly menus
        buckets: dict[int, list[float]] = {}
        for st, (f, s), m in zip(starts, rest, menu):
            b = buckets.setdefault(int(st // TIMELINE_STEP_S), [0.0, 0.0, 0.0])
            b[0] += f
            b[1] += s
            b[2] += s if m else 0.0
        out["timeline"] = [[int(k * TIMELINE_STEP_S), round(f / s), 1 if ms * 2 > s else 0]
                           for k, (f, s, ms) in sorted(buckets.items()) if s > 0]
        rest = [w for w, m in zip(rest, menu) if not m]
        times = [t for t, m in zip(times, menu) if not m]
        frames = sum(f for f, _ in rest)
        secs = sum(s for _, s in rest)
        if secs > 0:
            out["avg_fps"] = round(frames / secs, 1)
            out["avg_ms"] = round(1000.0 * secs / frames, 1) if frames else None
            out["counted_s"] = secs
            out.update(frame_pacing([t for ts in times for t in ts]))
    out["ignored_s"] = out["warmup_s"] + out["stalled_s"] + out["menus_s"]
    for k in ("counted_s", "ignored_s", "warmup_s", "stalled_s", "menus_s"):
        out[k] = round(out[k], 1)
    return out


class Session:
    """Frame times of one run of one game, grouped into windows."""

    def __init__(self, appid: str, choice: str, now: float | None = None):
        self.appid = appid
        self.choice = choice
        self.started = time.time() if now is None else now
        self.mono_start = time.monotonic()
        self.windows: list[tuple] = []   # (start, frames, seconds, frame times in ms)
        self._times: list[float] = []
        self._frames = 0
        self._secs = 0.0
        self._win_start: float | None = None
        self.fg_seconds: dict[str, float] = {}   # frame generation label -> seconds it was seen
        # each time the frame gen check saw a different label: (when, when the old one was last seen, label);
        # the session is split there, so FPS with and without frame gen (or 2x and 3x) aren't averaged together
        self.fg_changes: list[tuple[float, float | None, str]] = []
        self._fg_seen_at: float | None = None
        self.fg_now = ""                         # the last check's label
        self.qam_s = 0.0                         # time the Quick Access Menu was open (not measured)

    def note_fg(self, label: str, secs: float, at: float | None = None) -> None:
        """A frame gen check's answer ("" for none): label ran for about secs."""
        at = time.monotonic() - self.mono_start if at is None else at
        self.fg_seconds[label] = self.fg_seconds.get(label, 0.0) + secs
        if not self.fg_changes or self.fg_changes[-1][2] != label:
            self.fg_changes.append((at, self._fg_seen_at, label))
        self._fg_seen_at = at

    @property
    def fg(self) -> str:
        """The frame generation the session ran with longest, e.g. "MAKO 2x"; "" for none or not known."""
        return max(self.fg_seconds, key=self.fg_seconds.get) if self.fg_seconds else ""

    def add(self, frametime_s: float, at: float | None = None, weight: float = 1.0) -> bool:
        """One frame time. weight: how much real time each sampled window stands for (sampling 1 s every 5 s
        makes it 5). True when a window was closed."""
        at = time.monotonic() - self.mono_start if at is None else at
        if frametime_s <= 0:
            return False
        if frametime_s >= WINDOW_S:
            # one frame took a second or more: a stall (loading), a window of its own
            self._close()
            self.windows.append((at, 1, frametime_s, [frametime_s * 1000.0]))
            return True
        self._weight = weight
        if self._win_start is None:
            self._win_start = at
        self._frames += 1
        self._secs += frametime_s
        self._times.append(round(frametime_s * 1000.0, 2))
        if self._secs >= WINDOW_S:
            self._close()
            return True
        return False

    def drop_partial(self) -> None:
        """Forgets the frames of the window being filled (the menu opened in the middle of it)."""
        self._frames, self._secs, self._win_start, self._times = 0, 0.0, None, []

    def _close(self) -> None:
        if self._frames:
            w = getattr(self, "_weight", 1.0)
            self.windows.append((self._win_start or 0.0, self._frames * w, self._secs * w, self._times))
        self._frames, self._secs, self._win_start, self._times = 0, 0.0, None, []

    def _segments(self) -> list[tuple[float, float, str]]:
        """(start, end, frame gen label) per stretch with one frame gen. A switch is seen up to one check late, so
        the time between the old label's last check and the new one's first is left out, and each new stretch
        starts with its own warm-up (WARMUP_S), so the change-over isn't counted."""
        if len(self.fg_changes) <= 1:
            return [(0.0, float("inf"), self.fg)]
        out = []
        for i, (at, _, label) in enumerate(self.fg_changes):
            start = 0.0 if i == 0 else at
            if i + 1 < len(self.fg_changes):
                nxt_at, last_seen, _ = self.fg_changes[i + 1]
                end = last_seen if last_seen is not None else nxt_at
            else:
                end = float("inf")
            out.append((start, end, label))
        return out

    def _summary_of(self, start: float, end: float, label: str, qam_s: float) -> dict:
        windows = [(w[0] - start, *w[1:]) for w in self.windows if start <= w[0] < end]
        out = summarize(windows)
        # MAKO and other frame generation pause while Steam's Quick Access Menu is open: that time isn't measured
        out["qam_s"] = round(qam_s, 1)
        out["ignored_s"] = round(out["ignored_s"] + qam_s, 1)
        length = min(end, time.monotonic() - self.mono_start) - start
        return {**out, "appid": self.appid, "choice": self.choice, "fg": label,
                "started": int(self.started + start), "length_s": round(max(length, 0.0), 1)}

    def summaries(self) -> list[dict]:
        """One result per stretch with one frame gen, oldest first. When frame gen changed, stretches with less than
        MIN_SEGMENT_S counted are dropped (too short to say anything)."""
        segs = self._segments()
        out = [self._summary_of(a, b, label, self.qam_s if i == len(segs) - 1 else 0.0)
               for i, (a, b, label) in enumerate(segs)]
        if len(out) > 1:
            out = [o for o in out if o["avg_fps"] is not None and o["counted_s"] >= MIN_SEGMENT_S]
        return out

    def summary(self) -> dict:
        """The current stretch (the frame gen running now): what the panel shows while the game runs."""
        a, b, label = self._segments()[-1]
        return self._summary_of(a, b, label, self.qam_s)


# --- storage (local only) ---------------------------------------------------------------------------------------

class Store:
    """fps.json: {appid: {key: {"last": summary, "device": name}}}, key = Use choice, plus "|<frame gen>" when it
    was known (e.g. "mako|MAKO 2x"), so each multiplier keeps its own result. Kept here; only with the user's
    "Share FPS results" switch on is a finished session's average also sent (telemetry.share_fps)."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_session(self, summary: dict, device: str) -> None:
        if summary.get("avg_fps") is None:
            return   # nothing counted (e.g. quit during the warm-up): keep the last result
        data = self.load()
        key = summary["choice"] + (f"|{summary['fg']}" if summary.get("fg") else "")
        data.setdefault(summary["appid"], {})[key] = {"last": summary, "device": device}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        tmp.replace(self.path)

    def game(self, appid: str) -> dict:
        return self.load().get(appid, {})


# --- gamescope's control protocol over Wayland ------------------------------------------------------------------

class GamescopeUnavailable(Exception):
    pass


def _wl_string(s: str) -> bytes:
    raw = s.encode() + b"\0"
    return struct.pack("<I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


def _wl_msg(obj: int, opcode: int, payload: bytes = b"") -> bytes:
    return struct.pack("<II", obj, ((8 + len(payload)) << 16) | opcode) + payload


def _read_string(payload: bytes, pos: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<I", payload, pos)
    pos += 4
    s = payload[pos:pos + max(n - 1, 0)].decode(errors="replace")
    return s, pos + n + (-n % 4)


def gamescope_sockets(uid: int | None = None) -> list[Path]:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or ""
    dirs = [Path(runtime)] if runtime else []
    if uid is not None:
        dirs.append(Path(f"/run/user/{uid}"))
    names = [os.environ.get("GAMESCOPE_WAYLAND_DISPLAY") or "", "gamescope-0"]
    out = []
    for d in dirs:
        for n in names:
            if n and (d / n).exists() and d / n not in out:
                out.append(d / n)
        try:
            out += sorted(p for p in d.glob("gamescope-*") if not p.name.endswith(".lock") and p not in out)
        except OSError:
            pass
    return out


CONTROL = "gamescope_control"
PERF_VERSION = 6
_REQ_PERF = 6      # gamescope_control.request_app_performance_stats
_EV_PERF = 3       # gamescope_control.app_performance_stats


class GamescopeControl:
    """A minimal Wayland client: binds gamescope_control and asks for one app's frame times."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer
        self.control_id = 0
        self.version = 0
        self._pending: int | None = None
        self._events: asyncio.Queue = asyncio.Queue()
        self._reader_task: asyncio.Task | None = None

    async def _pump(self) -> None:
        """Reads every message in one task, so a timeout never cuts a message in half."""
        try:
            while True:
                await self._events.put(await self._read())
        except Exception as e:
            await self._events.put(e)

    @classmethod
    async def connect(cls, uid: int | None = None) -> "GamescopeControl":
        last = None
        for path in gamescope_sockets(uid):
            try:
                reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(str(path)), 2)
            except (OSError, asyncio.TimeoutError) as e:
                last = e
                continue
            gc = cls(reader, writer)
            try:
                if await gc._bind():
                    return gc
            except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, struct.error) as e:
                last = e
            gc.close()
        raise GamescopeUnavailable(f"no gamescope with frame time queries ({last or 'no gamescope socket'})")

    async def _read(self) -> tuple[int, int, bytes]:
        head = await self.reader.readexactly(8)
        obj, word = struct.unpack("<II", head)
        size, opcode = word >> 16, word & 0xFFFF
        payload = await self.reader.readexactly(size - 8) if size > 8 else b""
        return obj, opcode, payload

    async def _bind(self) -> bool:
        # wl_display(1).get_registry(new_id 2), then sync(new_id 3) so the globals' end is known
        self.writer.write(_wl_msg(1, 1, struct.pack("<I", 2)) + _wl_msg(1, 0, struct.pack("<I", 3)))
        await self.writer.drain()
        name = version = None
        while True:
            obj, opcode, payload = await asyncio.wait_for(self._read(), 2)
            if obj == 1 and opcode == 0:   # wl_display.error
                return False
            if obj == 2 and opcode == 0:   # wl_registry.global(name, interface, version)
                (gname,) = struct.unpack_from("<I", payload, 0)
                iface, pos = _read_string(payload, 4)
                (gver,) = struct.unpack_from("<I", payload, pos)
                if iface == CONTROL:
                    name, version = gname, gver
            if obj == 3 and opcode == 0:   # wl_callback.done
                break
        if name is None or version < PERF_VERSION:
            return False
        self.version = PERF_VERSION
        self.control_id = 4
        # wl_registry.bind(name, new_id: interface, version, id)
        self.writer.write(_wl_msg(2, 0, struct.pack("<I", name) + _wl_string(CONTROL)
                                  + struct.pack("<II", PERF_VERSION, self.control_id)))
        await self.writer.drain()
        self._reader_task = asyncio.get_event_loop().create_task(self._pump())
        return True

    async def frametime(self, appid: int, timeout: float) -> float | None:
        """Seconds between the app's next frame on screen and the one before; None if it shows none in time.
        gamescope answers each request once, at the app's next frame, so a request still unanswered after a
        timeout is not sent again (that would bring two answers for one frame)."""
        if self._pending != appid:
            self.writer.write(_wl_msg(self.control_id, _REQ_PERF, struct.pack("<I", appid)))
            await self.writer.drain()
            self._pending = appid
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            try:
                event = await asyncio.wait_for(self._events.get(), left)
            except asyncio.TimeoutError:
                return None
            if isinstance(event, Exception):
                raise GamescopeUnavailable(f"gamescope connection ended ({event or type(event).__name__})")
            obj, opcode, payload = event
            if obj == 1 and opcode == 0:
                raise GamescopeUnavailable("gamescope closed the connection with an error")
            if obj == self.control_id and opcode == _EV_PERF and len(payload) >= 12:
                app, lo, hi = struct.unpack_from("<III", payload, 0)
                if app == appid:
                    self._pending = None
                    return ((hi << 32) | lo) / 1e9

    def close(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
        try:
            self.writer.close()
        except Exception:
            pass


# --- the monitor the plugin runs --------------------------------------------------------------------------------

SAVE_EVERY_S = 60.0
# FPS is sampled, not read every frame: about a second of frames every SAMPLE_EVERY_S, each sample standing for
# the time until the next one. Over a session the average is the same, for a fifth of the work.
SAMPLE_EVERY_S = 5.0
FG_PROBE_S = 30.0   # frame gen checks while the game runs, the first after the warm-up
# the panel says the Quick Access Menu is open again every few seconds while it is; without that it counts as closed
# (a "closed" that never arrived, e.g. the panel unmounted first, left FPS unmeasured for the rest of the game)
MENU_LEASE_S = 8.0


class FpsMonitor:
    def __init__(self, store: Store, user: str | None = None, log=None, fg_probe=None):
        """fg_probe: async (appid, choice) -> the frame generation running, e.g. "MAKO 2x" ("" for none)."""
        self.store = store
        self.fg_probe = fg_probe
        self.log = log
        try:
            self.uid = pwd.getpwnam(user).pw_uid if user else None
        except KeyError:
            self.uid = None
        self.on_finish = None     # (summary, device) -> None, after a session's result is saved (FPS sharing)
        self.session: Session | None = None
        self.status = "idle"      # idle | measuring | waiting | menu | unavailable
        self._menu_until = 0.0    # Steam's Quick Access Menu open until then (monotonic), from the panel
        self.error = ""
        self._task: asyncio.Task | None = None
        self._device: str | None = None

    @property
    def menu_open(self) -> bool:
        return time.monotonic() < self._menu_until

    @menu_open.setter
    def menu_open(self, open: bool) -> None:
        self._menu_until = time.monotonic() + MENU_LEASE_S if open else 0.0

    @property
    def device(self) -> str:
        if self._device is None:
            self._device = device_name()
        return self._device

    def watch(self, appid: str, choice: str) -> None:
        """The game now running ("" when none). A new game ends the last one's session and keeps its result."""
        if self.session and self.session.appid == appid:
            return
        self._finish()
        if appid and appid.isdigit() and 0 < int(appid) < 2 ** 32:
            self.session = Session(appid, choice)
            self._task = asyncio.get_event_loop().create_task(self._run(self.session))

    def _finish(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        if self.session:
            self.session._close()
            results = self.session.summaries()
            for summary in results:
                self.store.save_session(summary, self.device)
            self.session = None
            for summary in results:
                if self.on_finish and summary.get("avg_fps") is not None:
                    try:
                        self.on_finish(summary, self.device)
                    except Exception as e:
                        if self.log:
                            self.log(f"FPS result hand-off failed: {e}")
        self.status = "idle"

    async def _probe_fg(self, session: Session) -> None:
        await asyncio.sleep(WARMUP_S)
        while self.fg_probe:
            try:
                label = await self.fg_probe(session.appid, session.choice)
                session.fg_now = label
                session.note_fg(label or "", FG_PROBE_S)   # "" (none) too: switching frame gen off splits the session
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if self.log:
                    self.log(f"frame generation check failed: {e}")
            await asyncio.sleep(FG_PROBE_S)

    async def _run(self, session: Session) -> None:
        gc = None
        probe = asyncio.get_event_loop().create_task(self._probe_fg(session))
        try:
            gc = await GamescopeControl.connect(self.uid)
            self.status = "measuring"
            last_save = time.monotonic()
            stale = False
            while True:
                if self.menu_open:
                    # frame generation (MAKO's at least) stops while the menu is open: not measured
                    if not stale:
                        session.drop_partial()
                    stale = True
                    self.status = "menu"
                    await asyncio.sleep(0.5)
                    session.qam_s += 0.5
                    continue
                ft = await gc.frametime(int(session.appid), 2.0)
                if stale:
                    stale = False   # the answer to a request sent before the menu opened: a menu frame
                    continue
                if ft is None:
                    self.status = "waiting"   # nothing on screen from the game (Steam overlay, loading, paused)
                    continue
                self.status = "measuring"
                if session.add(ft, weight=SAMPLE_EVERY_S / WINDOW_S):
                    await asyncio.sleep(max(0.0, SAMPLE_EVERY_S - WINDOW_S))
                if time.monotonic() - last_save > SAVE_EVERY_S:
                    # saved as it goes, so a crash or a power-off keeps what was measured
                    for summary in session.summaries():
                        self.store.save_session(summary, self.device)
                    last_save = time.monotonic()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.status = "unavailable"
            self.error = str(e)
            if self.log:
                self.log(f"FPS measuring stopped: {e}")
        finally:
            probe.cancel()
            if gc:
                gc.close()

    def stop(self) -> None:
        self._finish()

    def game_status(self, appid: str) -> dict:
        live = None
        if self.session and self.session.appid == appid:
            live = self.session.summary()
            live["fg"] = self.session.fg_now or live["fg"]
        saved = self.store.game(appid)
        return {"device": self.device, "status": self.status if live else "idle", "error": self.error,
                "live": live, "saved": {c: v.get("last") for c, v in saved.items()}}
