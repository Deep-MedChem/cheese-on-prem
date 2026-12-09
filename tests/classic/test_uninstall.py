"""`cheese uninstall` removes this installation's Classic images and nothing else."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ECR = "815935788477.dkr.ecr.us-east-1.amazonaws.com"
ACR = "cheese.azurecr.io"

OWN = [
    f"{ECR}/on-prem/cheese/cheese-database:develop",
    f"{ECR}/on-prem/cheese/cheese-orchestrator:develop",
    f"{ECR}/on-prem/cheese/cheese-search-ui:develop",
    f"{ECR}/on-prem/cheese/ketcher:latest",
]
PACKAGE_ONLY = f"{ECR}/on-prem/cheese/cheese-inference:latest"  # pulled by update-images, not in the compose file
OTHER_CLASSIC = [
    f"{ECR}/on-prem/cheese/cheese-database:latest",          # a second install on the main channel
    f"{ECR}/on-prem/cheese/cheese-orchestrator:<none>",      # an older pull kept for rollback
    f"{ECR}/on-prem/cheese-search-ui/acme:develop",          # pulled before the move to on-prem/cheese
]
NOT_CLASSIC = [
    f"{ECR}/on-prem/cheese/dmc-platform-backend:2026.12.0",  # CHEESE V2
    f"{ECR}/on-prem/cheese/cheese-search-ui:v2-dev",         # CHEESE V2 UI
    f"{ECR}/on-prem/cheese/cheese-search-ui:2026.12.0-r2",   # CHEESE V2 UI, release tag
    f"{ECR}/on-prem/cheese/cheese-database-tools:develop",   # same prefix, different repository
    "nginx:alpine",
]


class UninstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cheese-uninstall-test-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "bin").mkdir()
        shutil.copy(Path(__file__).with_name("fake_docker.py"), self.tmp / "bin" / "docker")
        (self.tmp / "bin" / "docker").chmod(0o755)
        self.state = self.tmp / "docker.json"
        self.home = self.tmp / "home"
        (self.home / ".config" / "cheese").mkdir(parents=True)
        (self.home / ".local" / "bin" / "cheese").mkdir(parents=True)

    def run_uninstall(self, images, containers, answers="y\ny\ny\n", returncode=0, via_cli=False, **env):
        self.state.write_text(json.dumps({"images": images, "containers": containers}))
        full = {
            "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "HOME": str(self.home),
            "FAKE_DOCKER_STATE": str(self.state), "REPO_FOLDER": str(REPO),
            "CHEESE_IMAGE_TAG": "develop", "CHEESE_CUSTOMER": "acme",
            "CHEESE_PACKAGE": "cheese-search-ui,cheese-database, cheese-orchestrator,cheese-inference", **env,
        }
        command = ["bash", str(REPO / "scripts" / "uninstall-cheese")]
        if via_cli:  # `cheese uninstall`, as a customer runs it
            (self.home / ".config" / "cheese" / "cheese-env.sh").touch()
            full["PATH"] = f"{self.tmp / 'bin'}:{REPO / 'scripts'}:{os.environ['PATH']}"
            command = ["bash", str(REPO / "scripts" / "cheese"), "uninstall"]
        result = subprocess.run(command, input=answers,
                                env=full, capture_output=True, text=True)
        self.assertEqual(result.returncode, returncode, result.stderr)
        return json.loads(self.state.read_text()), result

    def test_stopped_install_loses_only_its_own_images(self):
        state, result = self.run_uninstall(OWN + OTHER_CLASSIC + NOT_CLASSIC, [])
        self.assertEqual(state["images"], OTHER_CLASSIC + NOT_CLASSIC)
        self.assertIn("Removed 4 CHEESE Classic image(s)", result.stdout)
        self.assertIn("Left in place: 3 other", result.stdout)
        self.assertFalse((self.home / ".config" / "cheese").exists())

    def test_own_containers_go_and_foreign_ones_keep_their_image(self):
        containers = [
            {"id": "own1", "image": OWN[0], "project": "cheese"},
            {"id": "second1", "image": OWN[1], "project": "cheese-second"},
            {"id": "v2", "image": NOT_CLASSIC[0], "project": "cheese-v2"},
        ]
        state, result = self.run_uninstall(OWN + NOT_CLASSIC, containers)
        self.assertEqual([c["id"] for c in state["containers"]], ["second1", "v2"])
        self.assertEqual(state["images"], [OWN[1]] + NOT_CLASSIC)
        self.assertIn(f"Kept image {OWN[1]}: a container outside this installation", result.stdout)
        self.assertIn("CHEESE has been uninstalled.", result.stdout)

    def test_images_left_from_the_old_registry_are_removed(self):
        old = [ref.replace(ECR, ACR) for ref in OWN[:2]]
        state, _ = self.run_uninstall(old + NOT_CLASSIC, [])
        self.assertEqual(state["images"], NOT_CLASSIC)

    def test_a_container_started_on_another_tag_is_still_this_install(self):
        pinned = f"{ECR}/on-prem/cheese/cheese-orchestrator:hotfix-7"
        state, _ = self.run_uninstall([pinned] + OTHER_CLASSIC, [{"id": "own1", "image": pinned, "project": "cheese"}])
        self.assertEqual(state["images"], OTHER_CLASSIC)
        self.assertEqual(state["containers"], [])

    def test_a_version_tagged_container_goes_and_a_v2_ui_on_the_same_host_stays(self):
        versioned = f"{ECR}/on-prem/cheese/cheese-database:2026.12.1"
        v2_ui = [ref for ref in NOT_CLASSIC if "cheese-search-ui" in ref]
        containers = [
            {"id": "own1", "image": versioned, "project": "cheese"},
            {"id": "v2ui", "image": v2_ui[0], "project": "cheese-v2-1a2b3c4d"},
        ]
        state, result = self.run_uninstall([versioned] + NOT_CLASSIC, containers)
        self.assertEqual([c["id"] for c in state["containers"]], ["v2ui"])
        self.assertEqual(state["images"], NOT_CLASSIC)
        self.assertIn(f"Removing image: {versioned}", result.stdout)
        self.assertNotIn("Left in place", result.stdout)
        self.assertIn("CHEESE has been uninstalled.", result.stdout)

    def test_an_accounts_install_loses_its_auth_ui_from_the_older_path(self):
        auth_ui = f"{ECR}/on-prem/cheese-search-ui/acme:develop-auth"
        state, result = self.run_uninstall([auth_ui] + NOT_CLASSIC, [], CHEESE_UI_IMAGE_TAG="develop-auth")
        self.assertEqual(state["images"], NOT_CLASSIC)
        self.assertIn(f"Removing image: {auth_ui}", result.stdout)

    def test_answering_no_keeps_every_image(self):
        state, _ = self.run_uninstall(OWN + OTHER_CLASSIC, [], answers="n\nn\nn\n")
        self.assertEqual(state["images"], OWN + OTHER_CLASSIC)
        self.assertTrue((self.home / ".config" / "cheese").exists())

    def test_another_compose_project_name_is_respected(self):
        containers = [{"id": "a", "image": OWN[0], "project": "cheese"}, {"id": "b", "image": OWN[1], "project": "site2"}]
        state, _ = self.run_uninstall(OWN, containers, COMPOSE_PROJECT_NAME="site2")
        self.assertEqual([c["id"] for c in state["containers"]], ["a"])
        self.assertEqual(state["images"], [OWN[0]])

    def test_an_image_that_only_update_images_pulls_is_removed(self):
        state, result = self.run_uninstall(OWN + [PACKAGE_ONLY] + OTHER_CLASSIC, [])
        self.assertEqual(state["images"], OTHER_CLASSIC)
        self.assertIn("Removed 5 CHEESE Classic image(s)", result.stdout)

    def assert_nothing_else_removed(self, result):
        self.assertTrue((self.home / ".config" / "cheese").exists())
        self.assertTrue((self.home / ".local" / "bin" / "cheese").exists())
        self.assertNotIn("CHEESE has been uninstalled.", result.stdout)

    def test_a_missing_checkout_fails_before_anything_is_removed(self):
        state, result = self.run_uninstall(OWN, [], returncode=1, REPO_FOLDER=str(self.tmp / "gone"))
        self.assertEqual(state["images"], OWN)
        self.assertIn("docker-compose.yml not found", result.stderr)
        self.assertIn("Nothing was removed.", result.stderr)
        self.assert_nothing_else_removed(result)

    def test_an_unreadable_compose_file_fails_before_anything_is_removed(self):
        state, result = self.run_uninstall(OWN, [], returncode=1, FAKE_DOCKER_COMPOSE_FAILS="1")
        self.assertEqual(state["images"], OWN)
        self.assert_nothing_else_removed(result)

    def test_a_missing_checkout_does_not_stop_an_uninstall_that_keeps_the_images(self):
        state, _ = self.run_uninstall(OWN, [], answers="y\nn\ny\n", REPO_FOLDER=str(self.tmp / "gone"))
        self.assertEqual(state["images"], OWN)
        self.assertFalse((self.home / ".config" / "cheese").exists())

    def test_a_failed_image_removal_keeps_what_a_second_try_needs(self):
        state, result = self.run_uninstall(OWN, [], returncode=1, FAKE_DOCKER_RMI_FAILS=OWN[2])
        self.assertEqual(state["images"], [OWN[2]])
        self.assertIn(f"could not remove image {OWN[2]}", result.stderr)
        self.assert_nothing_else_removed(result)
        state, result = self.run_uninstall(state["images"], [])
        self.assertEqual(state["images"], [])
        self.assertIn("CHEESE has been uninstalled.", result.stdout)

    def test_the_images_are_listed_before_the_questions(self):
        _, result = self.run_uninstall(OWN + OTHER_CLASSIC, [], answers="n\nn\nn\n")
        listed = result.stdout.split("Another CHEESE Classic installation")[0]
        self.assertIn("kept unless you answer y", result.stdout)
        for ref in OWN:
            self.assertIn(ref, listed)
        for ref in OTHER_CLASSIC:
            self.assertNotIn(ref, listed)

    def test_pressing_enter_keeps_the_images(self):
        state, _ = self.run_uninstall(OWN, [], answers="y\n\ny\n")
        self.assertEqual(state["images"], OWN)

    def test_an_image_from_a_configured_mirror_is_removed(self):
        mirror = "registry.example.internal:5000"
        mirrored = [ref.replace(ECR, mirror) for ref in OWN]
        state, result = self.run_uninstall(mirrored + NOT_CLASSIC, [], CHEESE_REGISTRY=mirror)
        self.assertEqual(state["images"], NOT_CLASSIC)
        self.assertIn("Removed 4 CHEESE Classic image(s)", result.stdout)

    def test_docker_not_answering_fails_before_anything_is_removed(self):
        state, result = self.run_uninstall(OWN, [], returncode=1, FAKE_DOCKER_DAEMON_DOWN="1")
        self.assertEqual(state["images"], OWN)
        self.assertIn("Docker does not answer", result.stderr)
        self.assert_nothing_else_removed(result)

    def test_cheese_uninstall_reports_a_failure(self):
        for env in ({"REPO_FOLDER": str(self.tmp / "gone")}, {"FAKE_DOCKER_DAEMON_DOWN": "1"},
                    {"FAKE_DOCKER_RMI_FAILS": OWN[2]}, {"FAKE_DOCKER_DOWN_AFTER": "1"}):
            with self.subTest(env=env):
                _, result = self.run_uninstall(OWN, [], returncode=1, via_cli=True, **env)
                self.assert_nothing_else_removed(result)

    def test_docker_stopping_at_any_point_never_passes_for_a_clean_uninstall(self):
        own = [{"id": "own1", "image": OWN[0], "project": "cheese"}]
        outcomes = set()
        for calls in range(0, 40):
            with self.subTest(daemon_commands_before_it_stops=calls):
                (self.home / ".config" / "cheese").mkdir(parents=True, exist_ok=True)
                (self.home / ".local" / "bin" / "cheese").mkdir(parents=True, exist_ok=True)
                self.state.with_suffix(".calls").unlink(missing_ok=True)
                self.state.write_text(json.dumps({"images": OWN, "containers": own}))
                full = {"PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "HOME": str(self.home),
                        "FAKE_DOCKER_STATE": str(self.state), "REPO_FOLDER": str(REPO), "CHEESE_IMAGE_TAG": "develop",
                        "CHEESE_CUSTOMER": "acme", "CHEESE_PACKAGE": "cheese-database", "FAKE_DOCKER_DOWN_AFTER": str(calls)}
                result = subprocess.run(["bash", str(REPO / "scripts" / "uninstall-cheese")], input="y\ny\ny\n",
                                        env=full, capture_output=True, text=True)
                state = json.loads(self.state.read_text())
                outcomes.add(result.returncode)
                if result.returncode == 0:
                    self.assertEqual((state["images"], state["containers"]), ([], []), result.stdout)
                else:
                    self.assertEqual(result.returncode, 1)
                    self.assert_nothing_else_removed(result)
        self.assertEqual(outcomes, {0, 1})

    def test_an_own_container_docker_will_not_remove_is_a_failure(self):
        own = [{"id": "own1", "image": OWN[0], "project": "cheese"}]
        state, result = self.run_uninstall(OWN, own, returncode=1, via_cli=True, FAKE_DOCKER_RM_FAILS="1")
        self.assertEqual([c["id"] for c in state["containers"]], ["own1"])
        self.assertIn(OWN[0], state["images"])
        self.assertIn("could not remove this installation's container(s)", result.stderr)
        self.assertNotIn("outside this installation", result.stdout)
        self.assert_nothing_else_removed(result)

    def test_cheese_returns_the_exit_status_of_other_commands_too(self):
        (self.home / ".config" / "cheese" / "cheese-env.sh").touch()
        env = {"PATH": f"{self.tmp / 'bin'}:{REPO / 'scripts'}:{os.environ['PATH']}", "HOME": str(self.home)}
        # No engine config in this HOME: remove-db cannot do its work.
        result = subprocess.run(["bash", str(REPO / "scripts" / "cheese"), "remove-db", "NO-SUCH-DB", "--yes"],
                                env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cheese_uninstall_succeeds(self):
        state, result = self.run_uninstall(OWN + OTHER_CLASSIC, [], via_cli=True)
        self.assertEqual(state["images"], OTHER_CLASSIC)
        self.assertIn("CHEESE has been uninstalled.", result.stdout)


if __name__ == "__main__":
    unittest.main()
