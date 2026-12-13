"""Average output FPS: gameplay heuristic, device names, storage and the gamescope_control client."""
import asyncio
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py_modules"))

from multifg import fps  # noqa: E402


def windows(spec, start=fps.WARMUP_S):
    """spec: [(fps, seconds), ...] -> one-second windows starting after the warm-up."""
    out, t = [], start
    for rate, secs in spec:
        for _ in range(secs):
            out.append((t, int(rate), 1.0))
            t += 1
    return out


class SummarizeTests(unittest.TestCase):
    def test_menus_at_cap_left_out_when_gameplay_dips(self):
        # 2 minutes of menu at 90, 5 minutes of gameplay at 35, menu again
        s = fps.summarize(windows([(90, 120), (35, 300), (90, 60)]))
        self.assertTrue(s["menus_left_out"])
        self.assertEqual(s["avg_fps"], 35.0)
        self.assertEqual(s["menus_s"], 180.0)
        self.assertEqual(s["counted_s"], 300.0)

    def test_game_at_cap_all_the_time_keeps_everything(self):
        s = fps.summarize(windows([(90, 200), (88, 20), (90, 100)]))
        self.assertFalse(s["menus_left_out"])
        self.assertGreater(s["avg_fps"], 89)
        self.assertEqual(s["counted_s"], 320.0)

    def test_short_dips_dont_drop_the_cap(self):
        # 20 s below the cap is not enough gameplay to call the rest menus
        s = fps.summarize(windows([(90, 200), (40, 20), (90, 100)]))
        self.assertFalse(s["menus_left_out"])

    def test_ten_second_menu_left_out(self):
        s = fps.summarize(windows([(35, 60), (90, 10), (35, 60)]))
        self.assertTrue(s["menus_left_out"])
        self.assertEqual(s["menus_s"], 10.0)

    def test_short_peaks_in_gameplay_stay(self):
        spec = []
        for _ in range(30):
            spec += [(40, 8), (60, 2)]   # 2-second peaks, never 5 in a row
        s = fps.summarize(windows(spec))
        self.assertFalse(s["menus_left_out"])
        self.assertAlmostEqual(s["avg_fps"], 44.0, places=1)

    def test_warmup_and_stalls_ignored(self):
        w = windows([(90, 20)], start=0) + windows([(2, 10), (45, 60)])
        s = fps.summarize(w)
        self.assertEqual(s["warmup_s"], 20.0)
        self.assertEqual(s["stalled_s"], 10.0)
        self.assertEqual(s["ignored_s"], 30.0)
        self.assertEqual(s["avg_fps"], 45.0)

    def test_uncapped_menus_left_out(self):
        # Ace Combat 8: menus run uncapped (50-70, never pinned near one top) next to ~20 FPS gameplay
        spec = []
        for i in range(60):
            spec.append((50 + (i * 7) % 21, 1))       # 1 min of menus, 50-70 FPS
        for i in range(300):
            spec.append((18 + (i * 3) % 6, 1))        # 5 min of gameplay, 18-23 FPS
        for i in range(40):
            spec.append((55 + (i * 5) % 15, 1))       # menus again
        s = fps.summarize(windows(spec))
        self.assertTrue(s["menus_left_out"])
        self.assertEqual(s["menus_s"], 100.0)
        self.assertLess(s["avg_fps"], 21)
        self.assertGreater(s["menu_fps"], 50)
        self.assertTrue(any(p[2] for p in s["timeline"]))
        self.assertFalse(all(p[2] for p in s["timeline"]))

    def test_moderate_fps_changes_stay(self):
        # outdoors about 28, indoors about 45 (varying, not at a cap): both gameplay
        indoors = [(38 + (i * 5) % 15, 1) for i in range(60)]
        s = fps.summarize(windows([(28, 120)] + indoors + [(28, 120)] + indoors))
        self.assertFalse(s["menus_left_out"])
        self.assertEqual(s["counted_s"], 360.0)

    def test_short_fast_peaks_stay(self):
        spec = []
        for _ in range(30):
            spec += [(20, 9), (60, 1)]   # 1-second spikes (a cutscene cut, a loading frame burst)
        s = fps.summarize(windows(spec))
        self.assertFalse(s["menus_left_out"])

    def test_no_frame_times_no_low(self):
        s = fps.summarize(windows([(45, 60)]))
        self.assertEqual(s["avg_ms"], 22.2)
        self.assertIsNone(s["low1_ms"])

    def test_menu_frame_times_left_out(self):
        w = [(t, f, sec, [1000 / 90] * 90) if f == 90 else (t, f, sec, [1000 / 35] * 35)
             for t, f, sec in windows([(90, 120), (35, 300)])]
        s = fps.summarize(w)
        self.assertTrue(s["menus_left_out"])
        self.assertEqual(s["low1_fps"], 35.0)

    def test_nothing_counted(self):
        self.assertIsNone(fps.summarize(windows([(60, 10)], start=0))["avg_fps"])


class SessionTests(unittest.TestCase):
    def test_frames_grouped_into_windows(self):
        s = fps.Session("1", "optiscaler", now=0)
        t = 0.0
        for _ in range(100):           # 100 frames at 40 fps = 2.5 s
            t += 0.025
            s.add(0.025, at=t)
        s._close()
        self.assertEqual(sum(w[1] for w in s.windows), 100)
        self.assertAlmostEqual(sum(w[2] for w in s.windows), 2.5)
        self.assertEqual(sum(len(w[3]) for w in s.windows), 100)

    def test_one_percent_low_from_frame_times(self):
        # 60 s after the warm-up at 60 FPS, with a 50 ms hitch every 50th frame (2% of frames)
        s = fps.Session("1", "optiscaler", now=0)
        t, n = 0.0, 0
        while t < fps.WARMUP_S + 60:
            n += 1
            ft = 0.05 if n % 50 == 0 else 1 / 60
            t += ft
            s.add(ft, at=t)
        out = s.summary()
        self.assertEqual(out["low1_ms"], 50.0)
        self.assertEqual(out["low1_fps"], 20.0)
        self.assertAlmostEqual(out["avg_ms"], 1000 / out["avg_fps"], delta=0.2)

    def test_smooth_game_low_matches_average(self):
        s = fps.Session("1", "optiscaler", now=0)
        t = 0.0
        while t < fps.WARMUP_S + 60:
            t += 0.025
            s.add(0.025, at=t)
        out = s.summary()
        self.assertEqual(out["low1_ms"], 25.0)
        self.assertEqual(out["low1_fps"], 40.0)

    def test_sampled_window_stands_for_its_interval(self):
        s = fps.Session("1", "none", now=0)
        closed = [s.add(0.025, at=i * 0.025, weight=5) for i in range(40)]
        self.assertEqual(closed.count(True), 1)
        _, frames, secs, _ = s.windows[0]
        self.assertAlmostEqual(frames / secs, 40.0)
        self.assertAlmostEqual(secs, 5.0)

    def test_menu_time_ignored(self):
        s = fps.Session("1", "mako", now=0)
        s.qam_s = 12.0
        self.assertEqual(s.summary()["ignored_s"], 12.0)
        self.assertEqual(s.summary()["qam_s"], 12.0)

    def test_long_frame_is_its_own_window(self):
        s = fps.Session("1", "none", now=0)
        s.add(0.02, at=1)
        s.add(3.0, at=4)
        self.assertEqual(s.windows[-1], (4, 1, 3.0, [3000.0]))


class MenuTests(unittest.TestCase):
    def test_menu_counts_closed_when_the_panel_stops_saying_so(self):
        m = fps.FpsMonitor(fps.Store(Path(tempfile.mkdtemp()) / "fps.json"), "", None, None)
        self.assertFalse(m.menu_open)
        m.menu_open = True
        self.assertTrue(m.menu_open)
        m._menu_until -= fps.MENU_LEASE_S + 1   # no word from the panel since
        self.assertFalse(m.menu_open)
        m.menu_open = True
        m.menu_open = False
        self.assertFalse(m.menu_open)


class FgTests(unittest.TestCase):
    def test_longest_frame_gen_kept(self):
        s = fps.Session("1", "mako", now=0)
        s.note_fg("MAKO 2x", 30)
        s.note_fg("MAKO 3x", 300)
        self.assertEqual(s.summary()["fg"], "MAKO 3x")
        self.assertEqual(fps.Session("1", "none", now=0).summary()["fg"], "")


class FgSplitTests(unittest.TestCase):
    @staticmethod
    def play(s, start, end, fps_value):
        for t in range(start, end):
            s.windows.append((float(t), fps_value, 1.0))

    def test_frame_gen_switch_splits_the_session(self):
        s = fps.Session("1", "mako", now=0)
        self.play(s, 0, 600, 40)        # 10 min without frame gen
        self.play(s, 600, 1200, 80)     # then 10 min with MAKO 2x
        for t in range(30, 600, 30):
            s.note_fg("", 30, at=t)
        for t in range(630, 1200, 30):
            s.note_fg("MAKO 2x", 30, at=t)
        out = s.summaries()
        self.assertEqual([o["fg"] for o in out], ["", "MAKO 2x"])
        self.assertEqual([o["avg_fps"] for o in out], [40.0, 80.0])
        # the switch is seen up to one check late, then a warm-up: nothing from 570 s to 660 s is counted
        self.assertEqual(out[1]["counted_s"], 540.0)
        self.assertEqual(s.summary()["fg"], "MAKO 2x")

    def test_short_stretch_dropped(self):
        s = fps.Session("1", "mako", now=0)
        self.play(s, 0, 600, 40)
        self.play(s, 600, 650, 80)
        for t in range(30, 600, 30):
            s.note_fg("", 30, at=t)
        s.note_fg("MAKO 2x", 30, at=630)
        self.assertEqual([o["fg"] for o in s.summaries()], [""])

    def test_no_switch_is_one_result(self):
        s = fps.Session("1", "mako", now=0)
        self.play(s, 0, 300, 60)
        for t in range(30, 300, 30):
            s.note_fg("MAKO 2x", 30, at=t)
        out = s.summaries()
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["counted_s"], 270.0)


class DeviceTests(unittest.TestCase):
    def dmi(self, **fields):
        d = Path(tempfile.mkdtemp())
        for k, v in fields.items():
            (d / k).write_text(v + "\n")
        return fps.device_name(d)

    def test_names(self):
        self.assertEqual(self.dmi(sys_vendor="Valve", product_name="Jupiter"), "Steam Deck LCD")
        self.assertEqual(self.dmi(sys_vendor="Valve", product_name="Galileo"), "Steam Deck OLED")
        self.assertEqual(self.dmi(sys_vendor="ASUSTeK COMPUTER INC.", product_name="ROG Ally RC71L_RC71L"),
                         "ROG Ally RC71L_RC71L")
        self.assertEqual(self.dmi(sys_vendor="LENOVO", product_name="83E1", product_version="Legion Go 8APU1"),
                         "Legion Go 8APU1")
        self.assertEqual(self.dmi(sys_vendor="Micro-Star International Co., Ltd.", product_name="Claw A1M"),
                         "Micro-Star Claw A1M")
        self.assertEqual(self.dmi(), "")


class StoreTests(unittest.TestCase):
    def test_kept_per_game_and_choice(self):
        store = fps.Store(Path(tempfile.mkdtemp()) / "fps.json")
        store.save_session({"appid": "10", "choice": "mako", "avg_fps": 40.0}, "Steam Deck OLED")
        store.save_session({"appid": "10", "choice": "optiscaler", "avg_fps": 50.0}, "Steam Deck OLED")
        store.save_session({"appid": "10", "choice": "mako", "avg_fps": None}, "Steam Deck OLED")  # kept
        store.save_session({"appid": "10", "choice": "mako", "fg": "MAKO 2x", "avg_fps": 60.0}, "Steam Deck OLED")
        game = store.game("10")
        self.assertEqual(game["mako"]["last"]["avg_fps"], 40.0)
        self.assertEqual(game["mako|MAKO 2x"]["last"]["avg_fps"], 60.0)
        self.assertEqual(game["optiscaler"]["device"], "Steam Deck OLED")


def _msg(obj, opcode, payload=b""):
    return struct.pack("<II", obj, ((8 + len(payload)) << 16) | opcode) + payload


class FakeGamescope:
    """Just enough of gamescope's Wayland server: one global, and frame times for app 1234."""

    def __init__(self, path, frametimes_ns, version=7):
        self.path = path
        self.frametimes = list(frametimes_ns)
        self.version = version
        self.requests = []

    async def handle(self, reader, writer):
        while True:
            try:
                head = await reader.readexactly(8)
            except asyncio.IncompleteReadError:
                return
            obj, word = struct.unpack("<II", head)
            size, op = word >> 16, word & 0xFFFF
            payload = await reader.readexactly(size - 8)
            if obj == 1 and op == 1:   # get_registry
                for name, iface in ((1, "wl_compositor"), (7, "gamescope_control")):
                    raw = iface.encode() + b"\0"
                    s = struct.pack("<I", name) + struct.pack("<I", len(raw)) + raw + b"\0" * (-len(raw) % 4)
                    writer.write(_msg(2, 0, s + struct.pack("<I", self.version if name == 7 else 4)))
            elif obj == 1 and op == 0:   # sync
                (cb,) = struct.unpack("<I", payload)
                writer.write(_msg(cb, 0, struct.pack("<I", 0)))
            elif obj == 2 and op == 0:   # bind: send feature_support like gamescope does
                writer.write(_msg(4, 0, struct.pack("<III", 1, 1, 0)))
            elif obj == 4 and op == 6:   # request_app_performance_stats
                (app,) = struct.unpack("<I", payload)
                self.requests.append(app)
                if self.frametimes:
                    ft = self.frametimes.pop(0)
                    writer.write(_msg(4, 3, struct.pack("<III", app, ft & 0xFFFFFFFF, ft >> 32)))
            await writer.drain()


class GamescopeControlTests(unittest.TestCase):
    def run_with(self, server_version, frametimes, work):
        async def main():
            d = tempfile.mkdtemp()
            sock = os.path.join(d, "gamescope-0")
            fake = FakeGamescope(sock, frametimes, server_version)
            server = await asyncio.start_unix_server(fake.handle, path=sock)
            old = os.environ.get("XDG_RUNTIME_DIR")
            os.environ["XDG_RUNTIME_DIR"] = d
            try:
                return await work(fake)
            finally:
                if old is None:
                    os.environ.pop("XDG_RUNTIME_DIR")
                else:
                    os.environ["XDG_RUNTIME_DIR"] = old
                server.close()
        return asyncio.run(main())

    def test_reads_frame_times(self):
        async def work(fake):
            gc = await fps.GamescopeControl.connect()
            out = [await gc.frametime(1234, 1.0) for _ in range(3)]
            gc.close()
            return out
        self.assertEqual(self.run_with(7, [25_000_000, 11_111_111, 33_333_333], work), [0.025, 0.011111111, 0.033333333])

    def test_unanswered_request_not_sent_twice(self):
        async def work(fake):
            gc = await fps.GamescopeControl.connect()
            first = await gc.frametime(1234, 0.1)
            second = await gc.frametime(1234, 0.1)
            gc.close()
            return first, second, fake.requests
        self.assertEqual(self.run_with(7, [], work), (None, None, [1234]))

    def test_old_gamescope_unavailable(self):
        async def work(fake):
            with self.assertRaises(fps.GamescopeUnavailable):
                await fps.GamescopeControl.connect()
        self.run_with(5, [], work)


if __name__ == "__main__":
    unittest.main()
