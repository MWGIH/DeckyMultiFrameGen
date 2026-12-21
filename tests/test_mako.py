import asyncio
import os
import shutil
import unittest
from pathlib import Path

import support  # noqa: F401

import main

# Downloads the MAKO Renderer (a few MB) from MAKO's GitHub releases: opt-in.
NETWORK = os.environ.get("MULTIFG_NETWORK_TESTS") == "1"


def run(coro):
    return asyncio.run(coro)


class MakoLaunchOptionTests(unittest.TestCase):
    def test_launcher_goes_in_front_of_command_and_comes_out_again(self):
        runner = main._mako_runner()
        self.assertEqual(main._with_mako(""), f"{runner} %command%")
        self.assertEqual(main._with_mako("-dx12"), f"{runner} %command% -dx12")
        self.assertEqual(main._with_mako("PROTON_LOG=1 %command% -dx12"), f"PROTON_LOG=1 {runner} %command% -dx12")
        self.assertEqual(main._with_mako(main._with_mako("-dx12")), f"{runner} %command% -dx12")
        self.assertEqual(main._without_mako("/home/deck/.local/bin/mako-run %command% -dx12"), "-dx12")
        self.assertEqual(main._without_mako("'/home/de ck/.local/bin/mako-run' %command%"), "")

    def test_use_off_takes_mako_out_of_an_uninstalled_games_launch_options(self):
        # Steam keeps launch options through an uninstall: Off chosen meanwhile must still take MAKO's launcher out
        support.reset_home()
        p = main.Plugin()
        main.SETTINGS.set_game_choice("4115450", "mako")
        r = run(p.set_game_backend("4115450", "none", "/home/deck/.local/bin/mako-run %command% -dx12"))
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["removed"], r["launch_options"]), (["MAKO"], "-dx12"))
        self.assertEqual(main.SETTINGS.game_choice("4115450"), "none")
        r = run(p.set_game_backend("4115450", "none", "-dx12"))
        self.assertEqual((r["removed"], r["launch_options"]), ([], None))

    def test_xivlauncher_games_keep_mako_out_of_the_launcher(self):
        support.reset_home()
        runner = main._mako_runner()
        scoped = f"env MAKO_PROFILE=multifg/game-only {runner} %command%"
        # Steam's FINAL FANTASY XIV Online (XLM as its compatibility tool) and its Free Trial
        self.assertEqual(main._with_mako("", "39210"), scoped)
        self.assertEqual(main._with_mako("--debug", "312060"), f"{scoped} --debug")
        self.assertEqual(main._with_mako(main._with_mako("", "39210"), "39210"), scoped)
        self.assertEqual(main._without_mako(scoped), "")
        self.assertEqual(main._without_mako(f"PROTON_LOG=1 {scoped} -x"), "PROTON_LOG=1 %command% -x")
        self.assertTrue(main._MAKO_RUNNER.search(scoped + " "))
        # another tool's launcher in front (seen on a Deck): 1.22.0 put a bare MAKO_PROFILE= after it, which that
        # launcher then ran as its program
        dlo = f"~/.dlo/run MAKO_PROFILE=multifg/game-only {runner} %command%"
        self.assertEqual(main._with_mako(dlo, "312060"), f"~/.dlo/run env MAKO_PROFILE=multifg/game-only {runner} %command%")
        self.assertEqual(main._without_mako(dlo), "~/.dlo/run %command%")
        # any other game: unchanged
        self.assertEqual(main._with_mako("", "1091500"), f"{runner} %command%")
        self.assertEqual(main._with_mako(""), f"{runner} %command%")

    def test_xivlauncher_shortcuts_are_recognised(self):
        from multifg import mako_scope
        flatpak = {"exe": '"/usr/bin/flatpak"', "launch": "run --branch=stable --arch=x86_64 --command=xivlauncher "
                                                            "dev.goats.xivlauncher"}
        self.assertIsNotNone(mako_scope.game_for("3000000000", flatpak))
        self.assertIsNotNone(mako_scope.game_for("3000000001", {"exe": "/home/deck/xlcore/XIVLauncher.Core", "launch": ""}))
        self.assertIsNotNone(mako_scope.game_for("3000000002", {"exe": "/home/deck/.local/bin/xlm", "launch": "launch"}))
        self.assertIsNone(mako_scope.game_for("3000000003", {"exe": "/usr/bin/flatpak",
                                                             "launch": "run com.heroicgameslauncher.hgl"}))
        self.assertIsNone(mako_scope.game_for("1091500"))

    def test_the_games_mako_profile_matches_the_game_not_its_launcher(self):
        from multifg import mako_scope
        support.reset_home()
        svc = main.MAKO.configuration_service
        game = mako_scope.game_for("39210")
        r = mako_scope.ensure_profile(svc, "39210", "FINAL FANTASY XIV Online", game)
        self.assertTrue(r["ok"], r)
        profile = r["profile"]
        data = svc._get_profile_data()
        self.assertEqual(svc._processes_for_config(data["profiles"][profile]), ["ffxiv_dx11.exe"])
        # a capture made while the launcher ran also saved the launcher: it's taken out again
        data["profiles"][profile]["active_in"] = "XIVLauncher.Core, ffxiv_dx11.exe, xlm"
        svc._save_profile_data(data)
        r = mako_scope.ensure_profile(svc, "39210", "FINAL FANTASY XIV Online", game)
        self.assertEqual((r["ok"], r["profile"], r["changed"]), (True, profile, True))
        data = svc._get_profile_data()
        self.assertEqual(svc._processes_for_config(data["profiles"][profile]), ["ffxiv_dx11.exe"])
        r = mako_scope.ensure_profile(svc, "39210", "FINAL FANTASY XIV Online", game)
        self.assertEqual((r["ok"], r["changed"]), (True, False))

    def test_mako_methods_are_exposed_with_a_prefix(self):
        for name in ("mako_install_mako", "mako_check_mako_installed", "mako_get_profiles", "mako_get_launch_option"):
            self.assertTrue(callable(getattr(main.Plugin, name)), name)


@unittest.skipUnless(NETWORK, "set MULTIFG_NETWORK_TESTS=1 to install the MAKO Renderer end to end")
class MakoEndToEnd(unittest.TestCase):
    def test_install_choose_and_switch_away(self):
        home = support.reset_home()
        steam = home / ".local" / "share" / "Steam"
        support.add_game(steam, "1091500", "Cyberpunk 2077", "Cyberpunk 2077")
        p = main.Plugin()
        run(self.flow(p))

    async def flow(self, p):   # one event loop, as in Decky: MAKO keeps a helper process across calls
        r = await p.mako_install_mako()
        self.assertTrue(r.get("success"), r)
        self.assertTrue((await p.mako_check_mako_installed()).get("installed"))
        self.assertTrue(Path(main._mako_runner()).is_file())
        r = await p.set_game_backend("1091500", "mako", "-skipStartScreen")
        self.assertEqual(r["launch_options"], f"{main._mako_runner()} %command% -skipStartScreen")
        r = await p.set_game_backend("1091500", "none", r["launch_options"])
        self.assertEqual((r["removed"], r["launch_options"]), (["MAKO"], "-skipStartScreen"))
        self.assertTrue((await p.mako_uninstall_mako()).get("success"))

    @unittest.skipUnless(shutil.which("7z"), "OptiScaler's install needs 7z")
    def test_optiscaler_and_mako_together(self):
        home = support.reset_home()
        steam = home / ".local" / "share" / "Steam"
        support.add_game(steam, "1091500", "Cyberpunk 2077", "Cyberpunk 2077")
        exe_dir = steam / "steamapps" / "common" / "Cyberpunk 2077" / "bin" / "x64"
        exe_dir.mkdir(parents=True)
        (exe_dir / "Cyberpunk2077.exe").write_bytes(b"MZ" + b"\0" * 2048)
        run(self.together(main.Plugin()))

    async def together(self, p):
        from test_optiscaler import install_and_wait
        self.assertTrue((await p.mako_install_mako()).get("success"))
        self.assertEqual((await install_and_wait(p))["state"], "done")
        runner = main._mako_runner()
        r = await p.set_game_backend("1091500", "optiscaler+mako", "-skipStartScreen")
        self.assertEqual(r["launch_options"], f"{runner} %command% -skipStartScreen")
        r = await p.optiscaler_patch_game("1091500", "dxgi.dll", r["launch_options"])
        self.assertEqual((r["status"], r["removed"]), ("success", []), r)
        self.assertEqual(r["launch_options"], f"WINEDLLOVERRIDES=dxgi=n,b SteamDeck=0 {runner} %command%")
        r2 = await p.optiscaler_unpatch_game("1091500")   # MAKO stays while it's still chosen
        self.assertEqual(r2["launch_options"], f"{runner} %command% -skipStartScreen")
        r = await p.optiscaler_patch_game("1091500", "dxgi.dll", r2["launch_options"])
        r = await p.set_game_backend("1091500", "mako", r["launch_options"])
        self.assertEqual((r["removed"], r["launch_options"]), (["OptiScaler"], f"{runner} %command% -skipStartScreen"))
        r = await p.set_game_backend("1091500", "none", r["launch_options"])
        self.assertEqual((r["removed"], r["launch_options"]), (["MAKO"], "-skipStartScreen"))
        await p.mako_uninstall_mako()

if __name__ == "__main__":
    unittest.main()
