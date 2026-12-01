# The data volume

## Layout

```
<data claim>/
  releases/<database_id>/<release_id>/   manifest.json, manifest.sig, library files (immutable)
  releases/<database_id>/.partial.<release_id>/   an interrupted download; resumed by the next sync
  models/<model manifest sha256>/        manifest.json + model files (immutable)
<state claim, or the data claim>/
  licensing/cheese_license_file.json     written by the licence agent
  .dmch-licensing-agent.json             agent state (activation id)
```

The same layout as the Docker Compose offline install (`<prefix>/data/`).

- A folder is either complete or absent: the sync downloads into `.partial.*` and
  renames it after checking `manifest.json` against the release's sha256.
- The API verifies every signature and file hash again when it loads.
- Nothing deletes a release folder. Keep the previous release for `helm rollback`;
  remove older ones by hand.
- Files must be readable by uid 10001 (the sync writes them as 10001, mode 0644).

## Size

The current release's libraries + model, plus the previous release's for
rollback. Sizes are in the release notes; from tens of MB (in-stock catalogues)
to hundreds of GB (large synthon spaces).

## Fill it without network access (air-gapped)

Copy the folders from a CHEESE offline bundle (`docs/v2-offline.md`) onto the
volume and set `releaseSync.enabled: false`:

```bash
# from the bundle directory, after its trust check (docs/v2-offline.md §2)
#   payload/releases/<db>/<rel>/   -> <volume>/releases/<db>/<rel>/
#   payload/models/                -> <volume>/models/<sha256 of payload/models/manifest.json>/
sha256sum payload/models/manifest.json
```

The platform pod's `wait-for-data` init container waits until every manifest the
release names is present and matches its sha256, and fails with the path and
both hashes if one does not. `kubectl -n cheese logs deploy/cheese-platform -c wait-for-data`.

## Fill it from S3 (the default)

`releaseSync.enabled: true` reads the release in place from
`s3://<releaseSync.bucket>/releases/<db>/<rel>/` and
`s3://<releaseSync.bucket>/models/<id>/<release_id>/`, with the key in
`cheese-aws-credentials` assuming `releaseSync.roleArn`. An S3-compatible mirror
works with `releaseSync.endpointUrl` and `roleArn: ""`; set `releaseSync.prefix`
if it nests that layout under a folder.

```bash
kubectl -n cheese logs job/cheese-release-sync-install   # first install
kubectl -n cheese logs job/cheese-release-sync           # each upgrade
# present  /data/releases/mcule-aa-in-stock/2026-08-01.2
# fetch    s3://…/releases/vast-2026-h2/2026-h2.3/ -> /data/releases/vast-2026-h2/2026-h2.3
# ok       /data/releases/vast-2026-h2/2026-h2.3
```

An `ERROR: … holds manifest sha256 X, the release says Y` means a folder with the
same release id but different content is already on the volume. Release ids are
immutable; find out where that folder came from before you delete it.

## Ownership

Volume roots are usually owned by root. Root init containers (release sync,
licence agent) create `releases/`, `models/`, each library folder and
`licensing/`, and hand them to the service user, non-recursively. They never chown
recursively. Identity-enforcing volumes (EFS access points) refuse the change;
it is logged and skipped.

## kind

On kind, the chart's hostPath PV (`deployment.storage.hostPath`) is inside the
node container. See [../local-dev/README.md](../local-dev/README.md).
