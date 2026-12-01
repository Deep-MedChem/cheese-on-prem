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
    f"{ECR}/on-prem/cheese-search-ui/acme:develop",
    f"{ECR}/on-prem/ketcher/acme:latest",
]
OTHER_CLASSIC = [
    f"{ECR}/on-prem/cheese/cheese-database:latest",          # a second install on the main channel
    f"{ECR}/on-prem/cheese/cheese-orchestrator:<none>",      # an older pull kept for rollback
    f"{ECR}/on-prem/cheese-search-ui/other:develop",         # another customer segment
]
NOT_CLASSIC = [
    f"{ECR}/on-prem/cheese/dmc-platform-backend:2026.12.0",  # CHEESE V2
    f"{ECR}/on-prem/cheese/cheese-search-ui:v2-dev",         # CHEESE V2 UI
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

    def run_uninstall(self, images, containers, answers="y\ny\ny\n", **env):
        self.state.write_text(json.dumps({"images": images, "containers": containers}))
        full = {
            "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "HOME": str(self.home),
            "FAKE_DOCKER_STATE": str(self.state), "REPO_FOLDER": str(REPO),
            "CHEESE_IMAGE_TAG": "develop", "CHEESE_CUSTOMER": "acme", **env,
        }
        result = subprocess.run(["bash", str(REPO / "scripts" / "uninstall-cheese")], input=answers,
                                env=full, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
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
        self.assertIn(f"could not remove image {OWN[1]}", result.stderr)

    def test_images_left_from_the_old_registry_are_removed(self):
        old = [ref.replace(ECR, ACR) for ref in OWN[:2]]
        state, _ = self.run_uninstall(old + NOT_CLASSIC, [])
        self.assertEqual(state["images"], NOT_CLASSIC)

    def test_a_container_started_on_another_tag_is_still_this_install(self):
        pinned = f"{ECR}/on-prem/cheese/cheese-orchestrator:hotfix-7"
        state, _ = self.run_uninstall([pinned] + OTHER_CLASSIC, [{"id": "own1", "image": pinned, "project": "cheese"}])
        self.assertEqual(state["images"], OTHER_CLASSIC)
        self.assertEqual(state["containers"], [])

    def test_answering_no_keeps_every_image(self):
        state, _ = self.run_uninstall(OWN + OTHER_CLASSIC, [], answers="n\nn\nn\n")
        self.assertEqual(state["images"], OWN + OTHER_CLASSIC)
        self.assertTrue((self.home / ".config" / "cheese").exists())

    def test_another_compose_project_name_is_respected(self):
        containers = [{"id": "a", "image": OWN[0], "project": "cheese"}, {"id": "b", "image": OWN[1], "project": "site2"}]
        state, _ = self.run_uninstall(OWN, containers, COMPOSE_PROJECT_NAME="site2")
        self.assertEqual([c["id"] for c in state["containers"]], ["a"])
        self.assertEqual(state["images"], [OWN[0]])


if __name__ == "__main__":
    unittest.main()
