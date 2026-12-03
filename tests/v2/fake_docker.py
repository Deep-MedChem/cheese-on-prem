#!/usr/bin/env python3
"""Recording stand-in for the docker CLI used by the cheese v2 tests.

Installed on PATH as `docker`. Keeps images/projects in $FAKE_DOCKER_STATE
(JSON) and appends every invocation to calls.jsonl next to it, so tests can
assert both outcomes and that nothing outside the v2 project was touched.
No container is ever started.

Knobs (in the state file): "preflight_exit" (exit code of `docker run`),
"unhealthy_images" (image IDs whose backend reports unhealthy),
"stale_backends" (projects whose backend container was left failing by an
earlier start; it stays that way until the container is removed),
"registry" (ref -> {"id", "labels"} that `docker pull` can fetch),
"image_meta" (image ID -> {"repo_digests", "labels"} for `image inspect`).
"""

import io
import json
import tarfile
import os
import sys
from pathlib import Path

STATE = Path(os.environ["FAKE_DOCKER_STATE"])
CALLS = STATE.with_name("calls.jsonl")


def load():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"images": {}, "projects": {}, "preflight_exit": 0, "unhealthy_images": []}


def save(state):
    STATE.write_text(json.dumps(state, indent=1))


def resolve(state, ref):
    if ref in state["images"]:
        return state["images"][ref]
    if ref in state["images"].values():
        return ref
    return None


def option(args, name):
    return args[args.index(name) + 1] if name in args else None


def read_env_file(path):
    env = {}
    for line in Path(path).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            env[key] = value.strip("'")
    return env


def compose(state, args):
    if args[:1] == ["version"]:
        print("Docker Compose version v2.40.0-fake")
        return 0
    project = option(args, "-p")
    env_file = option(args, "--env-file")
    rest = args[:]
    for flag in ("-p", "-f", "--env-file"):
        while flag in rest:
            i = rest.index(flag)
            del rest[i : i + 2]
    command = rest[0]
    projects = state["projects"]
    if command == "up":
        env = read_env_file(env_file)
        backend_id = resolve(state, env["CHEESE_V2_BACKEND_IMAGE"])
        projects[project] = {"running": True, "backend_id": backend_id, "env": env}
    elif command == "rm":
        # A removed container takes its failed state with it.
        if project in state.get("stale_backends", []) and "backend" in rest:
            state["stale_backends"].remove(project)
    elif command == "down":
        if project in projects:
            projects[project]["running"] = False
    elif command == "ps":
        info = projects.get(project)
        if info and info["running"]:
            print(f"{project}__{rest[-1]}")
    elif command == "logs":
        # Tests of the support bundle plant their own backend log; ui and edge keep the stub.
        services = [a for a in rest[1:] if a in ("backend", "ui", "edge")]
        print(state.get("backend_logs", "fake logs") if services == ["backend"] else "fake logs")
    else:
        print(f"fake compose: unsupported {command}", file=sys.stderr)
        return 2
    return 0


def main(args):
    state = load()
    with CALLS.open("a") as calls:
        calls.write(json.dumps(args) + "\n")
    try:
        if args[:1] == ["compose"]:
            return compose(state, args[1:])
        if args[:2] == ["image", "inspect"]:
            refs = [a for a in args[2:] if not a.startswith("--") and a != option(args, "--format")]
            ids = [resolve(state, ref) for ref in refs]
            if None in ids:
                return 1
            fmt = option(args, "--format") or ""
            for image_id in ids:
                meta = state.get("image_meta", {}).get(image_id, {})
                if "RepoDigests" in fmt:
                    print("".join(f"{d}\n" for d in meta.get("repo_digests", [])), end="")
                elif "Labels" in fmt:
                    label = fmt.split('"')[1]
                    print(meta.get("labels", {}).get(label, ""))
                elif fmt:
                    print(image_id)
            return 0
        if args[0] == "pull":
            ref = args[-1]
            image = state.get("registry", {}).get(ref)
            if image is None:
                print(f"fake docker: pull access denied for {ref}", file=sys.stderr)
                return 1
            state["images"][ref] = image["id"]
            state.setdefault("image_meta", {})[image["id"]] = {
                "repo_digests": [ref], "labels": image.get("labels", {}),
            }
            return 0
        if args[0] == "save":
            output = option(args, "-o")
            refs = [a for a in args[1:] if a not in ("-o", output)]
            records = []
            for ref in refs:
                image_id = resolve(state, ref)
                config = state.get("image_meta", {}).get(image_id, {}).get("config_id", image_id)
                records.append({"Config": "blobs/sha256/" + config[7:], "RepoTags": [ref]})
            body = json.dumps(records).encode()
            with tarfile.open(output, mode="w" if output else "w|",
                              fileobj=None if output else sys.stdout.buffer) as tar:
                info = tarfile.TarInfo("manifest.json")
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
            return 0
        if args[0] == "load":
            with tarfile.open(option(args, "-i")) as archive:
                for record in json.load(archive.extractfile("manifest.json")):
                    config = "sha256:" + record["Config"].split("/")[-1]
                    native = state.get("import_ids", {}).get(config, config)
                    for ref in record["RepoTags"]:
                        state["images"][ref] = native
                    state.setdefault("image_meta", {}).setdefault(native, {})["config_id"] = config
            return 0
        if args[0] == "tag":
            state["images"][args[2]] = resolve(state, args[1])
            return 0
        if args[0] == "run":
            sys.stdin.read()
            if state["preflight_exit"] == 0:
                print("signature ok (fake)")
            return state["preflight_exit"]
        if args[0] == "ps":
            project = option(args, "--filter").split("=", 2)[2]
            if state["projects"].get(project, {}).get("running"):
                print(f"{project}__backend")
            return 0
        if args[0] == "inspect":
            project, _, service = args[-1].partition("__")
            info = state["projects"].get(project, {})
            if service == "backend" and project in state.get("stale_backends", []):
                print("restarting/unhealthy")
            elif service == "backend" and info.get("backend_id") in state["unhealthy_images"]:
                print("running/unhealthy")
            else:
                print("running/healthy")
            return 0
        if args[0] == "version":
            print("fake")
            return 0
        if args[0] == "stats":
            print("fake: cpu=1.00% memory=10MiB / 100MiB (10.00%) pids=3")
            return 0
        print(f"fake docker: unsupported {args}", file=sys.stderr)
        return 2
    finally:
        save(state)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
