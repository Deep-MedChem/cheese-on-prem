"""Contract tests at the packaged CLI entry point, without cluster credentials."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
UID = "12340000-0000-4000-8000-0123456789ab"


class KubernetesCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.kit = self.root / "kit"
        self.site = self.root / "site"
        self.kit.mkdir()
        self.site.mkdir()
        (self.root / "python3").symlink_to(sys.executable)
        self.log = self.root / "calls"
        self.env = dict(os.environ, PATH=str(self.root) + ":" + os.environ["PATH"], LOG=str(self.log))
        self.config = dict(context="customer", namespace="pilot", cluster_uid=UID, addon=".",
                           values="values.yaml", import_values="stock.yaml", profile="profile.json", profile_sha256="a" * 64,
                           runtime_image="registry/cheese@sha256:" + "b" * 64, grant="grant.json",
                           recipient_key="private.pem", publisher_key="publisher.pem", grant_issuer_key="issuer.pem",
                           cluster_licence="license.json", libraries={"stock": "1"}, url="https://site.test")
        self.values = {"platform": {"licence": {"clusterBound": True}}}
        shutil.copy(SCRIPTS / "cheese", self.kit)
        (self.kit / "VERSION").write_text("2026.12.0\n")
        script = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
name = Path(sys.argv[0]).name
with open(os.environ["LOG"], "a") as out:
    print(json.dumps([name, *sys.argv[1:]]), file=out)
if name == "kubectl":
    if "deployment" in sys.argv:
        print(os.environ.get("API_OWNER", "cheese-protected-eval"))
    elif "version" in sys.argv:
        print('{"serverVersion":{"gitVersion":"v1.37.2"}}')
    else:
        print(os.environ.get("TEST_UID", "12340000-0000-4000-8000-0123456789ab"))
if name == "helm":
    print(os.environ.get("HELM_ROWS", '[{"name":"cheese-protected-eval","revision":"3","chart":"cheese-1","status":"deployed"}]'))
if name == "verify-site":
    sys.exit(int(os.environ.get("VERIFY_EXIT", "0")))
"""
        for path in [self.root / "helm", self.root / "kubectl", self.site / "protected-site",
                     self.kit / "verify-site", self.kit / "support-bundle", self.kit / "import-offline-data"]:
            path.write_text(script)
            path.chmod(0o755)

    def cli(self, *args, site=True, expected=0):
        self.log.write_text("")
        path = self.site / "operator.yaml"
        path.write_text(yaml.safe_dump(self.config))
        (self.site / "values.yaml").write_text(yaml.safe_dump(self.values))
        opts = ["--site", path] if site else []
        result = subprocess.run([self.kit / "cheese", *args, *opts], cwd=self.root, env=self.env,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        return result.stdout + result.stderr

    def test_information_needs_no_cluster(self):
        self.assertIn("activate", self.cli("--help", site=False))
        self.assertIn("2026.12.0", self.cli("--version", site=False))
        self.assertEqual(self.calls, [])
        self.assertIn(UID, self.cli("identity", "--context", "customer", site=False))

    def test_offline_import_install_and_update(self):
        self.cli("import", "--media", "/stage/packages")
        self.assertEqual(self.calls[-1][-2:], ["--media", "/stage/packages"])
        for action in ("install", "update"):
            self.cli(action)
            helper = self.calls[-1]
            self.assertEqual(helper[:6], ["protected-site", "deploy", "--context", "customer", "--namespace", "pilot"])
            self.assertIn(str(self.kit), helper)
            self.assertIn(str(self.site / "license.json"), helper)
            self.assertIn(str(self.site / "grant.json"), helper)
            self.assertNotIn("--connected-policy", helper)
        self.assertIn("helm", [call[0] for call in self.calls])

    def test_stock_import_uses_verified_kit_chart_and_pinned_target(self):
        self.cli("import-stock", "--media", "/media", "--data", "/mounted", "--digest", "a" * 64)
        self.assertIn(str(self.kit / "cheese-2026.12.0.tgz"), self.calls[-2])
        self.assertIn(str(self.site / "stock.yaml"), self.calls[-2])
        self.assertEqual(self.calls[-1][0], "import-offline-data")

    def test_connected_activation_and_install(self):
        self.config.pop("cluster_licence")
        self.config["connected_policy"] = "policy.json"
        self.values["platform"]["licence"] = {"connectedProtected": True}
        self.cli("activate", "--output", "lease.json")
        self.assertEqual(self.calls[-1][1], "activate")
        self.assertEqual(self.calls[-1][-2:], ["--license-output", "lease.json"])
        self.cli("activate")
        self.assertEqual(self.calls[-1][1], "activate")
        self.assertNotIn("--license-output", self.calls[-1])
        for action in ("install", "update"):
            self.cli(action)
            self.assertIn(str(self.site / "policy.json"), self.calls[-1])
            self.assertNotIn("--license-file", self.calls[-1])
            self.assertIn(str(self.site / "grant.json"), self.calls[-1])

    def test_connected_install_uses_the_grant_the_agent_fetched(self):
        self.config.pop("cluster_licence")
        self.config.pop("grant")
        self.config["connected_policy"] = "policy.json"
        self.values["platform"]["licence"] = {"connectedProtected": True}
        for action in ("install", "update"):
            self.cli(action)
            self.assertEqual(self.calls[-1][:2], ["protected-site", "deploy"])
            self.assertNotIn("--grant-file", self.calls[-1])
            self.assertIn("--recipient-private-key", self.calls[-1])

    def test_connected_commands_are_unchanged_without_a_site_made_key(self):
        self.config.pop("cluster_licence")
        self.config.pop("grant")
        self.config["connected_policy"] = "policy.json"
        self.values["platform"]["licence"] = {"connectedProtected": True}
        site = self.site
        common = ["--context", "customer", "--namespace", "pilot", "--kit", str(self.kit),
                  "--values", str(site / "values.yaml"), "--profile", str(site / "profile.json"),
                  "--profile-sha256", "a" * 64, "--runtime-image", self.config["runtime_image"],
                  "--connected-policy", str(site / "policy.json")]
        keys = ["--recipient-private-key", str(site / "private.pem"), "--publisher-key", str(site / "publisher.pem"),
                "--grant-issuer-key", str(site / "issuer.pem")]
        for args, helper in ((["activate"], ["activate", *common]),
                             (["import", "--media", "/stage"], ["import", *common, "--media", "/stage"]),
                             (["install"], ["deploy", *common, *keys]), (["update"], ["deploy", *common, *keys])):
            self.cli(*args)
            self.assertEqual(self.calls[-1], ["protected-site", *helper])
        for action in ("keygen", "personalise"):
            self.assertIn(f"{action} is only for a connected site that makes its own recipient key",
                          self.cli(action, expected=1))
            self.assertNotIn("protected-site", [x[0] for x in self.calls])

    def test_site_made_recipient_key(self):
        self.config["recipient_public_key"] = "public.pem"
        self.assertIn("recipient_public_key is for a connected cluster licence", self.cli("install", expected=1))
        self.assertNotIn("protected-site", [x[0] for x in self.calls])
        self.config.pop("cluster_licence")
        self.config.pop("grant")
        self.config["connected_policy"] = "policy.json"
        self.values["platform"]["licence"] = {"connectedProtected": True}
        public = ["--recipient-public-key", str(self.site / "public.pem")]
        trust = ["--publisher-key", str(self.site / "publisher.pem"), "--grant-issuer-key", str(self.site / "issuer.pem")]
        private = ["--recipient-private-key", str(self.site / "private.pem")]
        self.cli("keygen")
        self.assertEqual(self.calls[-1], ["protected-site", "keygen", *private, *public])
        self.cli("activate")
        self.assertEqual(self.calls[-1][-4:], ["--connected-policy", str(self.site / "policy.json"), *public])
        self.cli("import", "--media", "/stage")
        self.assertEqual(self.calls[-1][-4:], [*public, "--media", "/stage"])
        self.cli("personalise")
        self.assertEqual(self.calls[-1][:2], ["protected-site", "personalise"])
        self.assertEqual(self.calls[-1][-6:], [*public, *trust])
        self.assertNotIn("--recipient-private-key", self.calls[-1])
        for action in ("install", "update"):
            self.cli(action)
            self.assertEqual(self.calls[-1][:2], ["protected-site", "deploy"])
            self.assertEqual(self.calls[-1][-8:], [*public, *private, *trust])

    def test_offline_install_needs_its_grant_file(self):
        self.config.pop("grant")
        self.assertIn("site file requires grant", self.cli("install", expected=1))
        self.assertNotIn("protected-site", [x[0] for x in self.calls])

    def test_wrong_cluster_or_mode_cannot_deploy(self):
        self.env["TEST_UID"] = "12340000-0000-4000-8000-0123456789bb"
        self.assertIn("cluster UID differs", self.cli("update", expected=1))
        self.assertEqual([x[0] for x in self.calls], ["kubectl"])
        del self.env["TEST_UID"]
        for licence in ({}, {"clusterBound": True, "connectedProtected": True}):
            self.values["platform"]["licence"] = licence
            self.assertIn("exactly one cluster licence", self.cli("install", expected=1))
            self.assertEqual([x[0] for x in self.calls], ["kubectl"])

    def test_missing_release_and_real_search_result(self):
        self.env["HELM_ROWS"] = "[]"
        self.assertIn("no installed Helm release", self.cli("update", expected=1))
        self.assertNotIn("protected-site", [x[0] for x in self.calls])
        del self.env["HELM_ROWS"]
        self.env["API_OWNER"] = ""
        self.assertIn("requires an installed protected API", self.cli("update", expected=1))
        del self.env["API_OWNER"]
        self.assertIn("revision 3", self.cli("status"))
        self.assertEqual(self.calls[-1], ["verify-site", "https://site.test", "stock=1"])
        self.env["VERIFY_EXIT"] = "1"
        self.cli("status", expected=1)
        self.cli("diagnostics", "--output", "report.json")
        self.assertIn("cheese-protected-eval", self.calls[-1])
        self.assertEqual(self.calls[-1][-2:], ["--output", "report.json"])
        (self.root / "report.json").write_text("{}")
        output = self.cli("diagnostics", "--output", "report.json", expected=1)
        self.assertIn("report.json already exists; choose a new name or remove the old report", output)
        self.assertNotIn("Traceback", output)
        self.assertNotIn("support-bundle", [x[0] for x in self.calls])
