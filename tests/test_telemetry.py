import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  (puts py_modules on the path)

from multifg import telemetry
from multifg.settings import Settings


class Recorder:
    def __init__(self, ok=True):
        self.calls = []
        self.ok = ok

    def __call__(self, path, body, timeout=None):
        self.calls.append((path, body))
        if self.ok is None:
            raise OSError("offline")
        return self.ok


class TelemetryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name) / "settings.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_pings_once_per_version(self):
        post = Recorder()
        self.assertTrue(telemetry.ping_if_needed(self.settings, "1.14.0", post))
        self.assertFalse(telemetry.ping_if_needed(self.settings, "1.14.0", post))
        self.assertTrue(telemetry.ping_if_needed(self.settings, "1.15.0", post))
        self.assertEqual([c[0] for c in post.calls], ["ping", "ping"])
        first, second = post.calls[0][1], post.calls[1][1]
        self.assertEqual(first["install_id"], second["install_id"])
        self.assertEqual(set(first), {"install_id", "version", "channel", "device", "os"})
        self.assertEqual(self.settings.load()["last_ping"], second)

    def test_failed_ping_retries_next_time(self):
        with self.assertRaises(OSError):
            telemetry.ping_if_needed(self.settings, "1.14.0", Recorder(ok=None))
        install_id = self.settings.load()["install_id"]
        post = Recorder()
        self.assertTrue(telemetry.ping_if_needed(self.settings, "1.14.0", post))
        self.assertEqual(post.calls[0][1]["install_id"], install_id)

    def test_test_channel(self):
        post = Recorder()
        telemetry.ping_if_needed(self.settings, "1.14.16-test.320", post)
        self.assertEqual(post.calls[0][1]["channel"], "test")

    def test_off_sends_nothing(self):
        data = self.settings.load()
        data["install_count"] = False
        self.settings.save(data)
        post = Recorder()
        self.assertFalse(telemetry.ping_if_needed(self.settings, "1.14.0", post))
        self.assertEqual(post.calls, [])

    def test_remove_forgets_id_even_offline(self):
        telemetry.ping_if_needed(self.settings, "1.14.0", Recorder())
        install_id = self.settings.load()["install_id"]
        post = Recorder(ok=None)
        self.assertFalse(telemetry.remove(self.settings, "disabled", post))
        self.assertEqual(post.calls, [("forget", {"install_id": install_id, "reason": "disabled"})])
        self.assertNotIn("install_id", self.settings.load())
        self.assertNotIn("last_ping_version", self.settings.load())

    def test_turning_back_on_makes_new_id(self):
        telemetry.ping_if_needed(self.settings, "1.14.0", Recorder())
        old = self.settings.load()["install_id"]
        telemetry.remove(self.settings, "disabled", Recorder())
        post = Recorder()
        self.assertTrue(telemetry.ping_if_needed(self.settings, "1.14.0", post))
        self.assertNotEqual(post.calls[0][1]["install_id"], old)

    def test_uninstall_keeps_id_for_the_update(self):
        telemetry.ping_if_needed(self.settings, "1.14.0", Recorder())
        install_id = self.settings.load()["install_id"]
        forget = Recorder()
        telemetry.remove(self.settings, "uninstalled", forget)
        self.assertEqual(forget.calls, [("forget", {"install_id": install_id, "reason": "uninstalled"})])
        post = Recorder()
        self.assertTrue(telemetry.ping_if_needed(self.settings, "1.15.0", post))
        self.assertEqual(post.calls[0][1]["install_id"], install_id)

    def test_reinstall_of_same_version_pings_again(self):
        telemetry.ping_if_needed(self.settings, "1.14.0", Recorder())
        telemetry.remove(self.settings, "uninstalled", Recorder())
        post = Recorder()
        self.assertTrue(telemetry.ping_if_needed(self.settings, "1.14.0", post))

    def test_os_name(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write('NAME="SteamOS"\nVERSION_ID=3.7.13\nID=steamos\n')
        try:
            self.assertEqual(telemetry.os_name(Path(f.name)), "SteamOS 3.7.13")
        finally:
            Path(f.name).unlink()
        self.assertEqual(telemetry.os_name(Path("/nonexistent")), "Other")

    def test_clean_strips_odd_characters(self):
        self.assertEqual(telemetry._clean('Deck"; drop'), "Deck drop")
        self.assertEqual(telemetry._clean(""), "Other")
        self.assertEqual(len(telemetry._clean("x" * 100)), 48)


SESSION = {"appid": "1091500", "choice": "optiscaler+mako", "fg": "MAKO 2x", "avg_fps": 72.04, "counted_s": 600.4}


class FpsSharingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(Path(self.tmp.name) / "settings.json")
        telemetry._community_cache.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def test_off_by_default_sends_nothing(self):
        post = Recorder()
        self.assertEqual(telemetry.fps_sharing(self.settings), {"share": False, "community": False})
        self.assertEqual(telemetry.share_fps(self.settings, SESSION, "Steam Deck OLED", "1.16.0", post), 0)
        self.assertEqual(post.calls, [])

    def test_shares_a_finished_session(self):
        telemetry.set_fps_share(self.settings, True)
        post = Recorder()
        self.assertEqual(telemetry.share_fps(self.settings, SESSION, "Steam Deck OLED", "1.16.0", post), 1)
        self.assertEqual(post.calls, [("fps", {"appid": "1091500", "choice": "optiscaler+mako", "fg": "MAKO 2x",
                                               "avg_fps": 72.0, "counted_s": 600, "device": "Steam Deck OLED",
                                               "version": "1.16.0"})])

    def test_shares_one_percent_low(self):
        report = telemetry.fps_report({**SESSION, "low1_fps": 41.04, "low1_ms": 24.4}, "Deck", "1.18.3")
        self.assertEqual(report["low1_fps"], 41.0)
        self.assertNotIn("low1_ms", report)
        self.assertNotIn("low1_fps", telemetry.fps_report({**SESSION, "low1_fps": None}, "Deck", "1.18.3"))

    def test_skips_non_steam_and_short_sessions(self):
        self.assertIsNone(telemetry.fps_report({**SESSION, "appid": "3000000000"}, "Deck", "1.16.0"))
        self.assertIsNone(telemetry.fps_report({**SESSION, "counted_s": 30}, "Deck", "1.16.0"))
        self.assertIsNone(telemetry.fps_report({**SESSION, "avg_fps": None}, "Deck", "1.16.0"))

    def test_offline_results_kept_and_sent_later(self):
        telemetry.set_fps_share(self.settings, True)
        self.assertEqual(telemetry.share_fps(self.settings, SESSION, "Deck", "1.16.0", Recorder(ok=None)), 0)
        self.assertEqual(len(self.settings.load()["fps_outbox"]), 1)
        post = Recorder()
        self.assertEqual(telemetry.share_fps(self.settings, None, "", "1.16.0", post), 1)
        self.assertNotIn("fps_outbox", self.settings.load())

    def test_community_needs_sharing(self):
        self.assertFalse(telemetry.set_fps_community(self.settings, True)["community"])
        telemetry.set_fps_share(self.settings, True)
        self.assertTrue(telemetry.set_fps_community(self.settings, True)["community"])
        self.assertFalse(telemetry.set_fps_share(self.settings, False)["community"])

    def test_community_results_cached(self):
        telemetry.set_fps_share(self.settings, True)
        telemetry.set_fps_community(self.settings, True)
        calls = []

        data = self.settings.load()
        data["fps_share_key"] = "0" * 32
        self.settings.save(data)

        def get(path, key):
            calls.append(path)
            self.assertEqual(key, "0" * 32)
            return {"results": [{"choice": "mako", "fg": "MAKO 2x", "device": "Steam Deck OLED", "count": 4, "avg": 60}]}
        first = telemetry.community(self.settings, "1091500", "Steam Deck OLED", get, now=1000)
        telemetry.community(self.settings, "1091500", "Steam Deck OLED", get, now=2000)
        self.assertEqual(len(calls), 1)
        self.assertIn("device=Steam+Deck+OLED", calls[0])
        self.assertEqual(first["results"][0]["avg"], 60)

    def test_server_key_kept_and_sent_back(self):
        telemetry.set_fps_share(self.settings, True)
        key = "a" * 32

        class Answer(Recorder):
            def __call__(self, path, body, timeout=None):
                super().__call__(path, body, timeout)
                return {"share_key": key}
        post = Answer()
        telemetry.share_fps(self.settings, SESSION, "Deck", "1.16.0", post)
        telemetry.share_fps(self.settings, SESSION, "Deck", "1.16.0", post)
        self.assertNotIn("share_key", post.calls[0][1])
        self.assertEqual(post.calls[1][1]["share_key"], key)
        self.assertEqual(self.settings.load()["fps_share_key"], key)
        telemetry.set_fps_share(self.settings, False)
        self.assertNotIn("fps_share_key", self.settings.load())

    def test_community_waits_for_first_shared_result(self):
        telemetry.set_fps_share(self.settings, True)
        telemetry.set_fps_community(self.settings, True)
        out = telemetry.community(self.settings, "1091500", "Deck", lambda p, k: self.fail("asked"))
        self.assertTrue(out["needs_share"])

    def test_community_off_asks_nothing(self):
        out = telemetry.community(self.settings, "1091500", "Deck", lambda p, k: self.fail("asked"))
        self.assertTrue(out["off"])


if __name__ == "__main__":
    unittest.main()
