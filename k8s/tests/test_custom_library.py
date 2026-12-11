"""Run the custom-library CLI against a stub of the site's /api/v2/custom-libraries."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

SCRIPT = Path(os.environ.get("TEST_CUSTOM_LIBRARY",
                             Path(__file__).parents[1] / "scripts" / "custom-library"))
LIBRARY_ID = "custom-0123456789abcdef"


class StubSite(BaseHTTPRequestHandler):
    """One library; the first import builds immediately, a body of 'bad' fails."""

    state = {}

    def log_message(self, *args):
        pass

    def reply(self, code, body=None):
        raw = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def library(self):
        return self.state.get("library")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/v2/custom-libraries":
            return self.reply(200, {"libraries": [self.library()] if self.library() else []})
        if path == f"/api/v2/custom-libraries/{LIBRARY_ID}" and self.library():
            return self.reply(200, self.library())
        self.reply(404, {"error": {"code": "not_found", "message": "No such custom library."}})

    def do_POST(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.state.setdefault("uploads", []).append((query, body))
        if body == self.state.get("last_body"):
            return self.reply(200, self.library())
        self.state["last_body"] = body
        library = {
            "database_id": LIBRARY_ID, "name": query["name"][0], "status": "ready",
            "enabled": True, "version": 1, "source_filename": query["filename"][0],
            "counts": {"records": 2, "molecules": 2, "rejected": 0},
            "rejected_sample": [["nope", "invalid SMILES"]], "import": None,
        }
        if body.strip() == b"bad":
            library["import"] = {"version": 2, "status": "failed",
                                 "error": "Too many unreadable molecules"}
        self.state["library"] = library
        self.reply(202, library)

    def do_PATCH(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.library()["enabled"] = body["enabled"]
        self.reply(200, self.library())

    def do_DELETE(self):
        self.state.pop("library")
        self.send_response(204)
        self.end_headers()


class CustomLibraryCliTests(unittest.TestCase):
    def setUp(self):
        StubSite.state = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), StubSite)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.site = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "mine.csv"
        self.file.write_text("smiles,id\nCCO,a\nc1ccccc1,b\n")

    def tearDown(self):
        self.server.shutdown()
        self.tmp.cleanup()

    def cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), self.site, *args],
                              capture_output=True, text=True, timeout=60)

    def test_import_reimport_and_manage(self):
        first = self.cli("import", str(self.file), "--name", "Site compounds")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn(f"Site compounds  {LIBRARY_ID}  ready  v1  2 molecules", first.stdout)
        query, body = StubSite.state["uploads"][0]
        self.assertEqual(query, {"name": ["Site compounds"], "filename": ["mine.csv"]})
        self.assertEqual(body, self.file.read_bytes())

        again = self.cli("import", str(self.file), "--name", "Site compounds")
        self.assertIn("unchanged", again.stdout)

        self.assertIn("rejected: nope  (invalid SMILES)", self.cli("show", "site  COMPOUNDS").stdout)
        self.assertIn("disabled", self.cli("disable", LIBRARY_ID).stdout)
        self.assertNotIn("disabled", self.cli("enable", "Site compounds").stdout)
        self.assertIn("deleted Site compounds", self.cli("delete", "Site compounds").stdout)
        self.assertIn("no custom libraries", self.cli("list").stdout)

    def test_failed_import_exits_nonzero_with_the_reason(self):
        self.file.write_text("bad")
        result = self.cli("import", str(self.file), "--name", "Bad")
        self.assertEqual(result.returncode, 1)
        self.assertIn("import v2 failed: Too many unreadable molecules", result.stdout)

    def test_unknown_library_and_unsafe_origin(self):
        missing = self.cli("disable", "nothing")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("no custom library named 'nothing'", missing.stderr)
        unsafe = subprocess.run([sys.executable, str(SCRIPT), "http://example.com", "list"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(unsafe.returncode, 2)
        self.assertIn("HTTPS site origin or HTTP on loopback", unsafe.stderr)


if __name__ == "__main__":
    unittest.main()
