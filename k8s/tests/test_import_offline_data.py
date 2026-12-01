"""import-offline-data: subset, corruption, retry and immutability.

python3 -m unittest discover -s k8s/tests
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "import-offline-data"


class ImportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.media, self.data = self.root / "media", self.root / "data"
        self.data.mkdir()
        # "other" is listed in SHA256SUMS but is not on this media.
        for folder in ("releases/aa/1.1", "releases/bb/2.1", "releases/other/3.1", "models"):
            for name in ("manifest.json", "manifest.sig", "sub dir/data.bin"):
                path = self.media / "payload" / folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"{folder}/{name}")
        paths = sorted(p for p in self.media.rglob("*") if p.is_file())
        sums = "".join(f"{self.sha(p)}  {p.relative_to(self.media)}\n" for p in paths)
        (self.media / "SHA256SUMS").write_text(sums)
        self.trusted = "sha256:" + self.sha(self.media / "SHA256SUMS")
        subprocess.run(["rm", "-r", self.media / "payload/releases/other"], check=True)
        self.model = self.sha(self.media / "payload/models/manifest.json")
        self.render("aa/1.1", "bb/2.1")

    @staticmethod
    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def render(self, *libraries):
        pins = [(f"models/{self.model}", self.model)]
        for lib in libraries:
            pins.append((f"releases/{lib}", hashlib.sha256(f"releases/{lib}/manifest.json".encode()).hexdigest()))
        lines = [f'            - "/data/{folder}/manifest.json={sha}"\n' for folder, sha in pins]
        (self.root / "rendered.yaml").write_text("args:\n" + "".join(lines))

    def run_import(self, trusted=None):
        command = [sys.executable, "-I", SCRIPT, "--rendered", self.root / "rendered.yaml", "--media", self.media]
        command += ["--data", self.data, "--trusted-digest", trusted or self.trusted]
        return subprocess.run(command, capture_output=True, text=True)

    def installed(self):
        return sorted(str(p.parent.relative_to(self.data)) for p in self.data.rglob("manifest.json"))

    def test_subset_then_present_then_added_library(self):
        self.render("aa/1.1")
        result = self.run_import()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.installed(), [f"models/{self.model}", "releases/aa/1.1"])
        mode = os.stat(self.data / "releases/aa/1.1/sub dir/data.bin").st_mode & 0o777
        self.assertEqual(mode, 0o644)
        self.render("aa/1.1", "bb/2.1")
        result = self.run_import()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("present"), 2)
        self.assertIn("releases/bb/2.1", self.installed())

    def test_corrupt_media_then_retry(self):
        bad = self.media / "payload/releases/bb/2.1/sub dir/data.bin"
        good = bad.read_bytes()
        bad.write_bytes(b"x" * len(good))
        result = self.run_import()
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not match SHA256SUMS", result.stderr)
        self.assertEqual(self.installed(), [f"models/{self.model}", "releases/aa/1.1", "releases/bb/.partial.2.1"])
        bad.write_bytes(good)
        self.assertEqual(self.run_import().returncode, 0)
        self.assertEqual(self.installed(), [f"models/{self.model}", "releases/aa/1.1", "releases/bb/2.1"])

    def test_interrupted_run_and_missing_media_file(self):
        stale = self.data / "releases/aa/.partial.1.1/junk"
        stale.parent.mkdir(parents=True)
        stale.write_text("junk")
        missing = self.media / "payload/models/manifest.sig"
        content = missing.read_bytes()
        missing.unlink()
        self.assertEqual(self.run_import().returncode, 1)
        self.assertNotIn(f"models/{self.model}", self.installed())
        self.assertIn("releases/aa/1.1", self.installed())
        missing.write_bytes(content)
        self.assertEqual(self.run_import().returncode, 0)
        self.assertFalse(list(self.data.rglob("junk")))

    def test_existing_folder_is_verified_never_repaired(self):
        self.run_import()
        target = self.data / "releases/aa/1.1"
        (target / "extra").write_text("x")
        self.assertIn("missing or extra", self.run_import().stderr)
        (target / "extra").unlink()
        (target / "sub dir/data.bin").write_text("changed")
        result = self.run_import()
        self.assertEqual(result.returncode, 1)
        self.assertEqual((target / "sub dir/data.bin").read_text(), "changed")
        (target / "sub dir/data.bin").unlink()
        (target / "sub dir/data.bin").symlink_to(self.media / "payload/releases/aa/1.1/sub dir/data.bin")
        self.assertIn("is a link", self.run_import().stderr)

    def test_refused_before_anything_is_written(self):
        self.assertIn("not the trusted", self.run_import("sha256:" + "0" * 64).stderr)
        self.render("other/3.1", "aa/9.9")
        self.assertIn("do not match", self.run_import().stderr)
        (self.root / "rendered.yaml").write_text("kind: Deployment\n")
        self.assertIn("pins no library", self.run_import().stderr)
        self.assertEqual(list(self.data.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
