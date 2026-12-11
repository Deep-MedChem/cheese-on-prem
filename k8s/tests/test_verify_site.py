"""verify-site against a small local site: the delivered libraries must match exactly; the site's
own (custom) libraries are listed but not compared."""
import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify-site"


def site(libraries):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.reply({"libraries": libraries})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            release = next(lib["release_id"] for lib in libraries if lib["database_id"] == body["database_id"])
            self.reply({"database_id": body["database_id"], "database_release": release,
                        "results": [{"smiles": "CCO"}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class VerifySite(unittest.TestCase):
    def run_against(self, libraries, *expected):
        server = site(libraries)
        try:
            return subprocess.run([sys.executable, SCRIPT, f"http://127.0.0.1:{server.server_port}", *expected],
                                  capture_output=True, text=True, timeout=60)
        finally:
            server.shutdown()

    def test_the_sites_own_libraries_are_not_a_mismatch(self):
        result = self.run_against([
            {"database_id": "stock", "release_id": "1"},
            {"database_id": "custom-0123456789abcdef", "release_id": "v2", "custom_library": True},
        ], "stock=1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stock / 1: catalogued and searched successfully", result.stdout)
        self.assertIn("1 custom library of the site (not checked)", result.stdout)

    def test_a_missing_or_extra_delivered_library_still_fails(self):
        extra = self.run_against([{"database_id": "stock", "release_id": "1"},
                                  {"database_id": "other", "release_id": "1"}], "stock=1")
        self.assertEqual(extra.returncode, 1)
        self.assertIn("catalogue mismatch", extra.stderr)
        missing = self.run_against([{"database_id": "custom-0123456789abcdef", "release_id": "v1",
                                     "custom_library": True}], "stock=1")
        self.assertEqual(missing.returncode, 1)
        self.assertIn("catalogue mismatch", missing.stderr)


if __name__ == "__main__":
    unittest.main()
