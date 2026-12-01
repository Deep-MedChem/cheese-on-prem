# CHEESE on Kubernetes

One Helm chart, `charts/cheese`, runs the CHEESE search platform in your
cluster: the search API, the search UI, the licence agent and a job that fetches
the search libraries onto your storage.

## What runs, and what leaves the cluster <kbd>👤 start here</kbd>

| Pod | Image | Talks to |
|---|---|---|
| `cheese-platform` (search API, port 8000) | `on-prem/cheese/dmc-platform-backend` | nothing: no egress |
| `cheese-platform-ui` (search UI + structure editor, port 3000) | `on-prem/cheese/cheese-search-ui` | `cheese-platform`, DNS |
| `dmch-licensing-agent` (v1 licence) | `on-prem/licensing/dmch-licensing-agent` | the licensing server and the Kubernetes API, HTTPS |
| `<release>-release-sync` Job | `aws-cli` | your S3 source, HTTPS |

- **Searches never leave the cluster.** The API has no outbound network; the UI
  reaches only the API. NetworkPolicies enforce this when your network plugin
  implements them (Calico, Cilium, EKS VPC CNI with network policy on).
- **No accounts, no secrets in the API or UI.** The search-only platform is
  account-free. Anyone who reaches the UI can search; put it behind your
  ingress's authentication if that matters.
- **Everything is pinned.** A released chart carries `release.yaml`: the image
  digests, the library releases and the model it was tested with. You choose
  *which* libraries to serve, never their versions.
- Hardened pods: non-root (API uid 10001, UI uid 1000), read-only root
  filesystem, all capabilities dropped, `RuntimeDefault` seccomp. Only short init
  containers run as root, to hand a folder on your volume to the service user.

Requirements: Kubernetes ≥ 1.28, Helm 3 or 4, one `ReadWriteOnce` volume (RWX to
spread pods across nodes), an ingress controller, and memory for the libraries
you enable (the release notes give the measured peak). The default, 32 GiB, fits
the full library set; schedule it on a node with ≥ 48 GiB RAM, because a node's
allocatable memory is less than its RAM. Sizing:
[docs/v2-system-requirements.md](../docs/v2-system-requirements.md).

## Install

### 1. Credentials

DeepMedChem issues one AWS access key. Its only right is to assume the read-only
role `cheese-onprem-pull`, which pulls the images and reads the libraries.

```ini
# ~/.aws/credentials
[pharmaco]
aws_access_key_id     = AKIA…
aws_secret_access_key = …
# ~/.aws/config
[profile dmch-cheese]
role_arn       = arn:aws:iam::815935788477:role/cheese-onprem-pull
source_profile = pharmaco
region         = us-east-1
```

```bash
aws sts get-caller-identity --profile dmch-cheese   # Arn ends in :assumed-role/cheese-onprem-pull/…
```

The two Secrets take **different** forms of that key:

```bash
kubectl create namespace cheese

# release sync: the raw key (the Job assumes the role itself and refreshes it)
kubectl -n cheese create secret generic cheese-aws-credentials \
  --from-literal=AWS_ACCESS_KEY_ID=AKIA… --from-literal=AWS_SECRET_ACCESS_KEY='…'

# image pull: a token from the ASSUMED role
kubectl -n cheese create secret docker-registry cheese-ecr-pull \
  --docker-server=815935788477.dkr.ecr.us-east-1.amazonaws.com --docker-username=AWS \
  --docker-password="$(aws ecr get-login-password --region us-east-1 --profile dmch-cheese)"

# licence key
kubectl -n cheese create secret generic dmch-license-key --from-literal=licenseKey='DMCH-…'
```

⚠️ **An ECR pull token expires after 12 hours.** The Secret works today and
fails at the next pod reschedule with an `ImagePullBackOff`. Keep the Secret and
refresh it on a schedule (a CronJob, or External Secrets), or mirror the images
into your registry (`onprem.registry`). This applies on EKS too: your node role
cannot pull from DeepMedChem's registry, only the pull role can.

### 2. Your values

Start from `charts/cheese/values-minimal.yaml` and answer every « SET THIS » in a
file of your own:

```yaml
# my-site.yaml
data:
  existingClaim: cheese-data             # or let the chart provision: deployment.storage.className + size
platform:
  libraries:                             # database_ids from the release notes
    mcule-aa-in-stock: { enabled: true }
    vast-2026-h2: { enabled: true }
  resources:                             # the release notes' peak for your libraries
    requests: { cpu: "4", memory: 32Gi }
    limits:   { memory: 32Gi }
platformUi:
  ingress:
    hosts: [cheese.example.com]
    tls: [{ secretName: cheese-tls, hosts: [cheese.example.com] }]
```

`values.yaml` is the reference for every key.

### 3. Install

```bash
helm install cheese oci://ghcr.io/deep-medchem/charts/cheese --version <release> \
  -n cheese -f values-minimal.yaml -f my-site.yaml --timeout 2h
```

The install starts the release sync Job; the API waits (init container
`wait-for-data`) until every library and the model are on the volume, then loads
them into memory. Expect minutes for small libraries and up to an hour or more for
large synthon spaces.

## Verify

```bash
kubectl -n cheese get pods
kubectl -n cheese logs job/cheese-release-sync-install           # fetch / present / ok per folder
kubectl -n cheese logs deploy/cheese-platform -c platform -f      # "onprem_search_only_ready libraries=N"
kubectl -n cheese exec deploy/cheese-platform -c platform -- python -c \
  "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health/ready').read().decode())"
kubectl -n cheese exec deploy/cheese-platform -c platform -- \
  python -c "import entrypoint; entrypoint.main()" verify-license
curl -s https://cheese.example.com/health                         # {"status":"ok"}
curl -s https://cheese.example.com/api/v2/catalog | head -c 300   # your libraries
```

Check that the API really has no egress (on a network plugin that enforces policies):

```bash
kubectl -n cheese exec deploy/cheese-platform -c platform -- python -c \
  "import socket; socket.create_connection(('1.1.1.1', 443), 4)"   # must time out
```

## Upgrade

```bash
helm upgrade cheese oci://ghcr.io/deep-medchem/charts/cheese --version <new release> \
  -n cheese -f values-minimal.yaml -f my-site.yaml --timeout 2h
```

1. A `pre-upgrade` hook Job fetches the library folders the new release needs
   and the volume lacks, and checks each manifest's sha256. Helm changes nothing
   else until it succeeds. **Use a long `--timeout`**: Helm's default of 5 minutes
   also limits the hook.
2. If the hook fails (download, wrong hash, unsigned release), the upgrade fails
   and the running API keeps serving the old set.
3. The API restarts on the new set. With `platform.strategy: Recreate` (default)
   it is unavailable during warm-up. `RollingUpdate` keeps the old pod serving
   until the new one is ready, but needs memory for two pods on the node.
4. `helm rollback` points the API back at the previous folders: upgrades never
   delete a release folder. Size the volume for the current and the previous
   release, and remove old folders under `releases/` by hand when you no longer
   need to roll back.

Adding a library is the same: enable it and `helm upgrade`. Only that library is fetched.

## Configuration notes

| Topic | Setting |
|---|---|
| Storage | `data.existingClaim` (yours) or `deployment.storage` (chart-provisioned, kept on `helm uninstall`). `data.stateClaim` puts the licence state on a separate claim. Layout and air-gapped seeding: [docs/pvc-data-runbook.md](docs/pvc-data-runbook.md) |
| Library source | `releaseSync.bucket` (required, from DeepMedChem), `.region`; the Job reads `releases/<db>/<release>/` and `models/<id>/<release>/` in place from the bucket root (`.prefix` if a mirror nests them). `.endpointUrl` for an S3-compatible mirror (then `.roleArn: ""` and the mirror's key in the Secret). `releaseSync.enabled: false` if you fill the volume yourself |
| Licence | v1 agent or a v0 file: [docs/licensing-agent.md](docs/licensing-agent.md) |
| Images | `onprem.registry` (a mirror), `onprem.pullSecret`; per component `image.digest` (support override). `image.tag` only for an unreleased chart |
| Network | `networkPolicy.ingressFrom` = your ingress controller (default: namespace `ingress-nginx`; ALB in IP mode: an `ipBlock` with the VPC CIDR). `networkPolicy.enabled: false` to manage policies yourself |
| API for the Python SDK | `platform.ingress` (off). The API is keyless: publish it only behind your own authentication (ALB OIDC, nginx `auth-url`, IP allow-list) |
| SSO for the UI | your ingress controller's authentication annotations on `platformUi.ingress.annotations` |
| Memory | `platform.resources`: memory request must equal the limit (the render enforces it), so the API is the last pod evicted. Default 32Gi (full set, node ≥ 48 GiB) |
| Warm cache | `platform.cache.type: pvc` keeps the model snapshot and indexes across restarts; requires `strategy: Recreate` |
| Replicas | the API runs one replica |
| Pod Security | Everything fits `baseline`. `restricted` fits except the root init containers that hand a folder to the service user (release sync, licence agent, cache PVC). Disable them (`releaseSync.prepareDataDir`, `licensingAgent.prepareDataDir.enabled`) if you prepare the folders yourself |

## Upgrading from chart 0.x

Chart 1.x runs the v2 platform only; the Classic components (database,
orchestrator, Classic UI, ketcher, SynthonGPT, electrostatics, alignment,
Supabase, `dataSync`) are gone. The render fails while your values still set any
of them, naming the key.

- Remove those blocks from your values; add `platform.libraries`, `platformUi.ingress.hosts`
  and `releaseSync.enabled: true`.
- The data claim and the licence agent's state carry over: same PVC name, same
  state file, so no re-activation. Classic database folders on the volume are no
  longer read; delete them when you are done with Classic.
- The licence moves to `licensing/cheese_license_file.json` on the state claim.
- The Classic sync Job (`<release>-data-sync`) was kept on purpose; delete it.
- `helm upgrade` deletes the Classic Deployments and Services, so Classic stops
  serving when the upgrade starts.

## Repository layout

```
k8s/
  charts/cheese/            the chart; values.yaml (reference), values-minimal.yaml, values-quickstart.yaml
  tests/render.sh           lint, renders, kubeconform and render-guard tests (CI: k8s-chart workflow)
  docs/                     architecture, data volume, licensing, production checklist, partner deployment
  local-dev/                kind test cluster
  manifests/base/           namespace and image-pull Secret examples
```

A released chart contains `charts/cheese/release.yaml` (format `onprem-release/1`),
written by the release cut; it is never committed. Without it (a git checkout),
set `platform.image.tag`, `platformUi.image.tag` and a `release:` block in your
values, as `values-quickstart.yaml` does.

## Teardown

```bash
helm uninstall cheese -n cheese
kubectl -n cheese delete pvc cheese-data-pvc   # only if you mean to delete the libraries; the chart keeps it
```
