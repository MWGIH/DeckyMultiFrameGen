"""Finding the game's own frame generation in its settings files (multifg.ingame_fg)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py_modules"))

from multifg import ingame_fg  # noqa: E402


def prefix(appid="100"):
    steamapps = Path(tempfile.mkdtemp()) / "steamapps"
    user = steamapps / "compatdata" / appid / "pfx" / "drive_c" / "users" / "steamuser"
    for d in ("AppData/Local", "AppData/Roaming", "Documents/My Games"):
        (user / d).mkdir(parents=True)
    return steamapps, user


class ScanTests(unittest.TestCase):
    def test_cyberpunk_style_json(self):
        steamapps, user = prefix()
        f = user / "AppData/Local/CD Projekt Red/Cyberpunk 2077/UserSettings.json"
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"data": [{"group_name": "/graphics/presets", "options": [
            {"name": "DLSS_FrameGen", "type": "Bool", "value": True},
            {"name": "Resolution", "value": "1280x800"}]}]}))
        r = ingame_fg.scan([steamapps], "100", None)
        self.assertEqual(r["guess"], "DLSS FG 2x")
        self.assertEqual(r["files"], [str(f)])

    def test_unreal_ini_with_multiplier(self):
        steamapps, user = prefix()
        f = user / "AppData/Local/Game/Saved/Config/Windows/GameUserSettings.ini"
        f.parent.mkdir(parents=True)
        f.write_text("[ScalabilityGroups]\nsg.ShadowQuality=2\n[/Script/Game.Settings]\n"
                     "bXeSSFrameGeneration=True\nFrameGenMultiplier=3\n")
        self.assertEqual(ingame_fg.scan([steamapps], "100", None)["guess"], "XeSS FG 3x")

    def test_off(self):
        steamapps, user = prefix()
        f = user / "Documents/My Games/Game/settings.cfg"
        f.parent.mkdir(parents=True)
        f.write_text("FrameGeneration = 0\nVSync = 1\n")
        self.assertEqual(ingame_fg.scan([steamapps], "100", None)["guess"], "Off")

    def test_unity_registry(self):
        steamapps, user = prefix()
        reg = steamapps / "compatdata/100/pfx/user.reg"
        reg.write_text('[Software\\\\Wine\\\\Fonts] 1\n"FrameGeneration"=dword:00000001\n\n'
                       '[Software\\\\Studio\\\\Game] 1700000000\n"FSR3FrameGen_h1234"=dword:00000001\n')
        r = ingame_fg.scan([steamapps], "100", None)
        self.assertEqual(r["guess"], "FSR FG 2x")
        self.assertEqual(len(r["hits"]), 1)

    def test_game_folder_and_xml(self):
        steamapps, _ = prefix()
        game = Path(tempfile.mkdtemp())
        (game / "config.xml").write_text('<settings><option name="FrameGenerationMode" value="XeSS"/></settings>')
        self.assertEqual(ingame_fg.scan([steamapps], "100", str(game))["guess"], "XeSS FG 2x")

    def test_nothing_and_unrelated(self):
        steamapps, user = prefix()
        (user / "AppData/Local/x.ini").write_text("AnimationInterpolation=1\nFrameRateLimit=60\n")
        r = ingame_fg.scan([steamapps], "100", None)
        self.assertEqual((r["guess"], r["hits"]), ("", []))

    def test_supported_keys_not_used(self):
        steamapps, user = prefix()
        f = user / "AppData/Local/Hogwarts Legacy/Saved/Config/WindowsNoEditor/GameUserSettings.ini"
        f.parent.mkdir(parents=True)
        f.write_text("bIsDLSSFrameGenSupported=True\nFSRFrameGenAvailable=True\n")
        r = ingame_fg.scan([steamapps], "100", None)
        self.assertEqual(r["guess"], "")
        self.assertTrue(all(h["info"] for h in r["hits"]))
        f.write_text("bIsDLSSFrameGenSupported=True\nFrameGenerationMode=0\n")
        r = ingame_fg.scan([steamapps], "100", None)
        self.assertEqual(r["guess"], "Off")
        self.assertEqual(r["hits"][0]["key"], "FrameGenerationMode")

    def test_unreal_struct_hogwarts_legacy(self):
        steamapps, user = prefix()
        f = user / "AppData/Local/Hogwarts Legacy/Saved/Config/WindowsNoEditor/GameUserSettings.ini"
        f.parent.mkdir(parents=True)
        f.write_text('[/Script/Phoenix.PhoenixGameUserSettings]\n'
                     'FrameGeneration=(Mode=Off,NumFramesInterpolated=0,LocStr="Off")\n'
                     '[ConsoleVariables]\nr.ChosenFrameGenProvider=None\n')
        self.assertEqual(ingame_fg.scan([steamapps], "100", None)["guess"], "Off")
        f.write_text('FrameGeneration=(Mode=On,NumFramesInterpolated=1,LocStr="Intel XeSS Frame Generation")\n'
                     'r.ChosenFrameGenProvider=XeFG\n')
        self.assertEqual(ingame_fg.scan([steamapps], "100", None)["guess"], "XeSS FG 2x")
        f.write_text('FrameGeneration=(Mode=DLSSG,NumFramesInterpolated=3)\n')
        self.assertEqual(ingame_fg.scan([steamapps], "100", None)["guess"], "DLSS FG 4x")

    def test_while_running_only_known_files(self):
        steamapps, user = prefix()
        a = user / "AppData/Local/a.ini"
        a.write_text("FrameGeneration=1\n")
        self.assertEqual(ingame_fg.scan([steamapps], "100", None, full=False)["hits"], [])
        reg = steamapps / "compatdata/100/pfx/user.reg"
        reg.write_text('[Software\\\\Studio\\\\Game] 1\n"FrameGen_h1"=dword:00000000\n')
        r = ingame_fg.scan([steamapps], "100", None)
        self.assertIn(str(reg), r["files"])
        r = ingame_fg.scan([steamapps], "100", None, known=[str(reg)], full=False)
        self.assertEqual(r["guess"], "Off")

    def test_known_files_read_first(self):
        steamapps, user = prefix()
        a = user / "AppData/Local/a.ini"
        a.write_text("FrameGeneration=1\n")
        b = user / "AppData/Roaming/b.ini"
        b.write_text("FrameGeneration=0\n")
        r = ingame_fg.scan([steamapps], "100", None, known=[str(b)])
        self.assertEqual((r["guess"], r["files"]), ("Off", [str(b)]))


if __name__ == "__main__":
    unittest.main()
