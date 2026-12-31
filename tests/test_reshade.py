import hashlib
import io
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import support

from multifg import leftovers, reshade

DLL_BYTES = b"MZ fake ReShade64"
SETUP = io.BytesIO()
with zipfile.ZipFile(SETUP, "w") as z:
    z.writestr("ReShade64.dll", DLL_BYTES)
    z.writestr("ReShade32.dll", b"MZ32")
SETUP_BYTES = b"MZstub" + SETUP.getvalue()


def shader_zip(top: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{top}/Shaders/A.fx", "fx")
        z.writestr(f"{top}/Textures/a.png", "png")
        z.writestr(f"{top}/LICENSE", "MIT")
        z.writestr(f"{top}/README.md", "not copied")
    return buf.getvalue()


def fake_curl(url, dest, timeout=0):
    if "reshade.me" in url:
        Path(dest).write_bytes(SETUP_BYTES)
    else:
        Path(dest).write_bytes(shader_zip("repo-" + url.rsplit("/", 1)[1]))


RELEASE = {**reshade.RELEASE, "sha256": hashlib.sha256(SETUP_BYTES).hexdigest(),
           "dll_sha256": hashlib.sha256(DLL_BYTES).hexdigest()}


@mock.patch.object(reshade, "RELEASE", RELEASE)
@mock.patch.object(reshade, "_curl", fake_curl)
class ReShadeTests(unittest.TestCase):
    def setUp(self):
        self.home = support.reset_home()
        self.rs = reshade.ReShade(self.home / "cache")
        self.game = self.home / "game"
        self.game.mkdir()
        (self.game / "OptiScaler.ini").write_bytes(b"[Plugins]\r\nLoadAsiPlugins=auto\r\nLoadReshade=auto\r\n")

    def test_fetch_extracts_dll_and_effects(self):
        self.rs.fetch()
        self.assertTrue(self.rs.ready())
        self.assertEqual(self.rs.dll_path().read_bytes(), DLL_BYTES)
        sweet = self.rs.shaders_dir("SweetFX")
        self.assertTrue((sweet / "Shaders" / "A.fx").is_file())
        self.assertTrue((sweet / "LICENSE").is_file())
        self.assertFalse((sweet / "README.md").exists())

    def test_bad_checksum_is_refused(self):
        with mock.patch.object(reshade, "RELEASE", {**RELEASE, "sha256": "0" * 64}):
            with self.assertRaises(reshade.ReShadeError):
                self.rs.fetch()
        self.assertFalse(self.rs.dll_path().exists())

    def test_enable_and_disable(self):
        self.rs.fetch()
        self.assertEqual(self.rs.enable(self.game), "on")
        ini = (self.game / "OptiScaler.ini").read_text()
        self.assertIn("LoadReshade=true", ini)
        self.assertEqual((self.game / "ReShade64.dll").read_bytes(), DLL_BYTES)
        rini = (self.game / "ReShade.ini").read_text()
        self.assertIn("GamepadNavigation=1", rini)
        self.assertIn("SweetFX\\Shaders\\**", rini)
        self.assertTrue(self.rs.status(self.game)["on"])
        # again: nothing doubled in the search paths
        self.rs.enable(self.game)
        self.assertEqual((self.game / "ReShade.ini").read_text().count("SweetFX\\Shaders"), 1)

        (self.game / "ReShade.log").write_text("log")
        self.assertTrue(self.rs.disable(self.game))
        self.assertIn("LoadReshade=auto", (self.game / "OptiScaler.ini").read_text())
        self.assertFalse((self.game / "ReShade64.dll").exists())
        self.assertFalse((self.game / "ReShade.log").exists())
        self.assertTrue((self.game / "ReShade.ini").exists())   # chosen effects kept
        self.assertFalse(self.rs.disable(self.game))

    def test_someone_elses_reshade_is_kept(self):
        self.rs.fetch()
        (self.game / "ReShade64.dll").write_bytes(b"MZ other")
        self.assertEqual(self.rs.enable(self.game), "own")
        self.rs.disable(self.game)
        self.assertEqual((self.game / "ReShade64.dll").read_bytes(), b"MZ other")

    def test_no_optiscaler(self):
        (self.game / "OptiScaler.ini").unlink()
        self.assertEqual(self.rs.enable(self.game), "no-optiscaler")

    def test_leftover_sweep_removes_it(self):
        self.rs.fetch()
        self.rs.enable(self.game)
        done = leftovers.sweep(self.game)
        self.assertIn("ReShade64.dll removed", done)
        self.assertFalse((self.game / "ReShade64.dll").exists())


class AntiCheatTests(unittest.TestCase):
    def test_finds_eac(self):
        home = support.reset_home()
        (home / "g" / "EasyAntiCheat").mkdir(parents=True)
        self.assertEqual(reshade.find_anticheat(home / "g"), ["Easy Anti-Cheat"])
        self.assertEqual(reshade.find_anticheat(home / "none"), [])


if __name__ == "__main__":
    unittest.main()
