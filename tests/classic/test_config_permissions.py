"""Installing and updating must not open up the stored AWS key (it was chmod -R 777)."""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class ConfigPermissionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cheese-permissions-test-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / "home"
        self.config = self.home / ".config" / "cheese"
        self.config.mkdir(parents=True)
        (self.home / ".local" / "bin" / "cheese").mkdir(parents=True)

    def write(self, name, file_mode):
        path = self.config / name
        path.write_text("x\n")
        path.chmod(file_mode)
        return path

    def set_permissions(self):
        subprocess.run(["bash", "-c", 'source "$1"; set_config_permissions "$2"', "_",
                        str(REPO / "scripts" / "_config-permissions"), str(self.config)], check=True)

    def test_private_files_stay_private_and_nothing_is_world_writable(self):
        key = self.write("aws-credentials.conf", 0o600)
        other_secret = self.write("supabase.env", 0o600)
        env = self.write("cheese-env-file.conf", 0o777)
        group_only = self.write("nginx.conf", 0o640)
        self.config.chmod(0o700)  # as `cheese aws-auth` leaves it
        self.set_permissions()
        self.assertEqual(mode(key), 0o600)
        self.assertEqual(mode(other_secret), 0o600)
        self.assertEqual(mode(env), 0o755)
        self.assertEqual(mode(group_only), 0o644)
        self.assertEqual(mode(self.config), 0o700)

    def test_a_key_opened_up_by_an_earlier_update_is_closed_again(self):
        key = self.write("aws-credentials.conf", 0o777)
        self.config.chmod(0o777)
        self.set_permissions()
        self.assertEqual(mode(key), 0o600)
        self.assertEqual(mode(self.config), 0o755)

    def test_update_scripts_keeps_the_key_private(self):
        repo = self.tmp / "repo"  # a copy: update-scripts runs `git pull` in REPO_FOLDER
        shutil.copytree(REPO / "scripts", repo / "scripts")
        shutil.copytree(REPO / "install", repo / "install")
        key = self.write("aws-credentials.conf", 0o600)
        result = subprocess.run(["bash", str(repo / "scripts" / "update-scripts")], capture_output=True, text=True,
                                env={"PATH": os.environ["PATH"], "HOME": str(self.home), "REPO_FOLDER": str(repo)})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(mode(key), 0o600)
        self.assertTrue((self.home / ".local" / "bin" / "cheese" / "cheese").exists())


if __name__ == "__main__":
    unittest.main()
