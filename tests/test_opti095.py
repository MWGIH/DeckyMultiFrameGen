import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401

import main
from multifg import fsr4lite, opti095
from multifg.optiscaler import FSR4_VARIANTS


class Opti095Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.settings = mock.patch.object(main, "SETTINGS", main.Settings(self.dir / "s.json"))
        self.settings.start()

    def tearDown(self):
        self.settings.stop()
        self.tmp.cleanup()

    def test_is_an_on_demand_variant_with_amds_file(self):
        v = FSR4_VARIANTS[opti095.VARIANT]
        self.assertTrue(v["prepared_on_demand"])
        self.assertEqual(v["injector"]["sha256"], opti095.FILES["OptiScaler.dll"])
        self.assertEqual([e["sha256"] for e in v["extra_files"]], [fsr4lite.AMD_DLL["sha256"]])
        self.assertEqual(v["config_overrides"]["FSR.Fsr4ForceEnableInt8"], "2")
        self.assertEqual(v["config_overrides"]["Plugins.LoadCustomAmdxc64OnRdna2"], "false")

    def test_picked_per_game_and_gated_like_lite(self):
        p = main.Plugin()
        self.assertEqual(asyncio.run(p.optiscaler_fsr4_files("10", "opti095"))["files"], "opti095")
        self.assertEqual(main._opti_variant("10"), opti095.VARIANT)
        self.assertIn("opti095", main.OPTI_FSR4_LITE_LIKE)

    def test_prepare_builds_the_folder_and_cleans_up_on_failure(self):
        fgmod, cache, amd = self.dir / "fgmod", self.dir / "cache", self.dir / "amd"
        fgmod.mkdir()

        def fake_amd(dest, reuse=None):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"amd")
            return "cached"

        def fake_extract(archive, folder):
            for name in opti095.FILES:
                (folder / name).write_bytes(b"MZ")

        def renames(src, folder):
            folder.mkdir()
            (folder / "dxgi.dll").write_bytes(src.read_bytes())
            return True

        with mock.patch.object(fsr4lite, "fetch_amd_dll", fake_amd), \
                mock.patch.object(opti095, "fetch_archive", return_value=cache / opti095.ARCHIVE["name"]), \
                mock.patch.object(opti095, "extract", fake_extract), \
                mock.patch.object(fsr4lite, "amd_dll_valid", side_effect=lambda p: p.is_file()):
            r = opti095.prepare(fgmod, cache, amd, renames)
            self.assertEqual(r["optiscaler"], opti095.ARCHIVE["name"])
            self.assertTrue(opti095.prepared(fgmod))
            with mock.patch.object(opti095, "extract", side_effect=opti095.Opti095Error("bad")):
                with self.assertRaises(opti095.Opti095Error):
                    opti095.prepare(fgmod, cache, amd, renames)
            self.assertFalse((fgmod / opti095.DIR_NAME).exists())


if __name__ == "__main__":
    unittest.main()
