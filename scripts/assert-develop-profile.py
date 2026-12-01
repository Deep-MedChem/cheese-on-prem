"""Check the reference site profile against the database shelves on hosted develop."""

import csv
import json
import sys
import urllib.request
from pathlib import Path

PROFILE = Path(__file__).resolve().parents[1] / "config/cheese-dev-libraries.tsv"
HOSTED = "https://cheese-dev.deepmedchem.com/api/databases"


def check(catalog, profile):
    groups = {"synthon": set(), "in_stock": set(), "legacy_clustered": set()}
    for family, classic_id, _ in csv.reader((s for s in profile if s.strip() and not s.startswith("#")), delimiter="\t"):
        groups[family].add(classic_id)
    shelves = {name: row["cheese_shelf"] for name, row in catalog.items()}
    errors = []
    for family, ids in groups.items():
        shelf = "legacy" if family == "legacy_clustered" else family
        served = {name for name, group in shelves.items() if group == shelf}
        if family != "legacy_clustered" and served - ids:
            errors.append(f"{family} missing from reference profile: {', '.join(sorted(served - ids))}")
        if ids - served:
            errors.append(f"{family} no longer on the hosted shelf: {', '.join(sorted(ids - served))}")
    return errors


if __name__ == "__main__":
    with urllib.request.urlopen(HOSTED, timeout=30) as response, PROFILE.open() as profile:
        errors = check(json.load(response), profile)
    if errors:
        sys.exit("\n".join(errors))
    print("Reference profile matches the hosted develop shelves.")
