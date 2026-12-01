"""Read the content-addressed image configuration for a tag from docker save manifest.json."""
import json
import re
import sys

manifest = json.load(sys.stdin)
for tag in sys.argv[1:]:
    rows = [row for row in manifest if tag in (row.get("RepoTags") or [])]
    if len(rows) != 1:
        sys.exit(f"expected exactly one image for {tag} in the Docker archive")
    path = rows[0]["Config"]
    match = re.fullmatch(r"blobs/sha256/([a-f0-9]{64})|([a-f0-9]{64})\.json", path)
    if not match:
        sys.exit(f"invalid image config path for {tag}")
    print("sha256:" + (match[1] or match[2]))
