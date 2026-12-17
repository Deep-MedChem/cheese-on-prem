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

    def set_permissions(self, **env):
        subprocess.run(["bash", "-c", 'source "$1"; set_config_permissions "$2"', "_",
                        str(REPO / "scripts" / "_config-permissions"), str(self.config)], check=True,
                       env={"PATH": os.environ["PATH"], **env})

    def update_scripts(self):
        repo = self.tmp / "repo"  # a copy: update-scripts runs `git pull` in REPO_FOLDER
        if not repo.exists():
            shutil.copytree(REPO / "scripts", repo / "scripts")
            shutil.copytree(REPO / "install", repo / "install")
        result = subprocess.run(["bash", str(repo / "scripts" / "update-scripts")], capture_output=True, text=True,
                                env={"PATH": os.environ["PATH"], "HOME": str(self.home), "REPO_FOLDER": str(repo)})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_stricter_files_keep_their_mode_and_nothing_is_group_or_world_writable(self):
        key = self.write("aws-credentials.conf", 0o600)
        other_secret = self.write("supabase.env", 0o600)
        tls_key = self.write("nginx.key", 0o640)
        env = self.write("cheese-env-file.conf", 0o777)
        self.config.chmod(0o700)  # as `cheese aws-auth` leaves it
        self.set_permissions()
        self.assertEqual(mode(key), 0o600)
        self.assertEqual(mode(other_secret), 0o600)
        self.assertEqual(mode(tls_key), 0o640)
        self.assertEqual(mode(env), 0o755)
        self.assertEqual(mode(self.config), 0o700)

    def test_a_key_opened_up_by_an_earlier_update_is_closed_again(self):
        key = self.write("aws-credentials.conf", 0o777)
        self.config.chmod(0o777)
        self.set_permissions()
        self.assertEqual(mode(key), 0o600)
        self.assertEqual(mode(self.config), 0o755)

    def test_the_accounts_files_are_owner_only(self):
        supabase = self.write("supabase.env", 0o644)
        env = self.write("cheese-env-file.conf", 0o644)
        env.write_text("CHEESE_CUSTOMER=acme\nSUPABASE_SERVICE_ROLE_KEY=dummy\n")
        self.set_permissions()
        self.assertEqual(mode(supabase), 0o600)
        self.assertEqual(mode(env), 0o644)  # no accounts keys in it yet
        env.write_text("CHEESE_CUSTOMER=acme\nSUPABASE_SERVICE_ROLE_KEY=generated-value\n")
        self.set_permissions()
        self.assertEqual(mode(env), 0o600)

    def test_a_key_at_a_custom_path_is_closed_too(self):
        for how in ("environment", "config file"):
            with self.subTest(recorded_in=how):
                custom = self.tmp / f"keys-{how[:3]}" / "cheese-aws.conf"
                custom.parent.mkdir()
                custom.write_text("x\n")
                custom.chmod(0o777)
                if how == "environment":
                    self.set_permissions(CHEESE_AWS_CREDENTIALS_FILE=str(custom))
                else:
                    self.write("cheese-env-file.conf", 0o644).write_text(
                        f"CHEESE_CUSTOMER=acme\nCHEESE_AWS_CREDENTIALS_FILE={custom}\n")
                    self.set_permissions()
                self.assertEqual(mode(custom), 0o600)

    def test_update_scripts_twice_on_an_install_made_by_the_old_installer(self):
        scripts = self.home / ".local" / "bin" / "cheese"
        scripts.chmod(0o777)
        old_script = scripts / "cheese"
        old_script.write_text("#!/bin/bash\n")
        old_script.chmod(0o777)
        key = self.write("aws-credentials.conf", 0o600)
        custom = self.tmp / "cheese-aws.conf"
        custom.write_text("x\n")
        custom.chmod(0o777)
        self.write("cheese-env-file.conf", 0o777).write_text(f"CHEESE_AWS_CREDENTIALS_FILE={custom}\n")
        tls_key = self.write("nginx.key", 0o640)
        for _ in range(2):
            self.update_scripts()
            self.assertEqual(mode(key), 0o600)
            self.assertEqual(mode(custom), 0o600)
            self.assertEqual(mode(tls_key), 0o640)
            self.assertEqual(mode(scripts), 0o755)
            for installed in scripts.iterdir():
                self.assertEqual(mode(installed) & 0o022, 0, installed.name)


if __name__ == "__main__":
    unittest.main()
