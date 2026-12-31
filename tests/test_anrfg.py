import asyncio
import json
import unittest
from pathlib import Path

import support  # noqa: F401  (sets up paths and the fake home before main is imported)

import main
from multifg.anrfg import ANRFG

# Stand-ins for the release's install.sh / uninstall.sh: what they leave in a game folder (Apex's OptiScaler as
# dxgi.dll, its record and ANR FG's nr_fg.ini under OptiScaler/), and how they take it out again
# Stand-ins for the release's install.sh / uninstall.sh (ANR 0.2's names): what they leave in a game folder (Apex's
# OptiScaler as dxgi.dll, its record and nr_fg.ini under OptiScaler/), and how they take it out again
INSTALL = r'''#!/bin/sh
set -eu
here=$(cd "$(dirname "$0")" && pwd); game=$1; proxy=${2:-dxgi.dll}
opti="$game/OptiScaler"; record="$opti/anr_optiscaler_install.json"
if [ -e "$opti" ] && [ ! -e "$record" ] && [ ! -e "$opti/nr_fg_install.json" ]; then echo "not ours"; exit 1; fi
mkdir -p "$opti/anr_optiscaler_backup"
if [ ! -e "$record" ]; then
    [ -e "$game/$proxy" ] && cp "$game/$proxy" "$opti/anr_optiscaler_backup/$proxy"
    printf '{"originals": {}, "proxy": "%s"}\n' "$proxy" > "$record"
fi
proxy=$(sed -n 's/.*"proxy": "\([^"]*\)".*/\1/p' "$record")
cfg="$opti/custom/Apex Neural Rendering/dlssg/nr_fg.ini"; mkdir -p "$(dirname "$cfg")"
[ -e "$cfg" ] || cp "$here/game/OptiScaler/custom/Apex Neural Rendering/dlssg/nr_fg.ini" "$cfg"
cp "$here/game/dxgi.dll" "$game/$proxy"; cp "$here/game/OptiScaler.ini" "$game/OptiScaler.ini"
echo "ANR installed in $game"
'''
UNINSTALL = r'''#!/bin/sh
set -eu
game=$1
[ -e "$game/OptiScaler/anr_optiscaler_install.json" ] || { echo "no install of ours in $game"; exit 1; }
proxy=$(sed -n 's/.*"proxy": "\([^"]*\)".*/\1/p' "$game/OptiScaler/anr_optiscaler_install.json")
rm -f "$game/$proxy" "$game/OptiScaler.ini"
[ -e "$game/OptiScaler/anr_optiscaler_backup/$proxy" ] && cp "$game/OptiScaler/anr_optiscaler_backup/$proxy" "$game/$proxy"
rm -rf "$game/OptiScaler"
echo "ANR uninstalled from $game"
'''


def run(coro):
    return asyncio.run(coro)


def unpack_release(anr: ANRFG, version: str = "0.2.1") -> None:
    pkg = anr.package
    cfg = pkg / "game" / "OptiScaler" / "custom" / "Apex Neural Rendering" / "dlssg"
    cfg.mkdir(parents=True)
    (cfg / "nr_fg.ini").write_text("; ANR FG\nbuild = user\npath = auto\nmodel_size = large\nmax_generated = 5\n")
    (pkg / "game" / "dxgi.dll").write_bytes(b"MZ OptiScaler (Apex)")
    (pkg / "game" / "OptiScaler.ini").write_text("[FrameGen]\nFGInput=nvngxfg\n")
    (pkg / "install.sh").write_text(INSTALL)
    (pkg / "uninstall.sh").write_text(UNINSTALL)
    (pkg / "anr_package.json").write_text(json.dumps({"product": "ANR", "version": version,
                                                       "kind": "optiscaler-full"}))


class ANRFGTests(unittest.TestCase):
    def setUp(self):
        self.home = support.reset_home()
        steam = self.home / ".local" / "share" / "Steam"
        support.add_game(steam, "3000", "Some DLSS FG Game", "FG Game")
        self.exe_dir = steam / "steamapps" / "common" / "FG Game" / "Bin"
        self.exe_dir.mkdir(parents=True)
        (self.exe_dir / "Game.exe").write_bytes(b"MZ d3d12.dll")
        (self.exe_dir / "sl.dlss_g.dll").write_bytes(b"MZ streamline")
        main.ANR = ANRFG(Path(main.decky.DECKY_PLUGIN_RUNTIME_DIR))
        self.anr = main.ANR
        self.plugin = main.Plugin()

    def backend(self):
        return next(b for b in run(self.plugin.get_backends()) if b["id"] == "anrfg")

    def test_not_installed(self):
        self.assertFalse(self.backend()["installed"])
        r = run(self.plugin.set_game_backend("3000", "anrfg", "-dx12"))
        self.assertTrue(r["ok"])
        self.assertIsNone(r["anr"])
        self.assertFalse(run(self.plugin.anr_game_on("3000", ""))["ok"])

    def test_choice_puts_it_in_and_switching_away_takes_it_out(self):
        unpack_release(self.anr)
        b = self.backend()
        self.assertTrue(b["installed"])
        self.assertEqual(b["version"], "0.2.1")
        r = run(self.plugin.set_game_backend("3000", "anrfg", "-dx12"))
        self.assertTrue(r["anr"]["ok"], r)
        self.assertEqual(r["launch_options"], 'WINEDLLOVERRIDES="dxgi=n,b" %command% -dx12')
        self.assertTrue((self.exe_dir / "dxgi.dll").is_file())
        self.assertEqual(run(self.plugin.anr_games()), ["3000"])
        g = run(self.plugin.anr_game_status("3000"))
        self.assertTrue(g["enabled"])
        self.assertEqual(g["model_size"], "large")
        self.assertEqual(g["launch_option"], 'WINEDLLOVERRIDES="dxgi=n,b" %command%')
        # choosing it again leaves it in: the leftover sweep must not take Apex's OptiScaler out
        run(self.plugin.set_game_backend("3000", "anrfg", r["launch_options"]))
        self.assertTrue((self.exe_dir / "dxgi.dll").is_file())
        # removing the backend is refused while a game has it
        self.assertFalse(run(self.plugin.anr_remove())["ok"])

        r = run(self.plugin.set_game_backend("3000", "none", r["launch_options"]))
        self.assertTrue(r["ok"])
        self.assertIn("ANR FG", r["removed"])
        self.assertEqual(r["launch_options"], "-dx12")
        self.assertFalse((self.exe_dir / "dxgi.dll").exists())
        self.assertFalse((self.exe_dir / "OptiScaler").exists())
        self.assertEqual(run(self.plugin.anr_games()), [])
        self.assertTrue(run(self.plugin.anr_remove())["ok"])
        self.assertFalse(self.backend()["installed"])

    def test_silver_palace_gets_it_as_winmm(self):
        """Silver Palace's anti-cheat refuses dxgi.dll (user report 2026-12-17/30): ANR FG goes in as winmm.dll"""
        unpack_release(self.anr)
        steam = self.home / ".local" / "share" / "Steam"
        game = self.home / "Games" / "SilverPalace"
        win64 = game / "SilverPalace" / "Binaries" / "Win64"
        (win64 / "AntiCheatExpert").mkdir(parents=True)
        (game / "SilverPalaceClient.exe").write_bytes(b"MZ")
        (win64 / "SilverPalaceClient-Win64-Shipping.exe").write_bytes(b"MZ d3d12.dll")
        (win64 / "sl.dlss_g.dll").write_bytes(b"MZ streamline")
        from test_shortcuts import signed, write_shortcuts
        write_shortcuts(steam, [{"appid": signed(3000000030), "AppName": "Silver Palace",
                                 "Exe": f'"{game / "SilverPalaceClient.exe"}"', "StartDir": f'"{game}"'}])
        r = run(self.plugin.set_game_backend("3000000030", "anrfg", ""))
        self.assertTrue(r["anr"]["ok"], r)
        self.assertTrue((win64 / "winmm.dll").is_file(), list(game.rglob("*.dll")))
        self.assertFalse((win64 / "dxgi.dll").exists())
        self.assertIn('WINEDLLOVERRIDES="winmm=n,b"', r["launch_options"])
        r = run(self.plugin.set_game_backend("3000000030", "none", r["launch_options"]))
        self.assertFalse((win64 / "winmm.dll").exists())

    def test_fakenvapi_goes_in_with_it_and_out_again(self):
        """ANR's package has no fakenvapi; without it Silver Palace hides DLSS frame generation (2026-12-30)"""
        unpack_release(self.anr)
        fgmod = self.home / "fgmod"
        fgmod.mkdir()
        (fgmod / "fakenvapi.dll").write_bytes(b"MZ fakenvapi")
        (fgmod / "fakenvapi.ini").write_text("[fakenvapi]\n")
        r = run(self.plugin.set_game_backend("3000", "anrfg", ""))
        self.assertTrue(r["anr"]["ok"], r)
        self.assertTrue((self.exe_dir / "fakenvapi.dll").is_file())
        options = r["launch_options"]
        run(self.plugin.set_game_backend("3000", "anrfg", options))
        self.assertTrue((self.exe_dir / "fakenvapi.dll").is_file())
        run(self.plugin.set_game_backend("3000", "none", options))
        self.assertFalse((self.exe_dir / "fakenvapi.dll").exists())
        self.assertFalse((self.exe_dir / "fakenvapi.ini").exists())

    def test_a_games_own_fakenvapi_is_left_alone(self):
        unpack_release(self.anr)
        fgmod = self.home / "fgmod"
        fgmod.mkdir()
        (fgmod / "fakenvapi.dll").write_bytes(b"MZ fakenvapi")
        (fgmod / "fakenvapi.ini").write_text("[fakenvapi]\n")
        (self.exe_dir / "fakenvapi.dll").write_bytes(b"MZ the game's own")
        r = run(self.plugin.set_game_backend("3000", "anrfg", ""))
        self.assertEqual((self.exe_dir / "fakenvapi.dll").read_bytes(), b"MZ the game's own")
        run(self.plugin.set_game_backend("3000", "none", r["launch_options"]))
        self.assertEqual((self.exe_dir / "fakenvapi.dll").read_bytes(), b"MZ the game's own")

    def test_model_size(self):
        unpack_release(self.anr)
        self.assertFalse(run(self.plugin.anr_model_size("3000", "small"))["ok"])   # not in the game yet
        run(self.plugin.set_game_backend("3000", "anrfg", ""))
        self.assertEqual(run(self.plugin.anr_model_size("3000", "small"))["model_size"], "small")
        self.assertFalse(run(self.plugin.anr_model_size("3000", "huge"))["ok"])
        self.assertEqual(run(self.plugin.anr_game_status("3000"))["model_size"], "small")

    def test_update_refreshes_games_and_keeps_their_settings(self):
        unpack_release(self.anr)
        run(self.plugin.set_game_backend("3000", "anrfg", ""))
        run(self.plugin.anr_model_size("3000", "small"))
        self.assertEqual(main._anr_refresh_games(), 1)
        self.assertEqual(run(self.plugin.anr_game_status("3000"))["model_size"], "small")

    def test_with_helixsr_puts_hlx_fsr4_into_anrs_optiscaler(self):
        from multifg import helix_opti
        unpack_release(self.anr)
        rel = self.home / "HelixSR" / "v3.4.1"
        (rel / "HLX-FSR4").mkdir(parents=True)
        (rel / "helixsr-setup.sh").write_text("#!/bin/sh\n")
        hlx = b"MZ HLX FSR 4" + b"HLXFSR4D" + b"\0" * 16   # built: its shaders appended
        (rel / "HLX-FSR4" / "amd_fidelityfx_upscaler_dx12.dll").write_bytes(hlx)
        r = run(self.plugin.set_game_backend("3000", "anrfg+helixsr", "-dx12"))
        self.assertTrue(r["anr"]["ok"], r)
        self.assertTrue(r["helix_in_opti"]["ok"], r)
        mod = self.exe_dir / helix_opti.MOD_DIR
        self.assertEqual((mod / helix_opti.OWN_SR).read_bytes(), hlx)
        self.assertFalse((mod / "helixsr_weights.bin").exists())
        st = helix_opti.status(self.exe_dir)
        self.assertEqual((st["installed"], st["ini_ok"], st["helixsr"]), (True, True, "v3.4.1"))
        ini = (self.exe_dir / "OptiScaler.ini").read_text()
        self.assertIn("Dx12Upscaler=fsr31", ini)
        self.assertIn("FGInput=nvngxfg", ini)   # ANR FG's frame generation stays
        # an ANR FG update writes its own OptiScaler.ini again: HLX FSR 4 goes back into it
        self.assertEqual(main._anr_refresh_games(), 1)
        self.assertTrue(helix_opti.status(self.exe_dir)["ini_ok"])
        # back to ANR FG alone: HLX FSR 4 comes out, ANR FG stays
        r = run(self.plugin.set_game_backend("3000", "anrfg", r["launch_options"]))
        self.assertIn("HelixSR (in ANR FG)", r["removed"])
        self.assertFalse(mod.exists())
        self.assertTrue((self.exe_dir / "dxgi.dll").is_file())
        self.assertNotIn("fsr31", (self.exe_dir / "OptiScaler.ini").read_text())
        # and to nothing: both out
        run(self.plugin.set_game_backend("3000", "anrfg+helixsr", r["launch_options"] or ""))
        self.assertTrue(mod.exists())
        r = run(self.plugin.set_game_backend("3000", "none", 'WINEDLLOVERRIDES="dxgi=n,b" %command%'))
        self.assertEqual(r["removed"][:2], ["HelixSR (in ANR FG)", "ANR FG"])
        self.assertFalse((self.exe_dir / "OptiScaler").exists())
        self.assertFalse(mod.exists())

    def test_optiscaler_start_up_message_hidden_by_default(self):
        unpack_release(self.anr)
        ini = self.exe_dir / "OptiScaler.ini"
        run(self.plugin.set_game_backend("3000", "anrfg", ""))
        self.assertTrue(run(self.plugin.get_hide_opti_splash()))
        self.assertIn("[Menu]\nDisableSplash=true", ini.read_text())
        r = run(self.plugin.set_hide_opti_splash(False))   # shown again: back to OptiScaler's default
        self.assertEqual((r["on"], r["games"]), (False, 1))
        self.assertIn("DisableSplash=auto", ini.read_text())
        self.assertFalse(run(self.plugin.get_hide_opti_splash()))
        run(self.plugin.set_hide_opti_splash(True))
        main._anr_refresh_games()   # an update writes ANR's own OptiScaler.ini again
        self.assertIn("DisableSplash=true", ini.read_text())

    def test_with_helixsr_needs_hlx_fsr4(self):
        unpack_release(self.anr)
        rel = self.home / "HelixSR" / "v1.9.3"
        rel.mkdir(parents=True)
        (rel / "helixsr-setup.sh").write_text("#!/bin/sh\n")
        r = run(self.plugin.set_game_backend("3000", "anrfg+helixsr", ""))
        self.assertTrue(r["anr"]["ok"], r)
        self.assertFalse(r["helix_in_opti"]["ok"])
        self.assertIn("3.3", r["helix_in_opti"]["error"])
        g = run(self.plugin.get_game("3000"))
        self.assertIn("anrfg+helixsr", g["choices"])   # what it's set to stays offered
        run(self.plugin.set_game_backend("3000", "none", ""))
        hidden = {h["choice"]: h["reason"] for h in run(self.plugin.get_game("3000"))["hidden"]}
        self.assertEqual(hidden.get("anrfg+helixsr"), "needs HelixSR 3.3 or newer")

    def test_install_from_before_0_2_moves_to_0_2s_names(self):
        # a game ANR FG V.B20 went into: its record, the game's own dxgi.dll backed up, its nr_fg.ini
        opti = self.exe_dir / "OptiScaler"
        (opti / "nr_fg_backup").mkdir(parents=True)
        (opti / "nr_fg_backup" / "dxgi.dll").write_bytes(b"MZ the game's own")
        (opti / "nr_fg_install.json").write_text('{"originals": {"dxgi.dll": "x"}, "proxy": "dxgi.dll"}\n')
        old = opti / "custom" / "Apex Neural Rendering FG" / "dlssg"
        old.mkdir(parents=True)
        (old / "nr_fg.ini").write_text("model_size = small\n")
        (self.exe_dir / "dxgi.dll").write_bytes(b"MZ OptiScaler (Apex, old)")
        self.assertTrue(self.anr.installed_in(str(self.exe_dir)))
        unpack_release(self.anr)
        self.assertTrue(self.anr.install(str(self.exe_dir))["ok"])
        self.assertEqual(self.anr.model_size(str(self.exe_dir)), "small")
        self.assertFalse((opti / "nr_fg_install.json").exists())
        self.assertFalse((opti / "custom" / "Apex Neural Rendering FG").exists())
        self.assertEqual((opti / "anr_optiscaler_backup" / "dxgi.dll").read_bytes(), b"MZ the game's own")
        self.assertTrue(self.anr.uninstall(str(self.exe_dir))["ok"])
        self.assertEqual((self.exe_dir / "dxgi.dll").read_bytes(), b"MZ the game's own")

    def test_latest_0_2_release(self):
        rel = {"tag_name": "v0.2.1", "assets": [
            {"name": "anr-0.2.1-standalone.zip", "browser_download_url": "https://example/standalone.zip"},
            {"name": "anr-0.2.1-optiscaler-full.zip", "browser_download_url": "https://example/full.zip",
             "size": 10, "digest": "sha256:" + "b" * 64}]}
        from unittest import mock
        with mock.patch.object(main.updates, "latest_release", return_value=rel):
            r = self.anr.latest(refresh=True)
        self.assertEqual((r["version"], r["url"], r["sha256"]), ("0.2.1", "https://example/full.zip", "b" * 64))
        with mock.patch.object(main.updates, "latest_release", return_value={"tag_name": "v0.2.2", "assets": []}):
            r = self.anr.latest(refresh=True)
        self.assertEqual(r["url"], "https://github.com/apex-compute/ANR/releases/download/v0.2.2/"
                                   "anr-0.2.2-optiscaler-full.zip")

    def test_latest_from_release_pages(self):
        rel = {"tag_name": "FG-V.B15", "assets": [
            {"name": "anr-fg-V.B15-addon.zip", "browser_download_url": "https://example/addon.zip"},
            {"name": "anr-fg-V.B15-full.zip", "browser_download_url": "https://example/full.zip", "size": 10,
             "digest": "sha256:" + "a" * 64}]}
        from unittest import mock
        with mock.patch.object(main.updates, "latest_release", return_value=rel):
            r = self.anr.latest(refresh=True)
        self.assertEqual((r["version"], r["url"], r["sha256"]), ("V.B15", "https://example/full.zip", "a" * 64))


if __name__ == "__main__":
    unittest.main()
