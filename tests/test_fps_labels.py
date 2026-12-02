"""Frame generation labels saved with the FPS results (main._mako_fg_label, main._fg_label)."""
import asyncio
import unittest
from unittest import mock

import support  # noqa: F401  (sets up the throwaway home before main is imported)

import main


def ctx(**applied):
    return {"applied": {"frame_generation_enabled": True, **applied}, "frame_generation_active": True}


class MakoLabelTests(unittest.TestCase):
    def label(self, contexts, belongs=True):
        service = mock.Mock()
        service.get_status.return_value = {"contexts": contexts}
        service._belongs_to_app.return_value = belongs
        with mock.patch.object(main.MAKO, "runtime_state_service", service):
            return main._mako_fg_label("10")

    def test_fixed_multiplier(self):
        self.assertEqual(self.label([ctx(multiplier=2, adaptive=False)]), "MAKO 2x")

    def test_adaptive(self):
        self.assertEqual(self.label([ctx(adaptive=True, adaptive_max_multiplier=4, target_fps=90)]),
                         "MAKO adaptive up to 4x, 90 FPS target")

    def test_off_and_other_games(self):
        # paused (the menu is open) still counts as set; switched off in MAKO's settings is off
        self.assertEqual(self.label([{**ctx(multiplier=2), "frame_generation_active": False}]), "MAKO 2x")
        self.assertEqual(self.label([ctx(multiplier=2, frame_generation_enabled=False)]), "MAKO FG off")
        self.assertEqual(self.label([ctx(multiplier=2)], belongs=False), "")


class FgLabelTests(unittest.TestCase):
    def test_in_game_setting_added(self):
        main.SETTINGS.set_game_value("20", "ingame_fg", "XeSS FG 2x")
        try:
            self.assertEqual(asyncio.run(main._fg_label("20", "none")), "in game: XeSS FG 2x")
            main._PLUGIN_FG.pop("20", None)
            with mock.patch.object(main, "_mako_fg_label", return_value="MAKO 3x"):
                self.assertEqual(asyncio.run(main._fg_label("20", "optiscaler+mako")),
                                 "MAKO 3x + in game: XeSS FG 2x")
        finally:
            main.SETTINGS.clear_game_value("20", "ingame_fg")
            main._PLUGIN_FG.pop("20", None)
        self.assertEqual(asyncio.run(main._fg_label("20", "none")), "")

    def test_anr_fg_runs_as_the_games_dlss_fg(self):
        main.SETTINGS.set_game_value("21", "ingame_fg", "DLSS FG 2x")
        try:
            with mock.patch.object(main.ANR, "installed_in", return_value=True):
                main._PLUGIN_FG.pop("21", None)
                self.assertEqual(asyncio.run(main._fg_label("21", "anrfg")), "ANR FG 2x")
                main.SETTINGS.set_game_value("21", "ingame_fg", "Off")
                self.assertEqual(asyncio.run(main._fg_label("21", "anrfg")),
                                 "ANR FG not running (DLSS FG not on in the game)")
        finally:
            main.SETTINGS.clear_game_value("21", "ingame_fg")
            main._PLUGIN_FG.pop("21", None)



class CaptureSwitchTests(unittest.TestCase):
    def test_off_stops_watching(self):
        plugin = main.Plugin()
        calls = []
        with mock.patch.object(main.FPS, "watch", lambda appid, choice: calls.append(appid)):
            try:
                self.assertFalse(asyncio.run(plugin.set_fps_capture(False, "30")))
                asyncio.run(plugin.fps_watch("30"))
                self.assertTrue(asyncio.run(plugin.set_fps_capture(True, "30")))
            finally:
                data = main.SETTINGS.load()
                data.pop("fps_capture", None)
                main.SETTINGS.save(data)
        self.assertEqual(calls, ["", "", "30"])


if __name__ == "__main__":
    unittest.main()
