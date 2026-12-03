"""site-install: licence kind and cluster checks, API egress lines, cluster identity.

python3 -m unittest discover -s k8s/tests
"""

import importlib.machinery
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "site-install"
UID = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"


def load_script():
    loader = importlib.machinery.SourceFileLoader("site_install", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    with mock.patch.object(sys, "dont_write_bytecode", True):
        loader.exec_module(module)
    return module


si = load_script()


def site(cluster_bound, licence=None, replace=False):
    """A Site past preflight, without a chart or a cluster."""
    s = object.__new__(si.Site)
    s.args = SimpleNamespace(context="ctx", namespace="cheese", license=licence, replace_license=replace)
    s.cluster_bound, s.license, s.key = cluster_bound, "cheese-offline-license", "license.json"
    s.get = mock.Mock(return_value=None)          # no Secret yet
    s.kube = mock.Mock(return_value=UID + "\n")   # kubectl get namespace kube-system
    return s


class RestartForLicenceTest(unittest.TestCase):
    """The API is restarted for a licence it has not read, and not otherwise."""

    WRITTEN = "2026-12-02T18:12:16Z"

    def restarted(self, pod_created, stored=False):
        s = site(False, licence=Path("license.json"))
        s.get = mock.Mock(return_value={"metadata": {"managedFields": [{"time": self.WRITTEN}]}})
        s.pods = mock.Mock(return_value=[{"metadata": {"creationTimestamp": t}} for t in pod_created])
        s.kube = mock.Mock()
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            s.restart_for_license(stored)
        return any(call.args[:2] == ("rollout", "restart") for call in s.kube.call_args_list)

    def test_first_install_repeated_does_not_restart(self):
        # Secret and pod were made in the same second by the first deploy.
        self.assertFalse(self.restarted([self.WRITTEN]))

    def test_a_pod_older_than_the_stored_licence_is_restarted(self):
        self.assertTrue(self.restarted(["2026-12-02T18:00:00Z"]))  # an interrupted renewal

    def test_a_pod_newer_than_the_licence_is_left_alone(self):
        self.assertFalse(self.restarted(["2026-12-02T18:30:00Z"]))

    def test_a_licence_stored_by_this_run_restarts_the_pod_it_found(self):
        self.assertTrue(self.restarted([self.WRITTEN], stored=True))

    def test_a_first_install_has_no_pod_to_restart(self):
        self.assertFalse(self.restarted([], stored=True))

    def test_without_a_licence_argument_nothing_is_restarted(self):
        s = site(False)
        s.pods, s.kube = mock.Mock(return_value=[{"metadata": {"creationTimestamp": "2026-01-01T00:00:00Z"}}]), mock.Mock()
        s.restart_for_license(False)
        s.kube.assert_not_called()


class DeployHistoryTest(unittest.TestCase):
    """A release left pending stops the deploy; the listing works on Helm 3 and 4."""

    def test_a_pending_release_is_refused_without_the_all_flag(self):
        s = site(True)
        s.helm, s.preflight = ["helm"], mock.Mock()
        s.run = mock.Mock(return_value=json.dumps([{"revision": "2", "status": "pending-upgrade"}]))
        with self.assertRaisesRegex(si.Failed, "pending-upgrade"):
            s.deploy()
        command = s.run.call_args.args[0]
        self.assertNotIn("--all", command)   # Helm 4.3 has no --all
        self.assertIn("--pending", command)  # not listed by default in Helm 3


def pending(message="0/1 nodes are available: 1 Insufficient memory.", reason="Unschedulable"):
    return {"metadata": {"uid": "u1", "name": "cheese-platform-0"},
            "status": {"phase": "Pending", "conditions": [
                {"type": "PodScheduled", "status": "False", "reason": reason, "message": message}]}}


class UnschedulableTest(unittest.TestCase):
    """A pod no node can take ends the rollout with the scheduler's message, not the timeout."""

    def upgrade(self, polls, seconds_per_poll=5):
        """Run upgrade() against one pod list per poll; Helm waits until it is interrupted."""
        s = site(True)
        s.helm, s.kubectl, s.chart = ["helm"], ["kubectl"], ["cheese", "chart.tgz"]
        s.args.timeout = "2h"
        polls = iter(polls)
        s.pods = mock.Mock(side_effect=lambda: next(polls))
        helm = mock.Mock(returncode=None)
        helm.poll.side_effect = lambda: helm.returncode

        def interrupt(_):
            helm.returncode, helm.seen = 1, s.pods.call_count - 1  # less the listing before Helm starts
        helm.send_signal.side_effect = interrupt
        clock = [0]
        err = io.StringIO()
        with mock.patch.object(si.subprocess, "Popen", return_value=helm), \
                mock.patch.object(si.subprocess, "run") as logs, \
                mock.patch.object(si.time, "sleep", side_effect=lambda _: clock.__setitem__(0, clock[0] + seconds_per_poll)), \
                mock.patch.object(si.time, "monotonic", side_effect=lambda: clock[0]), redirect_stderr(err):
            try:
                s.upgrade()
            except StopIteration:  # the poll list ran out: the rollout was still being waited for
                return None, helm, err.getvalue()
            except si.Failed as error:
                logs.assert_called_once()
                return str(error), helm, err.getvalue()
        raise AssertionError("upgrade returned")

    def test_an_unschedulable_pod_ends_the_rollout_with_the_schedulers_message(self):
        error, helm, shown = self.upgrade([[]] + [[pending()]] * 20)
        self.assertEqual(error, "helm upgrade did not finish: cheese-platform-0 cannot be scheduled: "
                                "0/1 nodes are available: 1 Insufficient memory. Fix the cause and repeat the command")
        helm.send_signal.assert_called_once_with(si.signal.SIGINT)
        self.assertEqual(helm.seen, 13)  # first seen at the first poll, 60 s later at the 13th
        self.assertIn("cheese-platform-0: Unschedulable", shown)

    def test_a_pod_that_is_placed_within_the_minute_is_waited_for(self):
        running = {"metadata": {"uid": "u1", "name": "cheese-platform-0"}, "status": {"phase": "Running"}}
        error, helm, _ = self.upgrade([[pending()]] * 11 + [[running]] * 20)
        self.assertIsNone(error)
        helm.send_signal.assert_not_called()

    def test_the_minute_starts_again_after_the_pod_was_placed(self):
        placed = pending(reason=None)
        error, helm, _ = self.upgrade([[pending()]] * 11 + [[placed]] + [[pending()]] * 11)
        self.assertIsNone(error)
        helm.send_signal.assert_not_called()

    def test_pending_for_another_reason_is_not_unschedulable(self):
        self.assertIsNone(si.unschedulable(pending(reason="SchedulingGated")))
        self.assertIsNone(si.unschedulable({"metadata": {}, "status": {"phase": "Pending"}}))
        self.assertEqual(si.unschedulable(pending(message="")), "no node fits")


class LicenceFileTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def file(self, content):
        path = self.dir / "license.json"
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        return path

    def cluster(self, uid=UID):
        return self.file({"schema": 3, "cluster_uid": uid, "product_name": "cheese", "signature": "x"})

    def machine(self):
        return self.file({"ID": "abc", "signature": "x"})

    def test_cluster_licence_on_a_cluster_bound_site_is_stored(self):
        s = site(True, self.cluster())
        self.assertTrue(callable(s.check_license()))
        s.kube.assert_called_with("get", "namespace", "kube-system", "-o", "jsonpath={.metadata.uid}")

    def test_cluster_licence_needs_cluster_bound(self):
        with self.assertRaisesRegex(si.Failed, "is a cluster licence: set platform.licence.clusterBound"):
            site(False, self.cluster()).check_license()

    def test_cluster_licence_for_another_cluster_is_refused(self):
        other = "00000000-0000-4000-8000-000000000001"
        with self.assertRaisesRegex(si.Failed, f"is for cluster {other}; this cluster is {UID}"):
            site(True, self.cluster(other)).check_license()

    def test_machine_licence_on_a_cluster_bound_site_is_refused(self):
        with self.assertRaisesRegex(si.Failed, "is a one-node licence"):
            site(True, self.machine()).check_license()

    def test_machine_licence_on_a_node_bound_site_is_stored(self):
        s = site(False, self.machine())
        self.assertTrue(callable(s.check_license()))
        s.kube.assert_not_called()

    def test_other_files_are_refused(self):
        for content in ("not json", "[1, 2]", {"signature": "x"}, {"ID": "abc"}, "\udcff"):
            with self.subTest(content=content):
                path = self.dir / "license.json"
                path.write_bytes(b"\xff\xfe" if content == "\udcff" else
                                 (content if isinstance(content, str) else json.dumps(content)).encode())
                with self.assertRaisesRegex(si.Failed, "is not the licence file"):
                    site(True, path).check_license()


def fake_api(service_ips=("10.96.0.1",), endpoints=("172.18.0.2",), service_port=443, endpoint_port=6443):
    service = {"spec": {"clusterIP": service_ips[0], "clusterIPs": list(service_ips),
                        "ports": [{"port": service_port}]}}
    slices = {"items": [{"endpoints": [{"addresses": [a]} for a in endpoints],
                         "ports": [{"port": endpoint_port}]}]}

    def run(command, stdin=None, private=False):
        assert command[:5] == ["kubectl", "--context", "ctx", "-n", "default"], command
        return json.dumps(service if "service" in command else slices)
    return run


class ApiEgressTest(unittest.TestCase):
    def test_lists_the_service_and_the_api_server_addresses(self):
        s = site(True)
        s.run = fake_api()
        text = s.api_egress()
        self.assertIn("      - ipBlock: {cidr: 10.96.0.1/32}\n      - ipBlock: {cidr: 172.18.0.2/32}", text)
        self.assertNotIn("egressPorts", text)  # the chart's default ports cover 443 and 6443

    def test_other_ports_and_ipv6(self):
        s = site(True)
        s.run = fake_api(service_ips=("10.96.0.1", "fd00::1"), endpoints=("172.18.0.2", "172.18.0.2"),
                         endpoint_port=8443)
        text = s.api_egress()
        self.assertIn("{cidr: fd00::1/128}", text)
        self.assertEqual(text.count("172.18.0.2/32"), 1)
        self.assertIn("    egressPorts: [443, 8443]", text)

    def test_unreadable_api_addresses_point_to_the_guide(self):
        s = site(True)
        s.run = mock.Mock(side_effect=si.Failed("kubectl: forbidden"))
        self.assertIn("Could not read the Kubernetes API addresses (kubectl: forbidden)", s.api_egress())


class IdentityTest(unittest.TestCase):
    def test_cluster_identity_prints_the_cluster_id_and_starts_no_job(self):
        s = site(True)
        s.version, s.pins = "2026.12.0", {"releases/vast-2026-h2/2026-h2.3": "/data/x"}
        s.run = fake_api()
        s.job = mock.Mock()

        def preflight(extra=()):
            self.assertEqual(list(extra), ["--set", si.PLACEHOLDER_EGRESS])
        s.preflight = preflight
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            s.identity()
        self.assertEqual(out.getvalue(), f"CHEESE 2026.12.0 licence request\ncluster: {UID}\n"
                                         "libraries: vast-2026-h2=2026-h2.3\n")
        self.assertIn("{cidr: 172.18.0.2/32}", err.getvalue())  # for the site admin, not the request
        s.job.assert_not_called()


if __name__ == "__main__":
    unittest.main()
