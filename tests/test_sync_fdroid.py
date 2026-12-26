"""Unit tests for scripts/sync_fdroid.py (stdlib unittest, no network)."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "sync_fdroid", ROOT / "scripts" / "sync_fdroid.py"
)
sync = importlib.util.module_from_spec(spec)
sys.modules["sync_fdroid"] = sync
spec.loader.exec_module(sync)

PATTERN = r"^MusePrime_.*_android\.apk$"


def release_with(*names):
    return {
        "tag_name": "v0.9.13",
        "assets": [
            {"name": n, "size": 123, "browser_download_url": f"https://example.invalid/{n}"}
            for n in names
        ],
    }


class SelectApkAssetTest(unittest.TestCase):
    def test_picks_android_apk_only(self):
        release = release_with(
            "MusePrime_0.9.13_x64.msi",
            "MusePrime_0.9.13_android.apk",
            "MusePrime_0.9.13_ios.ipa",
        )
        asset = sync.select_apk_asset(release, PATTERN)
        self.assertEqual(asset["name"], "MusePrime_0.9.13_android.apk")

    def test_missing_asset_raises(self):
        with self.assertRaises(SystemExit):
            sync.select_apk_asset(release_with("MusePrime_0.9.13_x64.msi"), PATTERN)

    def test_ambiguous_asset_raises(self):
        release = release_with(
            "MusePrime_0.9.13_android.apk", "MusePrime_0.9.14_android.apk"
        )
        with self.assertRaises(SystemExit):
            sync.select_apk_asset(release, PATTERN)


class FingerprintTest(unittest.TestCase):
    SAMPLE = (
        "Certificate fingerprints:\n"
        "\t SHA1: AA:BB:CC\n"
        "\t SHA256: BF:3B:B2:C3:F6:E3:04:31:A4:3D:D1:83:29:39:04:81:"
        "E7:35:AD:25:F5:56:8F:D5:93:FC:D0:3B:73:80:15:91\n"
    )

    def test_parse(self):
        fp = sync.parse_fingerprint(self.SAMPLE)
        self.assertEqual(
            fp, "BF3BB2C3F6E30431A43DD18329390481E735AD25F5568FD593FCD03B73801591"
        )
        self.assertTrue(sync.format_fingerprint(fp).startswith("BF 3B B2"))

    def test_parse_missing(self):
        self.assertIsNone(sync.parse_fingerprint("no fingerprint here"))


class ConfigAndLandingTest(unittest.TestCase):
    def test_apps_json_only_museprime(self):
        config = sync.load_config(ROOT / "apps.json")
        self.assertEqual(len(config["apps"]), 1)
        self.assertEqual(config["apps"][0]["id"], "com.museprime.app")
        self.assertEqual(
            config["repo"]["url"],
            "https://anonymous-nation.github.io/fdroid-repo/repo",
        )

    def test_landing_page(self):
        config = sync.load_config(ROOT / "apps.json")
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            sync.write_landing_page(
                site, config["repo"], config["apps"][0], "AB" * 32, "v0.9.13"
            )
            page = (site / "index.html").read_text(encoding="utf-8")
            self.assertIn("https://anonymous-nation.github.io/fdroid-repo/repo", page)
            self.assertIn("fingerprint=" + "AB" * 32, page)
            self.assertIn("Shihab Mahmud", page)

    def test_metadata_written(self):
        config = sync.load_config(ROOT / "apps.json")
        with tempfile.TemporaryDirectory() as tmp:
            path = sync.write_metadata(Path(tmp), config["apps"][0])
            text = path.read_text(encoding="utf-8")
            self.assertIn("License: Apache-2.0", text)
            self.assertIn("Repo: https://github.com/anonymous-nation/museprime.git", text)


if __name__ == "__main__":
    unittest.main()
