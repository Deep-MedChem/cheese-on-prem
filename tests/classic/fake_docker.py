#!/usr/bin/env python3
"""Stand-in for the docker CLI used by the classic uninstall tests.

Installed on PATH as `docker`. Images and containers live in $FAKE_DOCKER_STATE
(JSON): {"images": [ref, ...], "containers": [{"id", "image", "project"}]}.
`docker compose ... config --images` prints the classic stack's images for the
CHEESE_REGISTRY / CHEESE_IMAGE_TAG / CHEESE_CUSTOMER in the environment.
FAKE_DOCKER_COMPOSE_FAILS makes that command fail; FAKE_DOCKER_RMI_FAILS names
one reference `docker rmi` refuses; FAKE_DOCKER_DAEMON_DOWN fails every command
that needs the daemon (`docker compose config` does not); FAKE_DOCKER_RM_FAILS
makes `docker rm` refuse; FAKE_DOCKER_DOWN_AFTER=N lets N daemon commands
through and fails the rest, as when the daemon stops part-way.
"""

import json
import os
import sys
from pathlib import Path

STATE = Path(os.environ["FAKE_DOCKER_STATE"])


def filters(args):
    return [args[i + 1] for i, a in enumerate(args) if a == "--filter"]


def main(args):
    state = json.loads(STATE.read_text())
    if args[:1] == ["compose"] and args[-2:] == ["config", "--images"]:
        if os.environ.get("FAKE_DOCKER_COMPOSE_FAILS"):
            print("invalid compose file", file=sys.stderr)
            return 1
        reg, tag, cust = (os.environ[k] for k in ("CHEESE_REGISTRY", "CHEESE_IMAGE_TAG", "CHEESE_CUSTOMER"))
        print(f"{reg}/on-prem/cheese/cheese-database:{tag}")
        print(f"{reg}/on-prem/cheese/cheese-orchestrator:{tag}")
        print(f"{reg}/on-prem/cheese-search-ui/{cust}:{tag}")
        print(f"{reg}/on-prem/ketcher/{cust}:latest")
        print("nginx:alpine")
        return 0
    if os.environ.get("FAKE_DOCKER_DOWN_AFTER"):
        calls = STATE.with_suffix(".calls")
        seen = int(calls.read_text()) if calls.exists() else 0
        calls.write_text(str(seen + 1))
        if seen >= int(os.environ["FAKE_DOCKER_DOWN_AFTER"]):
            os.environ["FAKE_DOCKER_DAEMON_DOWN"] = "1"
    if os.environ.get("FAKE_DOCKER_DAEMON_DOWN"):
        print("Cannot connect to the Docker daemon at unix:///var/run/docker.sock.", file=sys.stderr)
        return 1
    if args[:1] == ["ps"]:
        rows = state["containers"]
        for f in filters(args):
            key, _, value = f.partition("=")
            if key == "label":
                rows = [c for c in rows if value == f"com.docker.compose.project={c['project']}"]
            elif key == "ancestor":
                rows = [c for c in rows if c["image"] == value]
        for c in rows:
            print(c["id"] if "-aq" in args else c["image"])
        return 0
    if args[:2] == ["image", "inspect"]:
        return 0 if args[2] in state["images"] else 1
    if args[:1] == ["images"]:
        for ref in state["images"]:
            print(ref)
        return 0
    if args[:2] == ["rm", "-f"] and os.environ.get("FAKE_DOCKER_RM_FAILS"):
        print("Error response from daemon: cannot remove container: permission denied", file=sys.stderr)
        return 1
    if args[:2] == ["rm", "-f"]:
        state["containers"] = [c for c in state["containers"] if c["id"] not in args[2:]]
    elif args[:1] == ["rmi"]:
        ref = args[1]
        if ref == os.environ.get("FAKE_DOCKER_RMI_FAILS") or any(c["image"] == ref for c in state["containers"]):
            print(f"Error response from daemon: conflict: unable to remove {ref}", file=sys.stderr)
            return 1
        state["images"].remove(ref)
    else:
        print(f"fake docker: unsupported {args}", file=sys.stderr)
        return 2
    STATE.write_text(json.dumps(state))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
