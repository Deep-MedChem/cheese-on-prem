"""Use the operator CLI with synthetic Kubernetes responses and log records."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(os.environ.get("TEST_SUPPORT_BUNDLE", Path(__file__).parents[1] / "scripts" / "support-bundle"))
STAMP = "2026-12-02 12:00:00"
PRIVATE = ("PRIVATEUSER_91", "PRIVATEREQUEST_91", "PRIVATEBATCH_91", "PRIVATE_ERROR_91",
           "CN1C[C@@H](O)C1=O", "[#6;$([C]=O)]", "internal.invalid", "PRIVATEPOD_91", "PRIVATECTX_91")
IMAGE = "sha256:" + "d" * 64


def request(path, status, extra=""):
    return f"{STAMP} [info     ] request_complete duration_ms=15 method=POST path={path} {extra} status={status}"


class SupportBundleTests(unittest.TestCase):
    def run_bundle(self, lines, *, status=None):
        prefix = {
            "metadata": {"name": PRIVATE[7], "labels": {"app.kubernetes.io/component": "platform"}},
            "spec": {"containers": [{"name": "platform", "image": "internal.invalid/private/" + PRIVATE[2] + "@" + IMAGE}]},
            "status": {"containerStatuses": [{"name": "platform", "ready": True, "restartCount": 1,
                                              "state": {"running": {}}, "lastState": {"terminated": {"reason": "OOMKilled"}},
                                              **(status or {})}]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pods").write_text(json.dumps({"items": [prefix]}))
            (root / "logs").write_text("\n".join(lines))
            stub = root / "kubectl"
            stub.write_text(f"""#!{sys.executable}
import pathlib, sys
root = pathlib.Path(__file__).parent
argv = sys.argv[1:]
if "get" in argv and "pods" in argv:
    sys.stdout.write((root / "pods").read_text())
elif "logs" in argv and "--previous" not in argv:
    sys.stdout.write((root / "logs").read_text())
elif "logs" in argv and "--previous" in argv:
    sys.stderr.write("PRIVATE_ERROR_91: historical log gone")
    sys.exit(1)
else:
    sys.exit(2)
""")
            stub.chmod(0o700)
            output = root / "report.json"
            env = {**os.environ, "PATH": tmp + os.pathsep + os.environ.get("PATH", "")}
            result = subprocess.run([sys.executable, SCRIPT, "--context", PRIVATE[-1], "--namespace", "fixture",
                                     "--release", "cheese", "--since", "2h", "--output", output],
                                    env=env, text=True, capture_output=True, check=True)
            content = output.read_text()
            self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
            for value in PRIVATE:
                self.assertNotIn(value, content + result.stderr)
            return json.loads(content)

    def test_shareable_report_contains_only_reviewed_data(self):
        lines = [
            request("/api/v2/search?query=" + PRIVATE[4], "200",
                    f"request_id={PRIVATE[1]} user_id={PRIVATE[0]} api_key_id={PRIVATE[2]}"),
            request("/api/v2/" + PRIVATE[5], "422"),
            request("/health/ready", "200"),
            f"{STAMP} [warning  ] catalogue_warm_failed error='{PRIVATE[3]} {PRIVATE[4]} {PRIVATE[5]}'",
            f"{STAMP} [error    ] {PRIVATE[3]} params='{PRIVATE[0]} {PRIVATE[4]}'",
            f"ValueError: customer details {PRIVATE[3]} {PRIVATE[4]} {PRIVATE[5]}",
        ]
        result = self.run_bundle(lines)
        self.assertEqual(result["requests"], [
            {"route": "/api/v2/search", "http_status": 200, "count": 1},
            {"route": "other", "http_status": 422, "count": 1},
        ])
        self.assertEqual(result["backend_warnings_and_errors"], {"catalogue_warm_failed": 1, "other_error": 1})
        self.assertEqual(result["containers"], [{"component": "platform", "ready": True, "restarts": 1,
                                                 "image_digest": IMAGE, "state": "running", "reason": None,
                                                 "previous_reason": "OOMKilled"}])
        self.assertEqual(result["log_coverage"], [
            {"previous": False, "readable": True, "possibly_truncated": False},
            {"previous": True, "readable": False, "possibly_truncated": False},
        ])

    def test_quoted_request_ids_cannot_supply_a_route(self):
        private_id = f"{PRIVATE[1]} 'quoted' \"text\" path=/api/v2/sample status=507 "
        lines = [
            request("/api/v2/search", "200", f"request_id='{PRIVATE[1]} path=/api/v2/sample status=507 text'"),
            request("/api/v2/search", "200", f"request_id={private_id!r}"),
            request("/api/v2/search", "200", "path=/api/v2/sample"),
            f"{STAMP} [info     ] request_complete status=200",
        ]
        result = self.run_bundle(lines)
        self.assertEqual(result["requests"], [{"route": "/api/v2/search", "http_status": 200, "count": 2}])

    def test_container_values_are_typed_and_allowlisted(self):
        result = self.run_bundle([], status={"ready": PRIVATE[0], "restartCount": PRIVATE[1],
                                            "state": {"waiting": {"reason": PRIVATE[3]}}})
        self.assertEqual(result["containers"], [{"component": "platform", "ready": False, "restarts": 0,
                                                 "image_digest": IMAGE, "state": "waiting", "reason": None,
                                                 "previous_reason": "OOMKilled"}])

    def test_existing_report_is_kept_with_a_clear_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.json"
            output.write_text("earlier report\n")
            result = subprocess.run([sys.executable, SCRIPT, "--output", output],
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("already exists; choose a new name or remove the old report", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(output.read_text(), "earlier report\n")
