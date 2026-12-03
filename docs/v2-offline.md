# CHEESE V2 — offline install from a bundle

CHEESE V2 is the search-only stack (backend API + UI) that runs entirely from
one offline bundle: images, signed database releases, models and the `cheese`
CLI itself. The target host needs **no network access, no registry, no cloud
credentials and no classic CHEESE install**. The classic `cheese` commands are
unchanged; V2 lives under `cheese v2 ...`.

| | |
|---|---|
| Site URL for browser and Python SDK, including the optional legacy catalog | `http://127.0.0.1:18780/` |
| Installed editor revision and file hashes | `http://127.0.0.1:18780/ketcher/build-info.json` |
| Direct V2 backend | `http://127.0.0.1:18781/` (`/health/live`, `/health/ready`, `/api/v2/docs`) |
| Host requirements | Linux x86-64, bash, coreutils, Docker Engine with the compose v2 plugin; CPU, memory and disk in [v2-system-requirements.md](v2-system-requirements.md) |

On Kubernetes, the same images and releases install with the Helm chart
([k8s/README.md](../k8s/README.md)); a bundle's payload can fill the chart's data
volume without network access ([k8s/docs/pvc-data-runbook.md](../k8s/docs/pvc-data-runbook.md)).

---

## 1. Build the bundle (connected build host)

The producer needs Python 3 to read the tagged Docker archive manifest. It records each portable image configuration digest. Docker Engine's classic and containerd image stores can import the same media even when they assign different local IDs. The customer host can use the bundled Python runtime for image verification.

Build the production Classic search interface from the on-prem branch of `cheese-search-ui`.
Its site-local gateway sends searches to V2. On the build host, set `ui_repo` to that checkout:

```bash
docker build -f "$ui_repo/Dockerfile.cheese-classic-onprem" \
  --build-arg "SOURCE_REVISION=$(git -C "$ui_repo" rev-parse HEAD)" \
  -t cheese-classic:v2-onprem "$ui_repo"
```

Or take the image CI already built: cheese-search-ui publishes it to
`815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/cheese/cheese-search-ui`
(`v2-prod-<sha>` from main, `v2-dev-<sha>` from develop). Pass it pinned by digest;
the producer pulls it, so log Docker in to ECR first:

```bash
aws ecr get-login-password --region us-east-1 | docker login --username AWS \
  --password-stdin 815935788477.dkr.ecr.us-east-1.amazonaws.com
--ui-image 815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/cheese/cheese-search-ui@sha256:<hex>
```

`bundle.json` records the UI's registry `digest` and its `revision`
(`org.opencontainers.image.revision`); both are `null` for a local build that was never pushed.

The bundle also needs the V2 backend image and a payload directory:

```
payload/
  release-public-key.txt                              one base64 DER Ed25519 public key
  releases/<database_id>/<release_id>/manifest.json   + manifest.sig + the release files
  models/manifest.json                                + the model files
```

Build the backend with `dmc-platform-backend/Dockerfile.onprem`. It exercises a
native substructure search as the service user against a read-only partition.
Older runtimes can pass readiness yet reject more complex VAST conditions when
RDKit opens a native partition. Use the corrected synthon-core runtime or the
digest-pinned wheel overlay documented in that Dockerfile. Keep signed releases
mounted read-only.

```bash
v2/build-offline-bundle \
  --backend-image <backend image ref> \
  --ui-image      cheese-classic:v2-onprem \
  --payload       /path/to/payload \
  --output        /path/to/cheese-v2-bundle \
  [--sdk-wheelhouse /path/to/sdk-wheelhouse] [--bundle-version pilot-1] [--archive] [--hardlink]
```

The last line printed is the trust anchor, also written to `<output>.digest`:

```
BUNDLE_DIGEST=sha256:<64 hex>
```

**Send that digest to the operator over a different channel than the bundle**
(e.g. a ticket or signed e-mail, while the bundle travels on a disk). It is the
only thing that makes the bundle authentic rather than merely intact.

`--archive` additionally writes `<output>.tar` (+ `.tar.sha256`) for transfer.
`--hardlink` links the payload instead of copying it (same filesystem only).
Each database must have exactly one release; every release must be signed.
`SOURCE_DATE_EPOCH` pins the bundle creation time (used by the downgrade check).

## 2. Trust bootstrap (target host, before running anything from the bundle)

Check the bundle with the host's own tools first, so no bundle code runs
until it is known to be the one the producer built:

```bash
tar -xf cheese-v2-bundle.tar          # if it arrived as an archive
cd cheese-v2-bundle
echo "<64 hex>  SHA256SUMS" | sha256sum -c -                         # the anchor
grep -E '  (install\.sh|cli/.*)$' SHA256SUMS | sha256sum -c --quiet -  # the installer code
```

The installer then re-verifies **every** file before it loads or copies anything.

## 3. Install

```bash
./install.sh --trusted-digest sha256:<64 hex>
```

- Installs into `~/.local/share/cheese-v2` by default. Use `--prefix /opt/cheese-v2`
  (or `CHEESE_V2_PREFIX`) to choose another location; a throwaway `HOME=$(mktemp -d)`
  works too. Nothing is written outside the prefix (no `~/.bashrc`, no `~/.config/cheese`).
- `--link-data` hard-links releases/models from the bundle instead of copying them
  (same filesystem; the bundle directory must then stay unmodified).
- Re-running with the same bundle is a no-op.

The CLI is installed at `<prefix>/bin/cheese` (the full CLI from the bundle):

```bash
export PATH="$HOME/.local/share/cheese-v2/bin:$PATH"   # optional
cheese v2 start      # starts the stack, waits until healthy and reachable from the host
cheese v2 status     # bundle, releases, container health, API readiness (--json available)
cheese v2 logs backend --tail 100
cheese v2 stop       # removes this stack's containers/networks; data, volumes and images stay
```

`start` returns once all containers are healthy and both ports answer on the
host, and the backend reports that its mounted libraries are ready for searches.
A substructure search of a large catalogue can answer `503 not_ready` (retryable) for a few more
minutes while its index warms.
It waits up to two hours by default (the backend's own start period); a set with large synthon spaces needs more than ten minutes. Use `--timeout SEC` to change it. A running update that fails
this check restores the previous bundle.

### Support bundle

When something goes wrong, `cheese v2 support-bundle` packs what support needs into one file. It
sends nothing: you read the file and attach it to the ticket or email yourself.

```bash
cheese v2 support-bundle                       # ./cheese-support-<UTC time>.tar.gz, logs of the last 24h
cheese v2 support-bundle --since 3d --output /tmp/cheese-support.tar.gz
```

| File | Content |
| --- | --- |
| `install.txt` | Installed bundle and digest, releases, service health, liveness and readiness |
| `host.txt` | Kernel, CPUs, memory, load, free disk under the prefix, Docker versions |
| `containers.txt` | State, restarts, out-of-memory kills and current CPU and memory of each container |
| `requests.txt` | Requests in the window by path and status, with mean and longest duration |
| `errors.log` | Warnings, errors and requests answered with 4xx or 5xx, with their request IDs |
| `backend-events.log` | Backend events in the window (at most 20,000), health probes left out |

The file does not carry what was searched for. Backend log lines are not copied: each structured
line is rebuilt from its event name and a fixed list of fields (database, operation, counts,
durations, method, path, status, error code, request ID), a value is kept only when it is a single
plain token, and paths lose their query string. Query structures, request bodies, API keys, user
names, free-text messages and tracebacks are left out, as is all UI and edge output; `README.txt`
in the file says how many lines were left out. The command works with the stack stopped, and
without Docker access it still writes the install and host files.

### Python SDK (optional)

Install the SDK from the wheelhouse shipped in the customer bundle. The command uses the bundled wheels with `--no-index --require-hashes`.

The wheels are built for CPython 3.11, and the command needs that interpreter with its `venv` module on the host. Ubuntu 24.04 ships Python 3.12 and no 3.11, so install 3.11 from your internal distribution first.

```bash
cheese v2 sdk-install --venv ~/cheese-sdk --python python3.11
source ~/cheese-sdk/bin/activate
```

Open Python in that environment. Replace the example hostname with the site's HTTPS origin. It should route to port 18780, the same origin users open in their browser. On the installation host itself, `http://127.0.0.1:18780` works directly.

```python
from deepmedchem import Client

with Client(api_url="https://cheese.customer.example") as cheese:
    libraries = cheese.catalog()["libraries"]
    print([library["database_id"] for library in libraries])
```

The customer SDK discovers the database roster from this URL automatically. The complete reference installation advertises eight synthon spaces and six in-stock libraries. Enabling the seven-index supplement produces 21 entries, with the clustered libraries marked `legacy_clustered`. Site subsets advertise their installed selection. Discovery runs against the local gateway without a hosted account, API token or SaaS connection. The direct backend at port 18781 exposes V2 libraries only.

#### Shared Jupyter server

Starting with the `onprem2` SDK wheel, one kernel can supply the site for every notebook user. On the notebook server, use a dedicated Linux x86-64 CPython 3.11 environment with pip and ipykernel installed from your internal distribution. Choose a Jupyter prefix whose `share/jupyter/kernels` directory is visible to the server. From the extracted offline bundle run:

```bash
./cli/v2/install-notebook-kernel ./sdk/wheelhouse /opt/cheese-kernel/bin/python \
  /opt/jupyter https://cheese.your-pharma-company.com
```

Replace the URL with your internal HTTPS origin. The installer verifies the wheelhouse, installs the pinned SDK dependencies in the chosen interpreter and registers **CHEESE (on-prem)** in that prefix. Rerun with the new wheelhouse to update this kernel. Users select it and run:

```python
from deepmedchem import Client

with Client(on_prem=True) as cheese:
    print(cheese.catalog())
```

The kernel sets `DEEPMEDCHEM_ON_PREM_URL`. Plain `Client()`, `AsyncClient()` and SDK search helpers use that site too. Passing `on_prem=True` also makes a notebook fail early if it is opened in a kernel without a configured site. Users can read the local API docs at `/api/v2/docs` on their deployment hostname.

## 4. Update

```bash
cheese v2 verify --bundle /path/to/new-bundle --trusted-digest sha256:<new digest>   # optional dry run
cheese v2 update --bundle /path/to/new-bundle --trusted-digest sha256:<new digest>
```

`update` uses the **already installed** CLI to verify the new bundle, then:

1. refuses a bundle format this CLI does not understand (run the new bundle's
   `install.sh --prefix <prefix>` after the trust bootstrap instead);
2. refuses a different release signing key unless you confirm the rotation with
   `--accept-release-key sha256:<key digest>`;
3. refuses a bundle older than the installed one unless `--allow-downgrade`;
4. refuses a `<database_id>/<release_id>` that is already installed with
   different content (release IDs are immutable);
5. loads the images (skipped if already present), checks the release
   signatures inside the new backend image with `--network none`, stages only
   releases/models not already present, then switches `current` atomically
   (the old bundle stays as `previous`);
6. if the stack was running, restarts it on the new bundle and, if it does not
   become healthy, **rolls back** to the previous bundle automatically.

Releases and models are content-addressed and shared between bundles; old ones
stay under `<prefix>/data` until you delete them.

### Download the bundle over the network (optional)

A site that allows one outbound connection can download the bundle instead of
receiving it on a disk. `fetch` is the only command that uses the network; it
needs `curl` on the host and changes nothing in the installation.

```bash
cheese v2 fetch --from sftp://transfer.example.com/cheese/cheese-v2-bundle \
  --output /srv/cheese-media/cheese-v2-bundle \
  --trusted-digest sha256:<new digest> [--curl-config /etc/cheese/transfer.curl]
cheese v2 update --bundle /srv/cheese-media/cheese-v2-bundle --trusted-digest sha256:<new digest>
```

- `--from` is the address of the bundle **directory** as the producer published
  it: `https://`, `sftp://` or `ftps://` (also `http://`, `ftp://` and
  `file://`; the first two are not encrypted and print a warning).
- The digest still arrives over a separate channel. `fetch` downloads
  `SHA256SUMS` first and stops if it is not the trusted one, so nothing else is
  taken from a wrong or altered source. Each file is then checked against its
  entry before it is kept.
- Releases and models that this installation already has are taken from it, not
  downloaded: a bundle that adds or replaces one database transfers that
  database, the images and the small files.
- An interrupted download continues where it stopped when the same command runs
  again (`<output>.partial` holds the files received so far).
- Credentials go into a curl configuration file readable only by the operator,
  never into the URL (`fetch` refuses a password there):

  ```
  # /etc/cheese/transfer.curl (mode 0600)
  user = "<transfer-user>"
  key = "/home/operator/.ssh/cheese_transfer"
  pubkey = "/home/operator/.ssh/cheese_transfer.pub"
  # or for a password:  user = "<transfer-user>:<password>"
  # proxy = "http://proxy.example.com:3128"
  # cacert = "/etc/ssl/certs/internal-ca.pem"
  ```

- For `sftp://`, curl checks the server's host key against the operator's
  `~/.ssh/known_hosts`; add it once, after comparing it with the key the
  producer sent: `ssh-keyscan -p <port> <host> >> ~/.ssh/known_hosts`.
- `--jobs N` sets how many files are downloaded at once (default 4).
- The very first bundle has no installed CLI to fetch it. Either bring that one
  on a disk, or run the single script the producer sends:
  `bash cheese-v2 fetch --from ... --output ... --trusted-digest ...`.

On the producer side, publish the bundle directory unchanged (not the `.tar`),
for example `sftp> put -r cheese-v2-bundle` or `aws s3 sync cheese-v2-bundle
s3://<bucket>/cheese-v2-bundle` behind an HTTPS endpoint. The server needs no
directory listing: `SHA256SUMS` names every file.

## 5. Runtime and network model

One compose project per prefix, `cheese-v2-<8 hex>`; every container, network
and volume carries that project label, so V2 never touches the classic stack
or anything else on the host.

| service | image | networks | notes |
|---|---|---|---|
| `backend` | bundle backend | `internal` | listens 8000; `/data` (releases + models) mounted read-only |
| `ui` | bundle UI | `internal` | listens 3000; `PLATFORM_API_URL=http://backend:8000` |
| `edge` | bundle backend (stdlib Python forwarder) | `internal`, `hostonly` | publishes `127.0.0.1:18780 → ui:3000`, `127.0.0.1:18781 → backend:8000` |

- `internal` is a Docker `internal: true` network: no route off the host, so
  backend and UI have **no egress at all**. Docker cannot publish ports from
  such a network, which is why the tiny `edge` forwarder exists.
- `hostonly` is a bridge with IP masquerading disabled, so even `edge` cannot
  reach the internet; it only carries the loopback-published ports.
- Images run with `pull_policy: never`, all capabilities dropped and
  `no-new-privileges`.

Backend environment (fixed; operator files cannot override it):

```
ENVIRONMENT=production
ONPREM_SEARCH_ONLY=true
LOCAL_LIBRARY_MANIFESTS_JSON={"<database_id>": "/data/releases/<database_id>/<release_id>/manifest.json", ...}
MODEL_ROOT=/data/models/<model manifest sha256>
MODEL_MANIFEST_SHA256=<sha256 of models/manifest.json>
RELEASE_PUBLIC_KEY_B64=<release-public-key.txt>
```

UI environment: `ONPREM_SEARCH_ONLY=true VITE_ONPREM_SEARCH_ONLY=true PLATFORM_API_URL=http://backend:8000 PORT=3000`.
No API keys or `AUTH_DISABLED` are set: the search-only runtime is account-free.

Operator settings in `<prefix>/config/` (applied on the next `cheese v2 start`):

| file | purpose |
|---|---|
| `v2.conf` | `CHEESE_V2_BIND` (default `127.0.0.1`), `CHEESE_V2_UI_PORT`, `CHEESE_V2_API_PORT`<br>`CHEESE_V2_UI_IMAGE_OVERRIDE`: internal preview hosts only, never customer sites. A UI image pinned by digest (`<repository>@sha256:<hex>`, pulled beforehand) that replaces the bundle's UI; backend, data and edge stay the bundle's. |
| `backend.env`, `ui.env` | extra container environment (cannot override the contract above) |
| `secrets.env` | empty by default, mode 0600; passed to both containers |

New installations set `DMC_CATALOGUE_SUBSTRUCTURE_MODE=light` and
`DMC_CATALOGUE_ROWS_STORAGE=mmap` in `backend.env`. These settings let the OS
page stock catalogue rows and fingerprint screens from disk. Substructure hits
still receive an exact RDKit match. Existing installations can add these lines
to `backend.env` and run `cheese v2 start` to apply them.

## 6. Trust model

| What | Protected by |
|---|---|
| The whole bundle | `SHA256SUMS` lists every file; its sha256 (`BUNDLE_DIGEST`) is the **external trust anchor** delivered out of band. The bundle itself is not signed. Files not listed, symlinks and unsafe paths are rejected. |
| Database releases | Ed25519-signed (`manifest.sig`). Checked by the CLI inside the new backend image before cutover, and again by the backend at every start, together with every file hash the manifest declares. |
| The release public key | Trusted through the anchor; its sha256 is **pinned** at first install. A different key on update needs `--accept-release-key`. |
| Models | Customer bundles require an Ed25519-signed model manifest. For every bundle the trusted digest pins the model manifest and the backend verifies its model-file hashes at startup. |
| Images | `docker load` result must have the exact image IDs (content digests) recorded in the anchored `bundle.env`; they are then tagged `cheese-v2/{backend,ui}:<digest12>`. |
| The CLI | Inside the anchored bundle; on install, check it with the trust bootstrap above. On update, the already-installed CLI verifies the new bundle before any of its code runs. |

`--allow-untrusted` skips the anchor (integrity is still checked, authenticity
is not). It exists for tests only.

## 7. Layout and removal

```
<prefix>/
  bin/cheese                  -> current/cli/scripts/cheese
  current, previous           -> bundles/<digest12>
  bundles/<digest12>/         bundle.env, releases.tsv, SHA256SUMS, release-public-key.txt, cli/, sdk/
  data/releases/<db>/<rel>/   signed releases (read-only mount)
  data/models/<sha256>/       models
  config/                     v2.conf, backend.env, ui.env, secrets.env
  state/                      installed.env, runtime.env
```

To remove V2 completely: `cheese v2 stop`, then
`docker volume rm <project>_runtime <project>_cache`, remove the images and
delete the prefix directory. The project is shown by `cheese v2 status`. Each
image has two tags, `cheese-v2/backend:<digest12>` and
`cheese-v2/transfer-backend:<image digest>` (the same for `ui`), and its space is
freed only when both are gone:

```bash
docker rmi $(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^cheese-v2/')
```

## 8. Tests

```bash
python3 -m unittest discover -s tests/v2 -v        # fake docker; no containers started
CHEESE_V2_IT_BASE_IMAGE=<local backend image> \
  python3 -m unittest tests/v2/test_docker_integration.py -v   # real Docker, stand-in images
```

The integration test builds stand-in images on top of a local backend image,
signs real releases, installs into a temporary HOME and checks loopback
access, UI→backend wiring, the absence of internet egress, read-only data and
the in-image signature check. It removes everything it created.

## Select libraries for a site

The producer can build a site bundle from a larger signed payload. Start from
`config/cheese-dev-libraries.tsv`, copy it to a site file, and remove any rows
the installation should omit. Rows are tab-separated. Each gives the library
family, hosted Classic ID, and V2 database ID or Classic delivery folder.
The reference profile contains the eight synthon spaces and six in-stock
libraries from CHEESE develop plus seven selected legacy enumerations.

Pass `--library-profile /path/to/site.tsv` to `v2/build-offline-bundle`.
The producer requires one signed release directory for every selected
`synthon` and `in_stock` ID. It reports missing libraries before saving
images, and only the selected releases enter the bundle. This is a target
inventory: a listed ID needs an actual V2 release before it can ship. Omitting
the flag retains the usual bundle build from all releases in the payload.

On the separately installed Classic engine, the same profile selects only its
`legacy_clustered` folders. Preview and then fetch the selection:

```bash
cheese download-dbs --dest /srv/cheese-legacy --library-profile /path/to/site.tsv --dry-run
cheese download-dbs --dest /srv/cheese-legacy --library-profile /path/to/site.tsv
```

This uses Classic's existing S3 credentials, disk-space estimate and engine
registration. A profile containing only V2 rows skips the legacy download.

### Compiled customer backend

Use `v2/build-offline-bundle --customer-licensed` with the compiled customer backend, the signed library manifests and a signed model manifest. Installation verifies each detached Ed25519 signature inside an isolated container using the bundled release public key. The verifier can run before a licence has been issued.

After installing the trusted bundle, run `cheese v2 machine-id` for an offline licence or `cheese v2 fingerprint` for activation. The backend reads the host's stable `/etc/machine-id` through a read-only mount. Sites using a different stable identity file can set an absolute `CHEESE_V2_MACHINE_ID_FILE` in `config/v2.conf`.

Place the issued offline licence at `<prefix>/config/licenses/license.json`. A site-managed licensing agent can maintain `<prefix>/config/licenses/agent/license.json` instead. Grant the container UID 10001 read access and directory traversal in this directory. The host's parent `config` directory is private. Run `cheese v2 verify-license`, then `cheese v2 start`. Site licences stay outside release media and support archives.

### Air-gapped clustered indexes

The baseline site profile includes eight synthon and six in-stock V2 libraries. The optional supplement adds the seven selected clustered catalogs, or a smaller site selection. The complete indexed volume is approximately 4.74 TB. The site can attach a read-only local disk or a locally reachable mounted filesystem. The Classic search model weights are included in the licensed customer engine image.

On the connected producer, place the completed, immutable delivery folders in `/srv/export/indexes`. Build the control media alongside them, using the approved customer engine's registry digest. Run on the storage host so indexing and checksum verification do not traverse a WAN.

```bash
v2/build-legacy-media --image "$CUSTOMER_LEGACY_IMAGE_DIGEST_REF" \
  --indexes /srv/export/indexes --output /srv/export/legacy-control \
  --library-profile config/cheese-dev-libraries.tsv
```

The command saves the engine image, selection, engine configuration and SHA-256 of every selected index file. Deliver the control directory and selected index trees on customer media. Supply its printed `LEGACY_DIGEST` through the same independent channel used for the base bundle digest.

For a private versioned S3 source, a distributor can prepare the control kit without reading or duplicating the full index volume. The connected distributor needs Python 3.11+, boto3, regional object access and permission to list object versions and read pinned versions. Inventory records the version, ETag and length of each selected object, including pre-versioning objects with a pinned null version and ETag. Uploads and deletions after the inventory cannot silently replace a pinned object.

```bash
v2/legacy-s3 inventory --bucket "$INDEX_BUCKET" --output /srv/export/inventory
v2/build-legacy-media --image "$CUSTOMER_LEGACY_IMAGE_DIGEST_REF" \
  --s3-inventory /srv/export/inventory --output /srv/export/legacy-control
v2/legacy-s3 export --media /srv/export/legacy-control --trusted-digest "$LEGACY_DIGEST" \
  --output /mnt/customer-index-volume
```

The export streams each exact object directly to the destination volume, verifies the response identity and length, and computes a SHA-256 receipt over the bytes. A retry rechecks already exported files against its checkpoint. Give the site its printed receipt and independent `INDEX_DIGEST`. For source-backed control media, append `--index-receipt /mnt/cheese-indexes/indexes-….sha256 --index-digest "$INDEX_DIGEST"` to the activation command below.

On the installed customer host, mount the indexed volume, then run with a CHEESE licence valid for the Classic engine:

```bash
cheese v2 legacy-enable --bundle /media/cheese/legacy-control --indexes /mnt/cheese-indexes \
  --license /etc/cheese/legacy-license.json --trusted-digest "$LEGACY_DIGEST"
cheese v2 start
```

Activation verifies the complete selected index set before loading the engine image. The operator can remove the control media after activation. Keep the index volume mounted and grant UID 10001 read access to it and the site licence. The engine is available only on an isolated Docker network shared with the UI. Its clustered API supports Morgan, shape and ESP similarity. Its catalog excludes substructure search and property filters.

Give users the **site URL** shown by `cheese v2 start` (default `http://127.0.0.1:18780`, or its internal HTTPS origin). This origin exposes `/api/v2/catalog` for installed V2 libraries and `/api/legacy/catalog` for installed clustered libraries. When the legacy service is enabled, `POST /api/legacy/search` accepts a single `database_id`, `query_smiles`, `mode` (`morgan`, `shape` or `esp`) and `limit` (1–200). A compatible Python SDK discovers these from the site URL. Port 18781 is the direct V2 backend and serves the 14 baseline catalogs for the reference profile.

Run `cheese v2 legacy-disable` and `cheese v2 start` to remove the engine from the active stack. The site's indexes and signed V2 libraries remain on disk.

### Connect an existing site-owned Classic engine

The seven clustered libraries in the reference profile require approximately
4.74 TB of local index storage in total. Sites can select fewer. Install the
Classic database engine, its licence, models and selected indexes on the host.
The V2 backend only loads the signed V2 libraries.

Create a private bridge for this installation, and start the standalone
database service from the configured Classic installation shell:

```bash
export CHEESE_V2_LEGACY_NETWORK=cheese-legacy-search
docker network create --internal "$CHEESE_V2_LEGACY_NETWORK"
source "$REPO_FOLDER/scripts/_compose-env"
docker compose -p "$COMPOSE_PROJECT_NAME" -f "$REPO_FOLDER/docker-compose.yml" \
  -f "$REPO_FOLDER/v2/compose.legacy-db.yaml" up -d --no-deps db
```

Set `CHEESE_V2_LEGACY_NETWORK=cheese-legacy-search` in the V2 installation's
`config/v2.conf`, then run `cheese v2 start`. The updated V2 UI reads the
engine's loaded inventory. The *Legacy enumerated* shelf offers the selected,
loaded indexes for plain similarity searches. The local V2 API serves the
synthon and in-stock releases independently. A site with multiple installations
should give each bridge its own name.

To detach the legacy engine, remove the network setting from `v2.conf` and
run `cheese v2 start` again. The standalone Classic service and its files can
then be retired on the site's own schedule.
