"""Tests for the offline CHEESE V2 path: producer, verification, network fetch,
install, start/status/stop and update. Docker is replaced by tests/v2/fake_docker.py,
so nothing here starts a container; one test renders the compose file with the
real `docker compose config` when Docker is available.

    python3 -m unittest discover -s tests/v2 -v
"""

import base64
import functools
import gzip
import hashlib
import http.server
import json
import os
import shutil
import io
import runpy
from types import SimpleNamespace
import socket
import stat
import subprocess
import tarfile
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PRODUCER = REPO / "v2" / "build-offline-bundle"
CHEESE = REPO / "scripts" / "cheese"
BACKEND_ID = "sha256:" + "b" * 64
UI_ID = "sha256:" + "c" * 64
REAL_DOCKER = shutil.which("docker")


def ed25519_public_key_b64(directory: Path) -> str:
    private = directory / "release.key"
    subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", private], check=True)
    der = subprocess.run(
        ["openssl", "pkey", "-in", private, "-pubout", "-outform", "DER"],
        check=True,
        capture_output=True,
    ).stdout
    return base64.b64encode(der).decode()


class _Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        ok = self.path in ("/health", "/health/live", "/health/ready")
        if self.path == "/health/ready" and not self.server.search_ready:
            self.send_response(503)
        else:
            self.send_response(200 if ok else 404)
        self.end_headers()
        self.wfile.write(b'{"status":"ready"}' if ok else b"")

    def log_message(self, *args):
        pass


class _Files(http.server.SimpleHTTPRequestHandler):
    """A producer's download server: one directory, every request recorded."""

    def do_GET(self):  # noqa: N802
        self.server.requested.append(self.path)
        if self.path in self.server.corrupt:
            body = b"not the published file"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, *args):
        pass


class OfflineBundleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cheese-v2-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        bin_dir = self.tmp / "fakebin"
        bin_dir.mkdir()
        shim = bin_dir / "docker"
        shim.write_text(f"#!/bin/sh\nexec python3 {REPO / 'tests/v2/fake_docker.py'} \"$@\"\n")
        shim.chmod(0o755)
        self.state = self.tmp / "docker-state.json"
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_DOCKER_STATE": str(self.state),
            "LC_ALL": "C",
        }
        self.docker_state(
            images={"dmc/backend:test": BACKEND_ID, "dmc/ui:test": UI_ID},
            projects={},
            preflight_exit=0,
            unhealthy_images=[],
        )
        self.key = ed25519_public_key_b64(self.tmp)
        self.prefix = self.home / ".local/share/cheese-v2"

    # ── helpers ──────────────────────────────────────────────────────────────

    def docker_state(self, **updates):
        state = json.loads(self.state.read_text()) if self.state.exists() else {}
        state.update(updates)
        self.state.write_text(json.dumps(state))
        return state

    def docker_calls(self):
        path = self.tmp / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def run_cmd(self, *args, check=True, env=None):
        result = subprocess.run(
            [str(a) for a in args],
            env={**self.env, **(env or {})},
            capture_output=True,
            text=True,
            timeout=120,
        )
        if check and result.returncode != 0:
            self.fail(f"{args} failed ({result.returncode}):\n{result.stdout}\n{result.stderr}")
        return result

    def payload(self, name="payload", releases=None, key=None, models=b"model-v1"):
        root = self.tmp / name
        for db, rel in (releases or {"mcule-aa-in-stock": "r2026-11-01"}).items():
            release = root / "releases" / db / rel
            release.mkdir(parents=True)
            data = os.urandom(1024)
            (release / "data.bin").write_bytes(data)
            # Like real manifests, commit to the content of every release file.
            manifest = {"database_id": db, "release_id": rel, "files": {"data.bin": hashlib.sha256(data).hexdigest()}}
            (release / "manifest.json").write_text(json.dumps(manifest))
            (release / "manifest.sig").write_bytes(b"\x01" * 64)
        (root / "models" / "shapesim").mkdir(parents=True)
        (root / "models" / "shapesim" / "weights.bin").write_bytes(models)
        (root / "models" / "manifest.json").write_text(json.dumps({"schema_version": 1, "files": {}, "m": models.decode()}))
        (root / "release-public-key.txt").write_text((key or self.key) + "\n")
        return root

    def build(self, payload, name="bundle", epoch=1_800_000_000, extra=(), check=True, ui_image="dmc/ui:test"):
        output = self.tmp / name
        result = self.run_cmd(
            PRODUCER,
            "--backend-image", "dmc/backend:test",
            "--ui-image", ui_image,
            "--payload", payload,
            "--output", output,
            *extra,
            check=check,
            env={"SOURCE_DATE_EPOCH": str(epoch)},
        )
        if not check:
            return result
        digest = result.stdout.strip().splitlines()[-1].split("=", 1)[1]
        return output, digest

    def install(self, bundle, digest, *extra, check=True):
        return self.run_cmd(bundle / "install.sh", "--trusted-digest", digest, *extra, check=check)

    def cheese(self, *args, check=True):
        # The installed CLI, through the classic dispatcher.
        return self.run_cmd(self.prefix / "bin/cheese", "v2", *args, check=check)

    def health_servers(self, *, search_ready=True):
        ports = []
        for _ in range(2):
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Health)
            server.search_ready = search_ready
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            ports.append(server.server_address[1])
        (self.prefix / "config/v2.conf").write_text(
            f"CHEESE_V2_BIND=127.0.0.1\nCHEESE_V2_UI_PORT={ports[0]}\nCHEESE_V2_API_PORT={ports[1]}\n"
        )
        return ports

    def serve(self, root):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Files, directory=str(root)))
        server.requested, server.corrupt = [], set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_address[1]}"

    def project(self):
        return dict(
            line.split("=", 1) for line in (self.prefix / "state/installed.env").read_text().splitlines()
        )["PROJECT"]

    # ── producer ─────────────────────────────────────────────────────────────

    def test_producer_writes_complete_checksummed_bundle(self):
        bundle, digest = self.build(self.payload(), extra=("--bundle-version", "pilot-1"))
        self.assertRegex(digest, r"^sha256:[0-9a-f]{64}$")
        self.assertEqual((self.tmp / "bundle.digest").read_text().strip(), f"BUNDLE_DIGEST={digest}")
        sums = (bundle / "SHA256SUMS").read_text().splitlines()
        listed = {line[66:] for line in sums}
        present = {str(p.relative_to(bundle)) for p in bundle.rglob("*") if p.is_file()} - {"SHA256SUMS"}
        self.assertEqual(listed, present)
        self.assertEqual(sums, sorted(sums, key=lambda line: line[66:]))
        for required in (
            "install.sh", "bundle.env", "bundle.json", "releases.tsv", "images/images.tar",
            "cli/scripts/cheese", "cli/scripts/cheese-v2", "cli/v2/compose.yaml",
            "cli/v2/edge-forward.py", "cli/v2/verify-releases.py", "cli/install/cheese-env.sh",
            "payload/release-public-key.txt", "payload/models/manifest.json",
            "payload/releases/mcule-aa-in-stock/r2026-11-01/manifest.sig",
        ):
            self.assertIn(required, listed)
        meta = json.loads((bundle / "bundle.json").read_text())
        self.assertEqual(meta["images"]["backend"]["image_id"], BACKEND_ID)
        # A locally built UI image has no registry digest or revision label.
        self.assertEqual(meta["images"]["ui"], {"source_ref": "dmc/ui:test", "image_id": UI_ID, "digest": None, "revision": None})
        self.assertEqual(meta["releases"][0]["release_id"], "r2026-11-01")
        self.assertEqual(meta["bundle_version"], "pilot-1")
        self.assertEqual(meta["created_utc"], "2027-01-15T08:00:00Z")
        self.assertTrue(os.access(bundle / "install.sh", os.X_OK))
        self.assertFalse((self.tmp / "bundle.partial").exists())

    def test_customer_bundle_signature_and_mount_contract(self):
        payload = self.payload()
        missing = self.build(payload, extra=("--customer-licensed",), check=False)
        self.assertIn("models/manifest.sig", missing.stderr)
        manifests = list(payload.rglob("manifest.json"))
        for manifest in manifests:
            self.run_cmd("openssl", "pkeyutl", "-sign", "-inkey", self.tmp / "release.key",
                         "-rawin", "-in", manifest, "-out", manifest.with_suffix(".sig"))
        verifier = [os.sys.executable, "-I", REPO / "v2/verify-releases.py", *manifests]
        self.run_cmd(*verifier, env={"RELEASE_PUBLIC_KEY_B64": self.key})
        bundle, digest = self.build(payload, extra=("--customer-licensed",))
        self.assertIn("required for customer", self.install(bundle, digest, "--skip-preflight", check=False).stderr)
        self.install(bundle, digest)
        checks = [call for call in self.docker_calls() if call[0] == "run"]
        self.assertIn("/payload/models/manifest.json", checks[-1])
        (payload / "models/manifest.json").write_text("changed")
        self.assertNotEqual(self.run_cmd(*verifier, env={"RELEASE_PUBLIC_KEY_B64": self.key}, check=False).returncode, 0)
        host_id = self.tmp / "fixture-host-id"
        host_id.write_text("test-only-host-id")
        with (self.prefix / "config/v2.conf").open("a") as conf:
            conf.write(f"CHEESE_V2_MACHINE_ID_FILE={host_id}\n")
        self.cheese("status")
        cli = self.prefix / "current/cli/v2"
        rendered = subprocess.check_output([
            REAL_DOCKER, "compose", "-f", cli / "compose.yaml", "-f", cli / "compose.customer.yaml",
            "--env-file", self.prefix / "state/runtime.env", "config", "--format", "json",
        ])
        services = json.loads(rendered)["services"]
        for name, service in services.items():
            mounts = {v["target"]: v for v in service.get("volumes", [])}
            if name == "backend":
                for target, source in {"/licenses": self.prefix / "config/licenses", "/etc/machine-id": host_id}.items():
                    self.assertEqual(mounts[target]["source"], str(source))
                    self.assertTrue(mounts[target]["read_only"])
            else:
                self.assertNotIn("/licenses", mounts)
                self.assertNotIn("/etc/machine-id", mounts)

    def test_customer_legacy_media_verifies_data_and_limits_engine_mounts(self):
        indexes = self.tmp / "index volume"
        root = indexes / "zinc15"
        for name in ("smiles_clusters", "clusters", "centroid_index"):
            (root / name).mkdir(parents=True)
        for name in ("numlines.txt", "espsim_cluster_sizes.txt", "shapesim_cluster_sizes.txt", "tanimoto_cluster_sizes.txt"):
            (root / name).write_text("1\n")
        smiles = root / "smiles_clusters" / "sample.txt.gz"
        with gzip.open(smiles, "wt") as file:
            file.write("CCO\tTEST-1\n")
        (indexes / "unselected").mkdir()
        profile = self.tmp / "site.tsv"
        profile.write_text("legacy_clustered\tZINC15\tzinc15\n")
        media = self.tmp / "legacy"
        ref = "registry.test/cheese-database@sha256:" + "d" * 64
        self.docker_state(registry={ref: {"id": "sha256:" + "e" * 64}})
        result = self.run_cmd(REPO / "v2/build-legacy-media", "--image", ref, "--indexes", indexes,
                              "--output", media, "--library-profile", profile)
        self.assertEqual((media / "libraries.tsv").read_text(), "ZINC15\tzinc15\n")
        self.assertIn('ZINC15: "\\t"', (media / "engine.yaml").read_text())
        legacy_digest = result.stdout.strip().split("=")[-1]
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        license_file = self.tmp / "fixture-license.json"
        license_file.write_text('{"fixture":true}')
        enable = ("legacy-enable", "--bundle", media, "--indexes", indexes, "--license", license_file,
                  "--trusted-digest", legacy_digest)
        self.cheese(*enable)
        self.cheese("status")
        settings = dict(line.split("=", 1) for line in (self.prefix / "config/legacy.env").read_text().splitlines())
        cli = self.prefix / "current/cli/v2"
        rendered = subprocess.check_output([
            REAL_DOCKER, "compose", "-f", cli / "compose.yaml", "-f", cli / "compose.legacy-local.yaml",
            "-f", Path(settings["MEDIA"]) / "mounts.yaml", "--env-file", self.prefix / "state/runtime.env",
            "config", "--format", "json",
        ])
        config = json.loads(rendered)
        db = config["services"]["legacy-db"]
        self.assertEqual(db["user"], "10001:10001")
        self.assertEqual(set(db["networks"]), {"legacy"})
        self.assertTrue(config["networks"]["legacy"]["internal"])
        self.assertNotIn("ports", db)
        self.assertEqual({v["target"] for v in db["volumes"]}, {"/indexes/zinc15", "/engine.yaml", "/site-license.json"})
        self.assertTrue(all(v["read_only"] for v in db["volumes"]))
        self.assertNotIn("legacy", config["services"]["backend"]["networks"])
        # Private-source control media pin the exact S3 versions. Transfer the
        # fixture once to a fresh volume, then verify the independent receipt offline.
        assets = {str(f.relative_to(indexes)): f.read_bytes() for f in root.rglob("*") if f.is_file()}
        assets["zinc15/centroid_index/espsim.faiss"] = b"fixture center"
        assets["zinc15/clusters/group.faiss"] = b"fixture cluster"
        names = {path: {"Key": path, "VersionId": "null", "ETag": '"abc"', "Size": len(data), "IsLatest": True}
                 for path, data in assets.items()}
        class FixtureS3:
            def get_bucket_versioning(_, **kwargs):
                return {"Status": "Enabled"}
            def get_paginator(_, op):
                return SimpleNamespace(paginate=lambda **kwargs: [{"Versions": list(names.values())}])
            def get_object(_, Key, VersionId, IfMatch, **kwargs):
                self.assertEqual((VersionId, IfMatch), ("null", '"abc"'))
                return {"VersionId": VersionId, "ETag": IfMatch, "ContentLength": len(assets[Key]), "Body": io.BytesIO(assets[Key])}
        gzip_key = "zinc15/smiles_clusters/sample.txt.gz"
        assets[gzip_key] = gzip.compress(b"CCO\tTEST-1\n" + os.urandom(256))
        names[gzip_key]["Size"] = len(assets[gzip_key])
        bridge = runpy.run_path(REPO / "v2/legacy-s3")
        remote = self.tmp / "versioned-source"
        bridge["inventory"](SimpleNamespace(bucket="fixture", library_profile=profile, output=remote, jobs=1), FixtureS3())
        sourced_media = self.tmp / "source-control"
        source_build = self.run_cmd(REPO / "v2/build-legacy-media", "--image", ref, "--s3-inventory", remote,
                                    "--output", sourced_media, "--library-profile", profile)
        sourced_digest = source_build.stdout.strip().split("=")[-1]
        volume = self.tmp / "site volume"
        bridge["export"](SimpleNamespace(media=sourced_media, trusted_digest=sourced_digest, output=volume, jobs=1), FixtureS3())
        receipt = next(volume.glob("indexes-*.sha256"))
        receipt_digest = hashlib.sha256(receipt.read_bytes()).hexdigest()
        site_args = ("legacy-enable", "--bundle", sourced_media, "--indexes", volume, "--license", license_file,
                     "--trusted-digest", sourced_digest, "--index-receipt", receipt, "--index-digest")
        self.assertIn("receipt digest", self.cheese(*site_args, "0" * 64, check=False).stderr)
        self.cheese(*site_args, receipt_digest)
        self.cheese("legacy-disable")
        self.assertFalse((self.prefix / "config/legacy.env").exists())
        (root / "numlines.txt").write_text("2\n")
        self.assertIn("index checksum verification failed", self.cheese(*enable, check=False).stderr)
        self.assertFalse((self.prefix / "config/legacy.env").exists())

    def test_site_profile_selects_only_requested_v2_releases(self):
        profile = self.tmp / "site profile.tsv"
        profile.write_text("in_stock\tMCULE-IN-STOCK\tmcule-in-stock\nlegacy_clustered\tZINC15\tzinc15\n")
        payload = self.payload(releases={"mcule-in-stock": "r1", "extra": "r2", "zinc15": "r3"})
        bundle, digest = self.build(payload, extra=("--library-profile", profile))
        self.assertEqual([p.name for p in (bundle / "payload/releases").iterdir()], ["mcule-in-stock"])
        self.assertEqual([row["database_id"] for row in json.loads((bundle / "bundle.json").read_text())["releases"]], ["mcule-in-stock"])
        self.install(bundle, digest)

    def test_site_profile_fails_on_missing_duplicate_and_unsafe_ids(self):
        profile = self.tmp / "site.tsv"
        payload = self.payload()
        for rows, reason in [
            ("synthon\tONEPOT-SYNTHON\tonepot-core-2-lite", "V2 releases missing from payload"),
            ("synthon\tONEPOT-SYNTHON\t../onepot", "invalid database identifier"),
            ("in_stock\tMCULE-AA-IN-STOCK\tmcule-aa-in-stock\nin_stock\tMCULE-AA-IN-STOCK\tmcule-aa", "duplicate library"),
        ]:
            with self.subTest(rows=rows):
                profile.write_text(rows + "\n")
                result = self.build(payload, extra=("--library-profile", profile), check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertFalse((self.tmp / "bundle").exists())

    def test_shipped_profile_downloads_only_seven_legacy_prefixes(self):
        aws = self.tmp / "fakebin/aws"
        # Every call must name the profile explicitly: AWS_PROFILE in the environment
        # does not make the CLI assume the pull role.
        aws.write_text(
            "#!/bin/sh\n[ \"$1 $2\" = '--profile onprem' ] || { echo \"aws called without --profile onprem: $*\" >&2; exit 2; }\n"
            "shift 2\nif [ \"$1 $2\" = 's3 sync' ]; then echo \"$3\" >> \"$HOME/prefixes\"; fi\n"
        )
        aws.chmod(0o755)
        env = {"CHEESE_AWS_ACCESS_KEY_ID": "fixture", "CHEESE_AWS_SECRET_ACCESS_KEY": "fixture", "CHEESE_AWS_RUNNER": "host"}
        profile = REPO / "config/cheese-dev-libraries.tsv"
        command = (REPO / "scripts/download-dbs", "--dest", self.tmp / "legacy", "--library-profile", profile, "--dry-run")
        self.run_cmd(*command, env=env)
        folders = {prefix.rstrip("/").rsplit("/", 1)[-1] for prefix in (self.home / "prefixes").read_text().splitlines()}
        self.assertEqual(folders, {
            "chemspace_5B_Beyond_Rule_of_5", "chemspace_5B_Rule_of_5", "enamine_new",
            "mcule_purchasable_full_260509_canonical_clustered", "Synple-4B", "xtalpi-09-03-2026", "zinc15",
        })
        failed = self.run_cmd(*command, "--all", env=env, check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("mutually exclusive", failed.stderr)

    def test_producer_pulls_ui_image_by_digest_and_records_its_revision(self):
        ecr = "815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/cheese/cheese-search-ui"
        ref = f"{ecr}@sha256:{'d' * 64}"
        revision = "e" * 40
        pulled_id = "sha256:" + "f" * 64
        self.docker_state(registry={ref: {"id": pulled_id, "labels": {"org.opencontainers.image.revision": revision}}})
        bundle, digest = self.build(self.payload(), ui_image=ref)
        self.assertIn(["pull", "--quiet", ref], self.docker_calls())
        meta = json.loads((bundle / "bundle.json").read_text())
        self.assertEqual(
            meta["images"]["ui"],
            {"source_ref": ref, "image_id": pulled_id, "digest": "sha256:" + "d" * 64, "revision": revision},
        )
        self.assertIn(f"UI_IMAGE_ID={pulled_id}", (bundle / "bundle.env").read_text())
        # The pulled image installs like a local one.
        self.install(bundle, digest)

        # A tag is not a pin: only digest refs are pulled.
        result = self.build(self.payload("p2"), "b2", ui_image=f"{ecr}:v2-dev", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not present locally", result.stderr)

    def test_producer_includes_sdk_wheelhouse(self):
        wheelhouse = self.tmp / "wheelhouse"
        wheelhouse.mkdir()
        (wheelhouse / "pkg-1.0-py3-none-any.whl").write_bytes(b"wheel")
        (wheelhouse / "requirements.lock").write_text("pkg==1.0\n")
        subprocess.run("sha256sum ./*.whl > SHA256SUMS", shell=True, cwd=wheelhouse, check=True)
        bundle, _ = self.build(self.payload(), extra=("--sdk-wheelhouse", wheelhouse))
        self.assertTrue((bundle / "sdk/wheelhouse/requirements.lock").is_file())
        self.assertIn("SDK_INCLUDED=true", (bundle / "bundle.env").read_text())

    def test_producer_rejects_bad_payloads(self):
        unsigned = self.payload("unsigned")
        next(unsigned.glob("releases/*/*/manifest.sig")).unlink()
        self.assertIn("manifest.sig", self.build(unsigned, "b1", check=False).stderr)

        two_keys = self.payload("two-keys")
        (two_keys / "release-public-key.txt").write_text(f"{self.key}\n{self.key}\n")
        self.assertIn("exactly one key", self.build(two_keys, "b2", check=False).stderr)

        not_ed25519 = self.payload("rsa", key=base64.b64encode(b"x" * 44).decode())
        self.assertIn("Ed25519", self.build(not_ed25519, "b3", check=False).stderr)

        two_releases = self.payload("two-rel")
        (two_releases / "releases/mcule-aa-in-stock/r2").mkdir()
        self.assertIn("exactly one release", self.build(two_releases, "b4", check=False).stderr)

        self.docker_state(images={"dmc/ui:test": UI_ID})
        self.assertIn("not present locally", self.build(self.payload("ok"), "b5", check=False).stderr)
        for name in ("b1", "b2", "b3", "b4", "b5"):
            self.assertFalse((self.tmp / name).exists())

    def test_producer_refuses_existing_output(self):
        (self.tmp / "bundle").mkdir()
        self.assertIn("already exists", self.build(self.payload(), check=False).stderr)

    # ── verification / trust ────────────────────────────────────────────────

    def test_verify_requires_and_checks_the_trusted_digest(self):
        bundle, digest = self.build(self.payload())
        cli = bundle / "cli/scripts/cheese-v2"
        self.run_cmd(cli, "verify", "--bundle", bundle, "--trusted-digest", digest)
        missing = self.run_cmd(cli, "verify", "--bundle", bundle, check=False)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("--trusted-digest", missing.stderr)
        wrong = self.run_cmd(cli, "verify", "--bundle", bundle, "--trusted-digest", "sha256:" + "0" * 64, check=False)
        self.assertNotEqual(wrong.returncode, 0)
        self.assertIn("does not match the trusted digest", wrong.stderr)
        untrusted = self.run_cmd(cli, "verify", "--bundle", bundle, "--allow-untrusted")
        self.assertIn("AUTHENTICITY IS NOT", untrusted.stderr)

    def test_verify_detects_tampering(self):
        bundle, digest = self.build(self.payload())
        cli = bundle / "cli/scripts/cheese-v2"
        target = next(bundle.glob("payload/releases/*/*/data.bin"))
        original = target.read_bytes()
        target.write_bytes(b"tampered" + original[8:])
        result = self.run_cmd(cli, "verify", "--bundle", bundle, "--trusted-digest", digest, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum verification FAILED", result.stderr)
        target.write_bytes(original)

        (bundle / "payload/extra.txt").write_text("smuggled")
        result = self.run_cmd(cli, "verify", "--bundle", bundle, "--trusted-digest", digest, check=False)
        self.assertIn("not covered by SHA256SUMS", result.stderr)
        (bundle / "payload/extra.txt").unlink()

        (bundle / "payload/link").symlink_to("/etc/passwd")
        result = self.run_cmd(cli, "verify", "--bundle", bundle, "--trusted-digest", digest, check=False)
        self.assertIn("symlinks or special files", result.stderr)
        (bundle / "payload/link").unlink()

        sums = bundle / "SHA256SUMS"
        sums.write_text(sums.read_text() + f"{'0' * 64}  ../outside\n")
        result = self.run_cmd(cli, "verify", "--bundle", bundle, "--allow-untrusted", check=False)
        self.assertIn("unsafe or malformed", result.stderr)

    # ── fetch ────────────────────────────────────────────────────────────────

    def test_fetch_downloads_a_bundle_that_verifies_and_installs(self):
        bundle, digest = self.build(self.payload())
        cli = bundle / "cli/scripts/cheese-v2"
        _, url = self.serve(self.tmp)
        fetched = self.tmp / "downloads/fetched"
        out = self.run_cmd(cli, "fetch", "--from", f"{url}/bundle/", "--output", fetched, "--trusted-digest", digest)
        self.assertIn("matches the trusted digest", out.stdout)
        self.assertIn(f"cheese v2 update --bundle {fetched} --trusted-digest {digest}", out.stdout)
        self.assertFalse(Path(f"{fetched}.partial").exists())
        self.assertEqual((fetched / "SHA256SUMS").read_bytes(), (bundle / "SHA256SUMS").read_bytes())
        self.assertTrue(os.access(fetched / "install.sh", os.X_OK))
        self.assertTrue(os.access(fetched / "cli/scripts/cheese", os.X_OK))
        self.assertFalse(os.access(fetched / "bundle.env", os.X_OK))
        self.run_cmd(cli, "verify", "--bundle", fetched, "--trusted-digest", digest)
        self.install(fetched, digest)
        self.assertEqual(os.readlink(self.prefix / "current"), f"bundles/{digest[7:19]}")
        again = self.run_cmd(cli, "fetch", "--from", f"{url}/bundle", "--output", fetched, "--trusted-digest", digest, check=False)
        self.assertIn("already exists", again.stderr)

    def test_fetch_takes_nothing_from_a_source_that_is_not_the_trusted_bundle(self):
        bundle, _ = self.build(self.payload())
        server, url = self.serve(self.tmp)
        fetched = self.tmp / "fetched"
        cli = bundle / "cli/scripts/cheese-v2"
        wrong = self.run_cmd(cli, "fetch", "--from", f"{url}/bundle", "--output", fetched, "--trusted-digest", "sha256:" + "0" * 64, check=False)
        self.assertNotEqual(wrong.returncode, 0)
        self.assertIn("nothing was downloaded from it", wrong.stderr)
        self.assertEqual(server.requested, ["/bundle/SHA256SUMS"])
        self.assertFalse(fetched.exists())
        missing = self.run_cmd(cli, "fetch", "--from", f"{url}/bundle", "--output", fetched, check=False)
        self.assertIn("--trusted-digest", missing.stderr)

    def test_fetch_rejects_a_changed_file_and_continues_on_the_next_run(self):
        bundle, digest = self.build(self.payload())
        cli = bundle / "cli/scripts/cheese-v2"
        server, url = self.serve(self.tmp)
        fetched = self.tmp / "fetched"
        data = "/bundle/payload/releases/mcule-aa-in-stock/r2026-11-01/data.bin"
        server.corrupt.add(data)
        command = (cli, "fetch", "--from", f"{url}/bundle", "--output", fetched, "--trusted-digest", digest)
        failed = self.run_cmd(*command, check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("data.bin does not match SHA256SUMS", failed.stderr)
        self.assertIn("run the same command again", failed.stderr)
        self.assertFalse(fetched.exists())
        self.assertFalse(Path(f"{fetched}.partial{data[7:]}").exists())

        # The second run downloads only what is still missing.
        server.corrupt.clear()
        server.requested.clear()
        out = self.run_cmd(*command).stdout
        self.assertEqual(sorted(server.requested), ["/bundle/SHA256SUMS", data])
        self.assertIn("kept     install.sh", out)
        self.run_cmd(cli, "verify", "--bundle", fetched, "--trusted-digest", digest)

    def test_fetch_reuses_the_releases_already_installed(self):
        (b1, d1), (b2, d2) = self.build_consistent_update()
        self.install(b1, d1)
        server, url = self.serve(self.tmp)
        fetched = self.tmp / "fetched"
        out = self.cheese("fetch", "--from", f"{url}/bundle2", "--output", fetched, "--trusted-digest", d2).stdout
        installed = "payload/releases/mcule-aa-in-stock/r2026-11-01/data.bin"
        self.assertIn(f"reused   {installed}", out)
        self.assertNotIn(f"/bundle2/{installed}", server.requested)
        self.assertIn("/bundle2/payload/releases/vast-2026-h2/r1/manifest.json", server.requested)
        self.cheese("update", "--bundle", fetched, "--trusted-digest", d2)
        self.assertEqual(os.readlink(self.prefix / "current"), f"bundles/{d2[7:19]}")
        self.assertEqual(list(self.home.rglob("*.partial")), [])

    def test_fetch_reads_other_url_schemes_and_refuses_a_password_in_the_url(self):
        bundle, digest = self.build(self.payload())
        cli = bundle / "cli/scripts/cheese-v2"
        fetched = self.tmp / "fetched"
        self.run_cmd(cli, "fetch", "--from", f"file://{bundle}", "--output", fetched, "--trusted-digest", digest, "--jobs", "1")
        self.run_cmd(cli, "verify", "--bundle", fetched, "--trusted-digest", digest)
        for url, message in (
            ("sftp://operator:secret@files.example.com/bundle", "do not put a password in the URL"),
            ("/srv/bundle", "--from must be"),
        ):
            result = self.run_cmd(cli, "fetch", "--from", url, "--output", self.tmp / "other", "--trusted-digest", digest, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)
        self.assertFalse((self.tmp / "other").exists())
        self.assertFalse(self.prefix.exists())

    # ── install / start / status / stop ──────────────────────────────────────

    def test_install_into_temp_home_then_start_status_stop(self):
        bundle, digest = self.build(self.payload())
        out = self.install(bundle, digest).stdout
        self.assertIn("installed in", out)

        # Layout, scoped tags and an empty secrets file (account-free runtime).
        short = digest[7:19]
        self.assertTrue((self.prefix / "bin/cheese").is_symlink())
        self.assertEqual(os.readlink(self.prefix / "current"), f"bundles/{short}")
        self.assertTrue((self.prefix / "data/releases/mcule-aa-in-stock/r2026-11-01/manifest.sig").is_file())
        secrets = self.prefix / "config/secrets.env"
        self.assertEqual(secrets.read_text(), "")
        self.assertEqual(stat.S_IMODE(secrets.stat().st_mode), 0o600)
        images = json.loads(self.state.read_text())["images"]
        self.assertEqual(images[f"cheese-v2/backend:{short}"], BACKEND_ID)
        self.assertEqual(images[f"cheese-v2/ui:{short}"], UI_ID)

        # The signature pre-check ran in the bundle's backend image, with no network.
        run = next(c for c in self.docker_calls() if c[0] == "run")
        self.assertIn("--network", run)
        self.assertEqual(run[run.index("--network") + 1], "none")
        self.assertIn(BACKEND_ID, run)

        ui_port, api_port = self.health_servers()
        started = self.cheese("start", "--timeout", "20").stdout
        self.assertIn(f"http://127.0.0.1:{ui_port}/", started)
        self.assertIn("readiness: ready", started)

        status = json.loads(self.cheese("status", "--json").stdout)
        self.assertEqual(status["bundle_digest"], digest)
        self.assertEqual(status["services"], {"backend": "running/healthy", "ui": "running/healthy", "edge": "running/healthy"})
        self.assertEqual(status["readiness"], "ready")
        self.assertIn("mcule-aa-in-stock / r2026-11-01", self.cheese("status").stdout)

        env = json.loads(self.state.read_text())["projects"][self.project()]["env"]
        self.assertEqual(
            json.loads(env["CHEESE_V2_LIBRARY_MANIFESTS_JSON"]),
            {"mcule-aa-in-stock": "/data/releases/mcule-aa-in-stock/r2026-11-01/manifest.json"},
        )
        model_sha = env["CHEESE_V2_MODEL_MANIFEST_SHA256"]
        self.assertEqual(env["CHEESE_V2_MODEL_ROOT"], f"/data/models/{model_sha}")
        self.assertTrue((self.prefix / "data/models" / model_sha / "manifest.json").is_file())
        self.assertEqual(env["CHEESE_V2_RELEASE_PUBLIC_KEY_B64"], self.key)

        self.cheese("start", "--timeout", "20")  # idempotent
        self.cheese("stop")
        self.assertFalse(json.loads(self.state.read_text())["projects"][self.project()]["running"])

        # Every compose call is scoped to this install's project; nothing is
        # ever removed beyond `compose down` (no -v, rm, prune or volume ops).
        for call in self.docker_calls():
            if call[0] == "compose" and call[1] != "version":
                self.assertEqual(call[call.index("-p") + 1], self.project())
            self.assertNotIn(call[0], ("rm", "rmi", "system", "volume", "network", "pull", "login"))
            self.assertNotIn("-v", call[1:] if call[0] == "compose" else [])
            self.assertNotIn("--volumes", call)

    def test_data_is_readable_by_the_container_user_under_strict_umask(self):
        bundle, digest = self.build(self.payload())
        self.run_cmd("bash", "-c", 'umask 077 && exec "$0" --trusted-digest "$1"', bundle / "install.sh", digest)
        for path in [self.prefix / "data", *(self.prefix / "data").rglob("*")]:
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode & 0o004, 0o004, f"{path} not world-readable ({oct(mode)})")
            if path.is_dir():
                self.assertEqual(mode & 0o001, 0o001, f"{path} not traversable")
        self.assertEqual(stat.S_IMODE((self.prefix / "config").stat().st_mode), 0o700)

    def test_verify_does_not_create_a_prefix(self):
        bundle, digest = self.build(self.payload())
        self.run_cmd(bundle / "cli/scripts/cheese-v2", "verify", "--bundle", bundle, "--trusted-digest", digest)
        self.assertFalse(self.prefix.exists())

    def test_reinstall_of_same_bundle_is_a_noop(self):
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        before = len(self.docker_calls())
        again = self.install(bundle, digest)
        self.assertIn("already installed", again.stdout)
        self.assertFalse([c for c in self.docker_calls()[before:] if c[0] in ("load", "tag", "run") or c[:2] == ["compose", "up"]])

    def test_images_already_present_are_not_reloaded(self):
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        self.assertFalse([c for c in self.docker_calls() if c[0] == "load"])

    def test_cross_store_transfer_uses_archive_config_and_receiving_daemon_id(self):
        manifest_backend = "sha256:" + "5" * 64
        manifest_ui = "sha256:" + "6" * 64
        self.docker_state(images={"dmc/backend:test": manifest_backend, "dmc/ui:test": manifest_ui},
                          image_meta={manifest_backend: {"config_id": BACKEND_ID}, manifest_ui: {"config_id": UI_ID}})
        bundle, digest = self.build(self.payload())
        self.assertEqual(json.loads((bundle / "bundle.json").read_text())["images"]["backend"]["image_id"], BACKEND_ID)
        # One role imports by config ID; the other gets a fresh manifest ID.
        new_manifest = "sha256:" + "7" * 64
        self.docker_state(images={}, import_ids={UI_ID: new_manifest})
        self.install(bundle, digest)
        images = self.docker_state()["images"]
        short = digest[7:19]
        self.assertEqual(images[f"cheese-v2/backend:{short}"], BACKEND_ID)
        self.assertEqual(images[f"cheese-v2/ui:{short}"], new_manifest)
        self.assertTrue(any(c[0] == "save" and "-o" not in c for c in self.docker_calls()))
        self.assertIn(BACKEND_ID, next(c for c in self.docker_calls() if c[0] == "run"))

    def test_install_loads_images_when_missing(self):
        bundle, digest = self.build(self.payload())
        self.docker_state(images={})
        self.install(bundle, digest)
        self.assertTrue([c for c in self.docker_calls() if c[0] == "load"])

    def test_failed_signature_precheck_changes_nothing(self):
        bundle, digest = self.build(self.payload())
        self.docker_state(preflight_exit=1)
        result = self.install(bundle, digest, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("signature pre-check failed", result.stderr)
        self.assertFalse((self.prefix / "state/installed.env").exists())
        self.assertFalse((self.prefix / "current").exists())
        self.assertFalse((self.prefix / "data/releases").exists())

    def test_explicit_prefix_and_classic_cli_untouched(self):
        bundle, digest = self.build(self.payload())
        prefix = self.tmp / "opt cheese"  # spaces must survive
        self.install(bundle, digest, "--prefix", prefix)
        self.assertTrue((prefix / "state/installed.env").is_file())
        self.assertFalse(self.prefix.exists())
        self.assertFalse((self.home / ".config/cheese").exists())
        self.assertFalse((self.home / ".bashrc").exists())
        # The installed CLI finds its own prefix without --prefix.
        result = self.run_cmd(prefix / "bin/cheese", "v2", "status", "--json")
        self.assertEqual(json.loads(result.stdout)["prefix"], str(prefix))

    def test_classic_dispatcher_still_requires_classic_install(self):
        result = self.run_cmd(CHEESE, "doctor", check=False)
        self.assertIn(".config/cheese/cheese-env.sh", result.stderr)
        self.assertIn("v2 <command>", self.run_cmd(CHEESE, check=False).stdout)

    # ── update ───────────────────────────────────────────────────────────────

    def build_consistent_update(self, epoch=1_800_000_100, key=None):
        first, first_digest = self.build(self.payload("p1"), "bundle1")
        p2 = self.tmp / "p2"
        shutil.copytree(self.tmp / "p1", p2)
        release = p2 / "releases/vast-2026-h2/r1"
        release.mkdir(parents=True)
        (release / "manifest.json").write_text('{"database_id": "vast-2026-h2"}')
        (release / "manifest.sig").write_bytes(b"\x02" * 64)
        (p2 / "models/manifest.json").write_text('{"schema_version": 1, "files": {}, "v": 2}')
        if key:
            (p2 / "release-public-key.txt").write_text(key + "\n")
        second, second_digest = self.build(p2, "bundle2", epoch=epoch)
        return (first, first_digest), (second, second_digest)

    def test_update_adds_release_keeps_shared_data_and_is_idempotent(self):
        (b1, d1), (b2, d2) = self.build_consistent_update()
        self.install(b1, d1)
        staged = self.prefix / "data/releases/mcule-aa-in-stock/r2026-11-01/data.bin"
        inode = staged.stat().st_ino
        out = self.cheese("update", "--bundle", b2, "--trusted-digest", d2).stdout
        self.assertIn("Release mcule-aa-in-stock/r2026-11-01 already staged.", out)
        self.assertEqual(staged.stat().st_ino, inode)
        self.assertTrue((self.prefix / "data/releases/vast-2026-h2/r1/manifest.json").is_file())
        self.assertEqual(os.readlink(self.prefix / "current"), f"bundles/{d2[7:19]}")
        self.assertEqual(os.readlink(self.prefix / "previous"), f"bundles/{d1[7:19]}")
        self.assertIn("already installed", self.cheese("update", "--bundle", b2, "--trusted-digest", d2).stdout)

    def test_update_requires_existing_install(self):
        bundle, digest = self.build(self.payload())
        result = self.run_cmd(bundle / "cli/scripts/cheese-v2", "update", "--bundle", bundle, "--trusted-digest", digest, check=False)
        self.assertIn("nothing installed", result.stderr)

    def test_update_refuses_rotated_key_unless_accepted(self):
        other_dir = self.tmp / "other"
        other_dir.mkdir()
        new_key = ed25519_public_key_b64(other_dir)
        (b1, d1), (b2, d2) = self.build_consistent_update(key=new_key)
        self.install(b1, d1)
        refused = self.cheese("update", "--bundle", b2, "--trusted-digest", d2, check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("release signing key changed", refused.stderr)
        self.assertEqual(os.readlink(self.prefix / "current"), f"bundles/{d1[7:19]}")
        key_sha = subprocess.run(["sha256sum", b2 / "payload/release-public-key.txt"], capture_output=True, text=True).stdout[:64]
        self.cheese("update", "--bundle", b2, "--trusted-digest", d2, "--accept-release-key", f"sha256:{key_sha}")
        self.assertEqual(os.readlink(self.prefix / "current"), f"bundles/{d2[7:19]}")

    def test_update_refuses_downgrade_unless_allowed(self):
        (b1, d1), (b2, d2) = self.build_consistent_update(epoch=1_700_000_000)
        self.install(b1, d1)
        refused = self.cheese("update", "--bundle", b2, "--trusted-digest", d2, check=False)
        self.assertIn("older than the installed one", refused.stderr)
        self.cheese("update", "--bundle", b2, "--trusted-digest", d2, "--allow-downgrade")

    def test_update_refuses_mutated_release_id(self):
        b1, d1 = self.build(self.payload("p1"), "bundle1")
        b2, d2 = self.build(self.payload("p2"), "bundle2", epoch=1_800_000_100)  # same IDs, new bytes
        self.install(b1, d1)
        refused = self.cheese("update", "--bundle", b2, "--trusted-digest", d2, check=False)
        self.assertIn("release IDs must be immutable", refused.stderr)

    def test_start_requires_search_readiness_even_when_containers_are_healthy(self):
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        self.health_servers(search_ready=False)
        result = self.cheese("start", "--timeout", "1", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("search libraries did not become ready", result.stderr)

    def test_start_replaces_a_backend_left_by_a_failed_start(self):
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        self.health_servers()
        self.cheese("start", "--timeout", "20")
        # The state `cheese v2 start` leaves when the backend refused to run (no
        # licence yet): the container restarts and stays unhealthy.
        self.docker_state(stale_backends=[self.project()])
        result = self.cheese("start", "--timeout", "20")
        self.assertIn("Replacing the backend container", result.stdout + result.stderr)
        self.assertEqual(json.loads(self.state.read_text())["stale_backends"], [])

    def test_update_of_running_stack_restarts_and_rolls_back_on_failure(self):
        (b1, d1), (b2, d2) = self.build_consistent_update()
        self.install(b1, d1)
        self.health_servers()
        self.cheese("start", "--timeout", "20")

        # Healthy new bundle: switched and restarted on the new images.
        self.cheese("update", "--bundle", b2, "--trusted-digest", d2, "--timeout", "20")
        project = json.loads(self.state.read_text())["projects"][self.project()]
        self.assertEqual(project["env"]["CHEESE_V2_BACKEND_IMAGE"], f"cheese-v2/backend:{d2[7:19]}")

        # A third bundle whose backend never turns healthy is rolled back.
        p3 = self.tmp / "p3"
        shutil.copytree(self.tmp / "p2", p3)
        bad_id = "sha256:" + "d" * 64
        self.docker_state(images={**json.loads(self.state.read_text())["images"], "dmc/backend:bad": bad_id})
        b3 = self.tmp / "bundle3"
        out = self.run_cmd(
            PRODUCER, "--backend-image", "dmc/backend:bad", "--ui-image", "dmc/ui:test",
            "--payload", p3, "--output", b3, env={"SOURCE_DATE_EPOCH": "1800000200"},
        ).stdout
        d3 = out.strip().splitlines()[-1].split("=", 1)[1]
        self.docker_state(unhealthy_images=[bad_id])
        failed = self.cheese("update", "--bundle", b3, "--trusted-digest", d3, "--timeout", "20", check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("rolling back", failed.stderr)
        self.assertEqual(os.readlink(self.prefix / "current"), f"bundles/{d2[7:19]}")
        self.assertEqual(os.readlink(self.prefix / "previous"), f"bundles/{d3[7:19]}")
        project = json.loads(self.state.read_text())["projects"][self.project()]
        self.assertTrue(project["running"])
        self.assertEqual(project["backend_id"], BACKEND_ID)
        self.assertEqual(json.loads(self.cheese("status", "--json").stdout)["bundle_digest"], d2)

    # ── compose rendering against the real docker compose parser ─────────────

    @unittest.skipUnless(REAL_DOCKER, "docker not available")
    def test_support_bundle_reports_health_and_keeps_queries_out(self):
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        self.health_servers()
        self.cheese("start", "--timeout", "20")
        canary, token = "CANARYc1ccccc1C(=O)N", "CANARYTOKEN"
        self.docker_state(backend_logs="\n".join([
            "2026-11-25 12:59:38 [info     ] search_complete                database_id=mcule-aa-in-stock operation=search returned=20 total_ms=38.2",
            f"2026-11-25 12:59:38 [info     ] request_complete               api_key_id={token} client=cheese-web duration_ms=41.5 method=POST path=/api/v2/search?smiles={canary} request_id=req-1 status=200 user_id=alice",
            f"2026-11-25 12:59:39 [error    ] search_failed                  error='bad smiles {canary} key={token}' code=invalid_query method=POST path=/api/v2/search request_id=req-2 status=422 duration_ms=3",
            "Traceback (most recent call last):",
            f"ValueError: {canary}",
            "2026-11-25 12:59:42 [info     ] request_complete               client=cheese-api duration_ms=0.5 method=GET path=/health/live request_id=req-3 status=200",
        ]))
        out = self.tmp / "support.tar.gz"
        said = self.cheese("support-bundle", "--since", "2d", "--output", out).stdout
        self.assertIn(str(out), said)
        # Days become hours for Docker, and the logs are read for this install's project only.
        logs = [c for c in self.docker_calls() if c[0] == "compose" and "logs" in c]
        self.assertTrue(logs and all(c[c.index("--since") + 1] == "48h" for c in logs))

        with tarfile.open(out) as archive:
            files = {Path(m.name).name: archive.extractfile(m).read().decode() for m in archive.getmembers() if m.isfile()}
        self.assertEqual(
            set(files),
            {"README.txt", "install.txt", "host.txt", "containers.txt", "requests.txt", "errors.log", "backend-events.log"},
        )
        # Neither what was searched for nor a credential or user name leaves the host.
        everything = "\n".join(files.values())
        for secret in (canary, "CANARY", token, "alice", "bad smiles", "Traceback"):
            self.assertNotIn(secret, everything)

        self.assertIn(f"bundle_digest    {digest}", files["install.txt"])
        self.assertIn("release          mcule-aa-in-stock / r2026-11-01", files["install.txt"])
        self.assertIn("service          backend running/healthy", files["install.txt"])
        self.assertIn("readiness        ready", files["install.txt"])
        self.assertIn("cpus", files["host.txt"])
        self.assertIn("cpu=", files["containers.txt"])
        # Requests by path and status without the query string; health probes only counted.
        self.assertRegex(files["requests.txt"], r"POST\s+/api/v2/search\s+200\s+1\s+42\s+42")
        self.assertIn("health probes (left out above): 1", files["requests.txt"])
        # The failure keeps its code and request ID, not its message.
        self.assertEqual(
            files["errors.log"].strip(),
            "2026-11-25 12:59:39 error search_failed code=invalid_query method=POST path=/api/v2/search request_id=req-2 status=422 duration_ms=3",
        )
        self.assertIn("search_complete database_id=mcule-aa-in-stock operation=search returned=20 total_ms=38.2", files["backend-events.log"])
        self.assertNotIn("/health/live", files["backend-events.log"])
        self.assertIn("2 backend lines were left out", " ".join(files["README.txt"].split()))

        # An existing file is never overwritten, and the window must be a plain age.
        again = self.cheese("support-bundle", "--output", out, check=False)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already exists", again.stderr)
        bad = self.cheese("support-bundle", "--since", "yesterday", "--output", self.tmp / "x.tar.gz", check=False)
        self.assertNotEqual(bad.returncode, 0)

    def test_support_bundle_needs_an_install(self):
        result = self.run_cmd(CHEESE, "v2", "support-bundle", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not installed", result.stderr)

    def test_ui_image_override_replaces_only_the_ui_image(self):
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        short = digest[7:19]
        runtime = self.prefix / "state/runtime.env"
        conf = self.prefix / "config/v2.conf"
        base = conf.read_text()

        self.cheese("status")
        self.assertIn(f"CHEESE_V2_UI_IMAGE='cheese-v2/ui:{short}'", runtime.read_text())

        image = "815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/cheese/cheese-search-ui@sha256:" + "a" * 64
        conf.write_text(base + f"CHEESE_V2_UI_IMAGE_OVERRIDE={image}\n")
        self.assertIn(f"UI image  {image}", self.cheese("status").stdout)
        rendered = runtime.read_text()
        self.assertIn(f"CHEESE_V2_UI_IMAGE='{image}'", rendered)
        self.assertIn(f"CHEESE_V2_BACKEND_IMAGE='cheese-v2/backend:{short}'", rendered)

        # A moving tag is refused: the preview must run exactly the published build.
        conf.write_text(base + "CHEESE_V2_UI_IMAGE_OVERRIDE=example.com/ui:v2-dev\n")
        failed = self.cheese("status", check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("pinned by digest", failed.stderr)

    def test_legacy_network_attaches_only_the_ui(self):
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        with (self.prefix / "config/v2.conf").open("a") as conf:
            conf.write("CHEESE_V2_LEGACY_NETWORK=site-search\n")
        self.cheese("status")
        cli = self.prefix / "current/cli/v2"
        config = json.loads(subprocess.run([
            REAL_DOCKER, "compose", "-f", cli / "compose.yaml", "-f", cli / "compose.legacy-ui.yaml",
            "--env-file", self.prefix / "state/runtime.env", "config", "--format", "json",
        ], capture_output=True, check=True, text=True).stdout)
        self.assertEqual(config["networks"]["legacy"]["name"], "site-search")
        for service in ("backend", "edge"):
            self.assertNotIn("legacy", config["services"][service]["networks"])
        ui = config["services"]["ui"]
        self.assertEqual(set(ui["networks"]), {"legacy", "internal"})
        self.assertEqual(ui["environment"]["CHEESE_LEGACY_DATABASE_URL"], "http://legacy-db:8001")
        self.assertTrue(any(str(cli.resolve() / "compose.legacy-ui.yaml") in call for call in self.docker_calls()))

    def test_rendered_compose_matches_the_runtime_contract(self):
        bundle, digest = self.build(self.payload())
        self.install(bundle, digest)
        self.cheese("status")  # renders state/runtime.env
        config = json.loads(
            subprocess.run(
                [REAL_DOCKER, "compose", "-p", "contract-check", "-f", self.prefix / "current/cli/v2/compose.yaml",
                 "--env-file", self.prefix / "state/runtime.env", "config", "--format", "json"],
                check=True, capture_output=True, text=True,
            ).stdout
        )
        services = config["services"]
        backend, ui, edge = services["backend"]["environment"], services["ui"]["environment"], services["edge"]
        self.assertEqual(backend["ONPREM_SEARCH_ONLY"], "true")
        self.assertEqual(backend["ENVIRONMENT"], "production")
        self.assertEqual(backend["DMC_CATALOGUE_SUBSTRUCTURE_MODE"], "light")
        self.assertEqual(backend["DMC_CATALOGUE_ROWS_STORAGE"], "mmap")
        self.assertEqual(json.loads(backend["LOCAL_LIBRARY_MANIFESTS_JSON"]),
                         {"mcule-aa-in-stock": "/data/releases/mcule-aa-in-stock/r2026-11-01/manifest.json"})
        self.assertEqual(backend["RELEASE_PUBLIC_KEY_B64"], self.key)
        self.assertRegex(backend["MODEL_MANIFEST_SHA256"], r"^[0-9a-f]{64}$")
        for absent in ("PLATFORM_API_KEYS", "PLATFORM_WORKER_API_KEY", "AUTH_DISABLED"):
            self.assertNotIn(absent, backend)
        self.assertEqual(backend["CORS_ORIGINS"], "")
        self.assertEqual(ui["PLATFORM_API_URL"], "http://backend:8000")
        self.assertEqual(ui["VITE_ONPREM_SEARCH_ONLY"], "true")
        self.assertEqual(ui["PORT"], "3000")
        data_mount = next(v for v in services["backend"]["volumes"] if v["target"] == "/data")
        self.assertTrue(data_mount["read_only"])
        self.assertEqual(set(services["backend"]["networks"]), {"internal"})
        self.assertEqual(set(services["ui"]["networks"]), {"internal"})
        self.assertTrue(config["networks"]["internal"]["internal"])
        self.assertEqual(config["networks"]["hostonly"]["driver_opts"],
                         {"com.docker.network.bridge.enable_ip_masquerade": "false"})
        published = {(p["host_ip"], p["published"], p["target"]) for p in edge["ports"]}
        self.assertEqual(published, {("127.0.0.1", "18780", 18780), ("127.0.0.1", "18781", 18781)})
        self.assertNotIn("ports", services["backend"])
        self.assertNotIn("ports", services["ui"])
        for service in services.values():
            self.assertEqual(service["pull_policy"], "never")


class EdgeForwarderTest(unittest.TestCase):
    def test_forwards_http_to_target(self):
        upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Health)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        self.addCleanup(upstream.server_close)
        self.addCleanup(upstream.shutdown)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            listen = probe.getsockname()[1]
        proc = subprocess.Popen(
            ["python3", "-I", REPO / "v2/edge-forward.py", f"{listen}=127.0.0.1:{upstream.server_address[1]}"],
            stdout=subprocess.PIPE, text=True,
        )
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait, 10)
        self.addCleanup(proc.terminate)
        self.assertIn("->", proc.stdout.readline())
        with urllib.request.urlopen(f"http://127.0.0.1:{listen}/health/live", timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.read()), {"status": "ready"})


if __name__ == "__main__":
    unittest.main()
