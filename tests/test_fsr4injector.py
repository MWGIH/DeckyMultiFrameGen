import asyncio
import hashlib
import shutil
import struct
import unittest
from pathlib import Path

import support  # noqa: F401  (sets up paths and the fake home before main is imported)

import main
from multifg.fsr4injector import FSR4Injector

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "fsr4injector"
TOKEN = "WINEDLLOVERRIDES=amdxc64=n,b"
GPU = {"device": 0x163F, "family": 144, "rev": 1, "arch": "RDNA 2 APU (Van Gogh)", "model": "INT8_LITE",
       "model_name": "INT8 Lite", "verified": False}


def signed_dll(signer: bytes) -> bytes:
    """A PE32+ file whose certificate table holds `signer`, as much as FSR4 Injector 1.3.0's signer check reads."""
    data = bytearray(0x400)
    data[:2] = b"MZ"
    data[0x3C:0x40] = (0x80).to_bytes(4, "little")
    data[0x80:0x84] = b"PE\0\0"
    opt = 0x80 + 24
    data[opt:opt + 2] = b"\x0b\x02"
    cert = b"0\x82 " + signer + b" Code Signing"
    struct.pack_into("<II", data, opt + 112 + 4 * 8, len(data), len(cert))
    return bytes(data) + cert


def run(coro):
    return asyncio.run(coro)


def unpack_release(fsr4: FSR4Injector) -> None:
    """What the install job leaves: FSR4 Injector's release (its real modules, a stand-in shim) and AMD's library
    (stand-in bytes the recipe is pointed at)."""
    shutil.copytree(FIXTURE, fsr4.plugin_dir)
    (fsr4.plugin_dir / "bin").mkdir()
    (fsr4.plugin_dir / "bin" / "amdxc64.dll").write_bytes(b"MZ shim")
    data = b"MZ amd library"
    fsr4.ffx.write_bytes(data)
    m = fsr4.mods()
    m.dll.RECIPE.update(dll_size=len(data), sha256=hashlib.sha256(data).hexdigest())
    fsr4._gpu = dict(GPU)


class FSR4InjectorTests(unittest.TestCase):
    def setUp(self):
        self.home = support.reset_home()
        steam = self.home / ".local" / "share" / "Steam"
        support.add_game(steam, "2420110", "Some FSR 3.1 Game", "FSR Game")
        self.game_dir = steam / "steamapps" / "common" / "FSR Game" / "Bin"
        self.game_dir.mkdir(parents=True)
        (self.game_dir / "amd_fidelityfx_dx12.dll").write_bytes(b"MZ ffx")
        main.FSR4 = FSR4Injector(Path(main.decky.DECKY_PLUGIN_RUNTIME_DIR), Path(main.decky.DECKY_PLUGIN_SETTINGS_DIR))
        self.fsr4 = main.FSR4
        self.plugin = main.Plugin()

    def test_not_installed(self):
        self.assertEqual([b["installed"] for b in run(self.plugin.get_backends()) if b["id"] == "fsr4injector"], [False])
        r = run(self.plugin.set_game_backend("2420110", "fsr4injector", "-dx12"))
        self.assertTrue(r["ok"])
        self.assertIsNone(r["fsr4"])
        self.assertIsNone(r["launch_options"])
        self.assertFalse(run(self.plugin.fsr4_game_on("2420110", ""))["ok"])

    def test_choice_turns_it_on_and_switching_away_takes_it_out(self):
        unpack_release(self.fsr4)
        backend = next(b for b in run(self.plugin.get_backends()) if b["id"] == "fsr4injector")
        self.assertTrue(backend["installed"])
        self.assertEqual(backend["version"], "1.3.0")
        r = run(self.plugin.set_game_backend("2420110", "fsr4injector", "-dx12"))
        self.assertTrue(r["fsr4"]["ok"], r)
        self.assertEqual(r["launch_options"], f"{TOKEN} %command% -dx12")
        for name in ("amdxc64.dll", "amdxcffx64.dll", "fsr4injector.gpu"):
            self.assertTrue((self.game_dir / name).is_file(), name)
        st = run(self.plugin.fsr4_game_status("2420110"))
        self.assertEqual((st["found"], st["enabled"], st["verdict"]), (True, True, "unknown"))

        r = run(self.plugin.set_game_backend("2420110", "none", r["launch_options"]))
        self.assertEqual(r["removed"], ["FSR4 Injector"])
        self.assertEqual(r["launch_options"], "-dx12")
        self.assertEqual(sorted(p.name for p in self.game_dir.iterdir()), ["amd_fidelityfx_dx12.dll"])

    def test_watermark(self):
        unpack_release(self.fsr4)
        r = run(self.plugin.fsr4_watermark("2420110", True, ""))
        self.assertIsNone(r["launch_options"])   # not in the game yet: only remembered
        r = run(self.plugin.set_game_backend("2420110", "fsr4injector", ""))
        self.assertEqual(r["launch_options"], f"{TOKEN} FSR_WATERMARK=1 %command%")
        r = run(self.plugin.fsr4_watermark("2420110", False, r["launch_options"]))
        self.assertEqual(r["launch_options"], f"{TOKEN} %command%")
        self.assertFalse(run(self.plugin.fsr4_game_status("2420110"))["watermark"])
        r = run(self.plugin.fsr4_game_off("2420110", r["launch_options"]))
        self.assertEqual(r["launch_options"], "")

    def test_with_mako(self):
        unpack_release(self.fsr4)
        runner = Path(main._mako_runner())
        runner.parent.mkdir(parents=True, exist_ok=True)
        runner.write_text("")
        r = run(self.plugin.set_game_backend("2420110", "fsr4injector+mako", "-dx12"))
        self.assertEqual(r["launch_options"], f"{TOKEN} {runner} %command% -dx12")
        r = run(self.plugin.set_game_backend("2420110", "mako", r["launch_options"]))
        self.assertEqual((r["removed"], r["launch_options"]), (["FSR4 Injector"], f"{runner} %command% -dx12"))

    def test_full_panel_details(self):
        unpack_release(self.fsr4)
        run(self.plugin.set_game_backend("2420110", "fsr4injector", ""))
        d = run(self.plugin.fsr4_details())
        self.assertEqual((d["version"], d["gpu"]["pci"], d["amd"]["ready"]), ("1.3.0", "1002:163f", True))
        self.assertEqual(d["launch_options"]["watermark"], f"{TOKEN} FSR_WATERMARK=1 %command%")
        self.assertEqual([(g["appid"], g["name"], g["verdict"]) for g in d["games"]],
                         [("2420110", "Some FSR 3.1 Game", "unknown")])
        c = run(self.plugin.fsr4_compatible_games())
        self.assertEqual([(g["appid"], g["enabled"]) for g in c["games"]], [("2420110", True)])

    def test_fidelityfx_dll_not_signed_by_amd_is_flagged(self):
        unpack_release(self.fsr4)
        self.assertTrue(run(self.plugin.fsr4_game_status("2420110"))["ffx_by_amd"])   # unsigned stand-in: no warning
        (self.game_dir / "amd_fidelityfx_dx12.dll").write_bytes(signed_dll(b"Ubisoft Entertainment"))
        self.assertIs(run(self.plugin.fsr4_game_status("2420110"))["ffx_by_amd"], False)
        self.assertEqual([g["ffx_by_amd"] for g in run(self.plugin.fsr4_compatible_games())["games"]], [False])
        (self.game_dir / "amd_fidelityfx_dx12.dll").write_bytes(signed_dll(b"Advanced Micro Devices, Inc."))
        self.assertTrue(run(self.plugin.fsr4_game_status("2420110"))["ffx_by_amd"])

    def test_game_without_fsr_3_1(self):
        unpack_release(self.fsr4)
        (self.game_dir / "amd_fidelityfx_dx12.dll").unlink()
        self.assertFalse(run(self.plugin.fsr4_game_status("2420110"))["found"])
        r = run(self.plugin.set_game_backend("2420110", "fsr4injector", ""))
        self.assertFalse(r["fsr4"]["ok"])
        self.assertIsNone(r["launch_options"])

    def test_deep_fsr_3_1_dll_is_found_where_the_use_list_found_it(self):
        unpack_release(self.fsr4)
        (self.game_dir / "amd_fidelityfx_dx12.dll").unlink()
        deep = self.game_dir.parent / "Engine" / "Plugins" / "Marketplace" / "FSR3" / "Binaries" / "ThirdParty" / "Win64"
        deep.mkdir(parents=True)
        (deep / "amd_fidelityfx_upscaler_dx12.dll").write_bytes(b"MZ ffx")
        self.assertIn("fsr4injector", run(self.plugin.get_game("2420110"))["choices"])
        s = run(self.plugin.fsr4_game_status("2420110"))
        self.assertTrue(s["found"])
        self.assertEqual(s["target_dir"], str(deep))
        self.assertEqual([g["appid"] for g in run(self.plugin.fsr4_compatible_games())["games"]], ["2420110"])
        r = run(self.plugin.set_game_backend("2420110", "fsr4injector", ""))
        self.assertTrue(r["fsr4"]["ok"])
        self.assertTrue((deep / "amdxc64.dll").exists())

    def test_unreal_game_gets_the_shim_next_to_its_exe(self):
        unpack_release(self.fsr4)
        (self.game_dir / "amd_fidelityfx_dx12.dll").unlink()
        root = self.game_dir.parent
        deep = root / "Engine" / "Plugins" / "FSR" / "Binaries" / "ThirdParty" / "Win64"
        deep.mkdir(parents=True)
        (deep / "amd_fidelityfx_loader_dx12.dll").write_bytes(b"MZ ffx")
        exe_dir = root / "PBZ" / "Binaries" / "Win64"
        exe_dir.mkdir(parents=True)
        (exe_dir / "PBZ-Win64-Shipping.exe").write_bytes(b"MZ game")
        (root / "PBZ.exe").write_bytes(b"MZ launcher")
        self.assertEqual(run(self.plugin.fsr4_game_status("2420110"))["target_dir"], str(exe_dir))
        # where 0.9.10 put it: flagged, and moved by switching Use off and on
        self.fsr4.manifest().entries[2420110] = {"target_dir": str(deep), "files": {}, "launch_original": ""}
        self.fsr4.manifest().save()
        s = run(self.plugin.fsr4_game_status("2420110"))
        self.assertEqual(s["verdict"], "failed")
        self.assertIn("Set Use to Off", s["reason"])
        r = self.fsr4.enable(2420110, str(root), "", False)
        self.assertTrue(r["ok"])
        self.assertTrue((exe_dir / "amdxc64.dll").exists())
        self.assertFalse((deep / "amdxc64.dll").exists())
        self.assertEqual(self.fsr4.manifest().entries[2420110]["target_dir"], str(exe_dir))

    def test_remove_needs_games_turned_off(self):
        unpack_release(self.fsr4)
        r = run(self.plugin.set_game_backend("2420110", "fsr4injector", ""))
        self.assertFalse(run(self.plugin.fsr4_remove())["ok"])
        self.assertEqual(run(self.plugin.fsr4_games()), ["2420110"])
        run(self.plugin.fsr4_game_off("2420110", r["launch_options"]))
        self.assertTrue(run(self.plugin.fsr4_remove())["ok"])
        self.assertFalse(self.fsr4.base.exists())

    def test_fsr4_injector_2_uses_its_shim_with_1_4_install_steps(self):
        # 2.0 has no Python modules (issue #71): the install steps come from 1.4.0, the shim from 2.0
        from unittest import mock
        from multifg import fsr4injector, updates
        asset = {"name": "FSR4Injector-1.4.0.zip", "browser_download_url": "https://example.invalid/1.4.0.zip",
                 "size": 10, "digest": "sha256:" + "ab" * 32}
        latest = {"tag_name": "2.0.0", "prerelease": False, "draft": False,
                  "assets": [{"name": "FSR4Injector-2.0.0.zip", "browser_download_url": "x", "size": 3}]}
        with mock.patch.object(updates, "latest_release", return_value=latest), \
                mock.patch.object(updates, "release_assets", return_value=[asset]) as assets:
            rel = self.fsr4.latest(refresh=True)
        assets.assert_called_once_with(fsr4injector.REPO, "1.4.0")
        self.assertEqual((rel["version"], rel["logic_version"]), ("2.0.0", "1.4.0"))
        self.assertEqual((rel["name"], rel["sha256"]), ("FSR4Injector-1.4.0.zip", "ab" * 32))
        self.assertEqual((rel["shim"]["version"], rel["shim"]["url"]), ("2.0.0", "x"))

    def test_update_to_2_takes_its_shim_and_refreshes_games(self):
        import zipfile
        from unittest import mock
        unpack_release(self.fsr4)
        logic = self.fsr4.logic_version()
        self.assertTrue(run(self.plugin.set_game_backend("2420110", "fsr4injector", ""))["fsr4"]["ok"])
        zip_src = Path(self.home) / "src.zip"
        with zipfile.ZipFile(zip_src, "w") as z:
            z.writestr("FSR4Injector/plugin.json", '{"version": "2.0.0"}')
            z.writestr("FSR4Injector/bin/amdxc64.dll", "MZ shim 2")
            z.writestr("FSR4Injector/bin/backend-x86_64", "ELF")
            z.writestr("FSR4Injector/shim/COPYING.LIB", "LGPL")

        def fake_curl(args, **kw):
            shutil.copy(zip_src, args[args.index("-o") + 1])
            return mock.Mock(returncode=0)

        shim = {"version": "2.0.0", "tag": "2.0.0", "name": "FSR4Injector-2.0.0.zip", "url": "x", "sha256": None}
        rel = {"version": "2.0.0", "logic_version": logic, "shim": shim, "name": "unused.zip", "url": "y"}
        with mock.patch.object(self.fsr4, "latest", return_value=rel), \
                mock.patch("multifg.fsr4injector.subprocess.run", side_effect=fake_curl) as curl:
            self.fsr4.job = {"state": "running"}
            self.fsr4._run()
        self.assertEqual(self.fsr4.job["state"], "done", self.fsr4.job)
        self.assertEqual(curl.call_count, 1)   # only 2.0's ZIP: the install release was already there
        self.assertEqual((self.fsr4.version(), self.fsr4.logic_version()), ("2.0.0", logic))
        self.assertEqual(self.fsr4.shim(), self.fsr4.shim_dir / "bin" / "amdxc64.dll")
        self.assertFalse((self.fsr4.shim_dir / "bin" / "backend-x86_64").exists())
        self.assertTrue((self.fsr4.shim_dir / "shim" / "COPYING.LIB").is_file())
        self.assertEqual((self.game_dir / "amdxc64.dll").read_bytes(), b"MZ shim 2")
        self.assertTrue(self.fsr4.ready())
        # nothing newer: no download
        with mock.patch.object(self.fsr4, "latest", return_value=rel), \
                mock.patch("multifg.fsr4injector.subprocess.run", side_effect=fake_curl) as curl:
            self.fsr4._run()
        self.assertEqual(curl.call_count, 0)
        # a 1.x release again (2.x withdrawn): its own shim, 2.0's removed
        with mock.patch.object(self.fsr4, "latest",
                               return_value={"version": logic, "logic_version": logic, "shim": None}):
            self.fsr4._run()
        self.assertEqual(self.fsr4.version(), logic)
        self.assertEqual((self.game_dir / "amdxc64.dll").read_bytes(), b"MZ shim")

    def test_broken_2_0_copy_is_replaced_by_1_4(self):
        # the plugin before this fix unpacked 2.0 over the working copy: the next update puts the 1.x one back
        unpack_release(self.fsr4)
        good = Path(self.home) / "good"
        shutil.copytree(self.fsr4.plugin_dir, good)
        logic = self.fsr4.logic_version()
        shutil.rmtree(self.fsr4.plugin_dir)
        (self.fsr4.plugin_dir / "bin").mkdir(parents=True)
        (self.fsr4.plugin_dir / "plugin.json").write_text('{"version": "2.0.0"}')
        (self.fsr4.plugin_dir / "bin" / "amdxc64.dll").write_bytes(b"MZ shim")
        self.assertIsNone(self.fsr4.mods())
        from unittest import mock

        def fake_unpack(rel):
            shutil.rmtree(self.fsr4.plugin_dir)
            shutil.copytree(good, self.fsr4.plugin_dir)
            self.fsr4._mods = None

        rel = {"version": logic, "logic_version": logic, "shim": None, "size": 1}
        with mock.patch.object(self.fsr4, "latest", return_value=rel), \
                mock.patch.object(self.fsr4, "_unpack", side_effect=fake_unpack) as unpack:
            self.fsr4.job = {"state": "running"}
            self.fsr4._run()
        unpack.assert_called_once()
        self.assertIsNotNone(self.fsr4.mods())

    def test_release_without_modules_keeps_the_installed_copy(self):
        import zipfile
        from unittest import mock
        unpack_release(self.fsr4)
        zip_src = Path(self.home) / "src.zip"
        with zipfile.ZipFile(zip_src, "w") as z:
            z.writestr("plugin.json", '{"version": "2.0.0"}')
            z.writestr("bin/amdxc64.dll", "MZ")
            z.writestr("bin/backend-x86_64", "ELF")

        def fake_curl(args, **kw):
            shutil.copy(zip_src, args[args.index("-o") + 1])
            return mock.Mock(returncode=0)

        rel = {"version": "2.0.0", "name": "FSR4Injector-2.0.0.zip", "url": "x", "sha256": None}
        with mock.patch("multifg.fsr4injector.subprocess.run", side_effect=fake_curl):
            with self.assertRaises(RuntimeError):
                self.fsr4._unpack(rel)
        self.assertIsNotNone(self.fsr4.mods())


if __name__ == "__main__":
    unittest.main()
