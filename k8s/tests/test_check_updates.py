"""check-updates: kit facts, the request, the printed answer and the exit status.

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
from unittest import mock
from urllib import error, parse

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check-updates"
RELEASE = Path(__file__).resolve().parent / "release.yaml"
KEY = "DMCH-TEST-0000-KEY"
INSTALLED = {"vast-2026-h2": "2026-h2.3", "mcule-aa-in-stock": "2026-08-01.2", "d2b-spacem1": "2026-10-21.1"}


def load_script():
    loader = importlib.machinery.SourceFileLoader("check_updates", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    with mock.patch.object(sys, "dont_write_bytecode", True):
        loader.exec_module(module)
    return module


cu = load_script()


def answer(**changes):
    body = {"product": "cheese", "installed_version": "2026.12.0", "update_available": False,
            "latest": {"version": "2026.12.0", "published_at": "2026-12-01T10:00:00Z", "notes": "",
                       "libraries": dict(INSTALLED)},
            "libraries_changed": [], "libraries_new": []}
    body.update(changes)
    return body


class CheckUpdatesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.kit = Path(temp.name)
        (self.kit / "release.yaml").write_text(RELEASE.read_text())
        self.key_file = self.kit / "key"
        self.key_file.write_text(KEY + "\n")
        self.opener = mock.Mock()
        for patch in (mock.patch.object(cu, "KIT", self.kit),
                      mock.patch.object(cu.request, "build_opener", return_value=self.opener)):
            patch.start()
            self.addCleanup(patch.stop)

    def serve(self, body):
        self.opener.open.return_value = io.BytesIO(json.dumps(body).encode())

    def refuse(self, code, body=b"{}"):
        self.opener.open.side_effect = error.HTTPError("https://x", code, "no", {}, io.BytesIO(body))

    def run_script(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            try:
                status = cu.main(list(argv or ("--key-file", str(self.key_file))))
            except SystemExit as stop:  # argparse
                status = stop.code
        self.assertNotIn(KEY, out.getvalue() + err.getvalue())
        return status, out.getvalue(), err.getvalue()

    def request(self):
        return self.opener.open.call_args.args[0]

    def test_reads_the_version_and_library_releases_of_the_kit(self):
        self.assertEqual(cu.installed(self.kit / "release.yaml"), ("2026.12.0", INSTALLED))

    def test_quoted_and_indented_release_fields_are_read(self):
        (self.kit / "release.yaml").write_text(
            "version: '2026.12.1'\nmodels:\n- id: cheese\n  release_id: m1\n"
            "data:\n  - database_id: \"a\"\n    release_id: r1\nkeys: []\n")
        self.assertEqual(cu.installed(self.kit / "release.yaml"), ("2026.12.1", {"a": "r1"}))

    def test_a_missing_or_empty_release_file_is_an_error(self):
        (self.kit / "release.yaml").write_text("format: onprem-release/1\n")
        self.assertEqual(self.run_script()[0], 1)
        (self.kit / "release.yaml").unlink()
        status, _, err = self.run_script()
        self.assertEqual(status, 1)
        self.assertIn("run this from the unpacked kit", err)
        self.opener.open.assert_not_called()

    def test_up_to_date_exits_0_and_sends_the_key_as_a_bearer_header_only(self):
        self.serve(answer())
        status, out, _ = self.run_script()
        self.assertEqual((status, out), (0, "CHEESE 2026.12.0 and its libraries are up to date.\n"))
        url = parse.urlsplit(self.request().full_url)
        self.assertEqual((url.scheme, url.netloc, url.path), ("https", "licensing.deepmedchem.com", "/v1/updates"))
        self.assertEqual(parse.parse_qs(url.query), {
            "installed_version": ["2026.12.0"],
            "installed_library": [f"{db}={rel}" for db, rel in INSTALLED.items()]})
        self.assertEqual(self.request().get_header("Authorization"), "Bearer " + KEY)
        self.assertNotIn(KEY, self.request().full_url)
        self.assertIsNone(self.request().data)  # a GET

    def test_a_newer_version_exits_10_with_its_note_and_libraries(self):
        latest = {"version": "2026.12.1", "published_at": "2026-12-03T09:00:00Z",
                  "notes": "Faster substructure search.\n\x1b[31mSecond line.",
                  "libraries": dict(INSTALLED, **{"vast-2026-h2": "2026-h2.4", "enamine-real": "2026-11.1"})}
        self.serve(answer(update_available=True, latest=latest, libraries_changed=["vast-2026-h2"],
                          libraries_new=[{"database_id": "enamine-real", "release_id": "2026-11.1"}]))
        status, out, _ = self.run_script()
        self.assertEqual(status, 10)
        self.assertEqual(out, "CHEESE 2026.12.1 is available, published 2026-12-03. This kit is 2026.12.0.\n"
                              "  Faster substructure search.\n  [31mSecond line.\n"
                              "Libraries with a newer release:\n  vast-2026-h2: 2026-h2.3 -> 2026-h2.4\n"
                              "New libraries:\n  enamine-real: 2026-11.1\n"
                              "Nothing was downloaded or changed. Ask your DeepMedChem delivery contact for the update.\n")

    def test_a_library_release_alone_is_an_update(self):
        latest = answer()["latest"]
        latest["libraries"]["d2b-spacem1"] = "2026-11-30.1"
        self.serve(answer(latest=latest, libraries_changed=["d2b-spacem1"]))
        status, out, _ = self.run_script()
        self.assertEqual(status, 10)
        self.assertIn("CHEESE 2026.12.0 is the latest version.\n", out)
        self.assertIn("  d2b-spacem1: 2026-10-21.1 -> 2026-11-30.1\n", out)

    def test_no_published_release_is_not_an_update(self):
        self.serve(answer(latest=None, update_available=None))
        status, out, _ = self.run_script()
        self.assertEqual(status, 0)
        self.assertIn("no release to compare with", out)

    def test_a_version_the_service_cannot_compare_is_an_error(self):
        self.serve(answer(update_available=None))
        status, out, err = self.run_script()
        self.assertEqual((status, out), (1, ""))
        self.assertIn("cannot compare 2026.12.0 with 2026.12.0", err)

    def test_library_overrides_replace_the_kit_list(self):
        self.serve(answer())
        self.run_script("--key-file", str(self.key_file), "--library", "a=1", "--library", "b=2")
        query = parse.parse_qs(parse.urlsplit(self.request().full_url).query)
        self.assertEqual(query["installed_library"], ["a=1", "b=2"])
        for bad in (["--library", "a"], ["--library", "a=1", "--library", "a=2"], ["--library", "a=1&x=y"]):
            with self.subTest(bad=bad):
                self.assertEqual(self.run_script("--key-file", str(self.key_file), *bad)[0], 2)

    def test_the_key_is_read_from_stdin(self):
        self.serve(answer())
        self.assertEqual(self.run_script("--key-file", "-", stdin=f"  {KEY}\n")[0], 0)
        self.assertEqual(self.request().get_header("Authorization"), "Bearer " + KEY)

    def test_a_key_file_that_is_not_one_key_is_refused_unsent(self):
        for content in ("", "\n", KEY + "\nsecond line\n", "two words"):
            with self.subTest(content=content):
                self.key_file.write_text(content)
                self.assertEqual(self.run_script()[0], 1)
        self.key_file.unlink()
        self.assertEqual(self.run_script()[0], 1)
        self.opener.open.assert_not_called()

    def test_unknown_and_revoked_keys(self):
        self.refuse(401)
        self.assertEqual(self.run_script()[::2], (1, "ERROR: the licensing service does not know this licence key\n"))
        self.refuse(403, b'{"detail":{"code":"revoked"}}')
        self.assertEqual(self.run_script()[::2],
                         (1, "ERROR: the licensing service refused this licence key (revoked)\n"))
        self.refuse(403, b"<html>")
        self.assertIn("(refused)", self.run_script()[2])
        self.refuse(503)
        self.assertIn("HTTP 503", self.run_script()[2])

    def test_an_unreachable_service_and_a_bad_answer_are_errors(self):
        self.opener.open.side_effect = error.URLError("Name or service not known")
        status, _, err = self.run_script()
        self.assertEqual(status, 1)
        self.assertIn("cannot reach https://licensing.deepmedchem.com: Name or service not known", err)
        self.opener.open.side_effect = None
        for body in (b"not json", b"[]"):
            with self.subTest(body=body):
                self.opener.open.return_value = io.BytesIO(body)
                self.assertEqual(self.run_script()[0], 1)

    def test_only_an_https_origin_is_accepted(self):
        for url in ("http://licensing.deepmedchem.com", "http://127.0.0.1:8080", "licensing.deepmedchem.com",
                    "https://user:pw@licensing.deepmedchem.com", "https://licensing.deepmedchem.com/v1?x=1"):
            with self.subTest(url=url):
                self.assertEqual(self.run_script("--key-file", str(self.key_file), "--url", url)[0], 2)
        self.opener.open.assert_not_called()
        self.serve(answer())
        self.assertEqual(self.run_script("--key-file", str(self.key_file), "--url", "https://licensing.test/")[0], 0)
        self.assertTrue(self.request().full_url.startswith("https://licensing.test/v1/updates?"))

    def test_a_redirect_is_refused(self):
        with self.assertRaisesRegex(cu.Failed, "HTTP 302 redirect"):
            cu.NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://elsewhere.test/")

    def test_the_key_is_not_an_argument_or_an_environment_variable(self):
        source = SCRIPT.read_text()
        self.assertNotIn("environ", source)
        self.assertEqual(self.run_script("--key", KEY)[0], 1)  # read as a file name, and not printed
        self.opener.open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
