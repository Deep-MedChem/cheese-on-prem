# CHEESE on Kubernetes

One Helm chart, `charts/cheese`, runs the CHEESE search platform in your
cluster: the search API, the search UI, the licence agent and a job that fetches
the search libraries onto your storage.

## Contents

| You want to | Read |
|---|---|
| Know what runs and what leaves the cluster | [What runs](#what-runs-and-what-leaves-the-cluster) below; pods, volumes and policies: [docs/architecture.md](docs/architecture.md) |
| Size the nodes and the volume | [docs/v2-system-requirements.md](../docs/v2-system-requirements.md) |
| Install on a cluster with outbound HTTPS | [Connected install](#connected-install) below; the short sequence: [docs/partner-deployment.md](docs/partner-deployment.md) |
| Install on an air-gapped cluster | [docs/airgap.md](docs/airgap.md); the same steps scripted: [docs/quick-airgap.md](docs/quick-airgap.md) |
| Choose and install the licence | [docs/licensing-agent.md](docs/licensing-agent.md) |
| Keep image pulls working, or mirror the images | [docs/image-pulls.md](docs/image-pulls.md) |
| Understand the data volume | [docs/pvc-data-runbook.md](docs/pvc-data-runbook.md) |
| Move from a test cluster to production | [docs/production-checklist.md](docs/production-checklist.md) |
| Upgrade, roll back, rotate the AWS key | [Upgrade and rollback](#upgrade-and-rollback), [Rotate the AWS key](#rotate-the-aws-key) below |
| Look up a setting or an error | [Configuration notes](#configuration-notes), [Troubleshooting](#troubleshooting) below |
| Send diagnostics to DeepMedChem | [docs/support.md](docs/support.md) |
| Upgrade from chart 0.x | [Upgrading from chart 0.x](#upgrading-from-chart-0x) below |

## What runs, and what leaves the cluster

| Pod | Image | Talks to |
|---|---|---|
| `cheese-platform` (search API, port 8000) | `on-prem/cheese/dmc-platform-backend` | nothing: no egress |
| `cheese-platform-ui` (search UI + structure editor, port 3000) | `on-prem/cheese/cheese-search-ui` | `cheese-platform`, DNS |
| `dmch-licensing-agent` (licence key) | `on-prem/licensing/dmch-licensing-agent` | the licensing server and the Kubernetes API, HTTPS |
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

## Connected install

Nodes pull the images from DeepMedChem's registry, the libraries come from S3, and
the licence agent renews the licence over HTTPS. Without outbound HTTPS, follow
[docs/airgap.md](docs/airgap.md) instead.

### 0. Check the cluster

```bash
kubectl version; helm version                     # Kubernetes ≥ 1.28, Helm 3 or 4
kubectl get storageclass; kubectl get ingressclass
kubectl get nodes -o custom-columns=NAME:.metadata.name,ARCH:.status.nodeInfo.architecture,MEM:.status.allocatable.memory
kubectl auth can-i create role -n kube-system     # "no": set licensingAgent.rbac.scope: cluster
```

- One node with **allocatable** memory ≥ your libraries' peak (32Gi for the full set).
- Your network plugin enforces NetworkPolicy (Calico, Cilium, EKS VPC CNI with
  network policy on); otherwise the API's no-egress rule is not enforced. Test it
  after the install ([5. Verify](#5-verify)).
- Nodes reach `us-east-1` (ECR, S3, STS), `public.ecr.aws` and the licensing
  server over HTTPS, unless you mirror ([air-gapped](#air-gapped-clusters)).

Details: [docs/v2-system-requirements.md](../docs/v2-system-requirements.md).

### 1. Credentials

DeepMedChem issues one AWS access key and one licence key (`DMCH-…`). The AWS
key's only right is to assume the read-only role `cheese-onprem-pull`, which
pulls the images and reads the libraries.

#### Your AWS profile

On the workstation you run `kubectl` and `helm` from:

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

The key alone cannot call ECR or S3: always use the role profile.

#### The three Secrets

| Secret | Holds | Read by |
|---|---|---|
| `cheese-aws-credentials` | the raw AWS key | release sync Job (and the [pull refresher](docs/image-pulls.md#option-3-the-example-cronjob), if you use it) |
| `cheese-ecr-pull` | an ECR token from the **assumed role**; expires after 12 h | every image pull: keep it fresh, [docs/image-pulls.md](docs/image-pulls.md) |
| `dmch-license-key` | the `DMCH-…` licence key, never a `DMCH-PP-…` partner token | licence agent |

Secrets are read with `read -rs`: never on screen or in shell history.

```bash
kubectl create namespace cheese

read -rs -p 'AWS access key id: ' AKID; echo; read -rs -p 'AWS secret access key: ' SECRET; echo
kubectl -n cheese create secret generic cheese-aws-credentials \
  --from-literal=AWS_ACCESS_KEY_ID="$AKID" --from-literal=AWS_SECRET_ACCESS_KEY="$SECRET"
unset AKID SECRET

kubectl -n cheese create secret docker-registry cheese-ecr-pull \
  --docker-server=815935788477.dkr.ecr.us-east-1.amazonaws.com --docker-username=AWS \
  --docker-password="$(aws ecr get-login-password --profile dmch-cheese --region us-east-1)"

read -rs -p 'Licence key (DMCH-…): ' LICKEY; echo
kubectl -n cheese create secret generic dmch-license-key --from-literal=licenseKey="$LICKEY"
unset LICKEY
```

⚠️ **The pull Secret expires after 12 hours**, and the next pod reschedule fails
with `ImagePullBackOff`. Before you go live, mirror the images, refresh the
Secret with your tooling, or apply the tested CronJob:
[docs/image-pulls.md](docs/image-pulls.md).

### 2. Your values

Start from `charts/cheese/values-minimal.yaml` and put your answers in a file of
your own. `values.yaml` is the reference for every key.

```yaml
# my-site.yaml
data:
  existingClaim: cheese-data             # your PVC; or "" and deployment.storage.{className,size}
deployment:
  target: aws                            # aws (gp3/efs-sc, alb) | local (single node, nginx): class defaults
platform:
  libraries:                             # database_ids from the release notes
    mcule-aa-in-stock: { enabled: true }
    vast-2026-h2: { enabled: true }
  resources:                             # release notes' peak + 4 GiB; request = limit; 32Gi = full set (node ≥ 48 GiB)
    requests: { cpu: "4", memory: 32Gi }
    limits:   { memory: 32Gi }
releaseSync:
  bucket: <bucket from your onboarding pack>   # required; the chart names none
  prefix: ""                             # the bucket root
licensingAgent:
  enabled: true
  secret: { existingSecret: dmch-license-key }
  image:
    digest: sha256:<agent digest from your onboarding pack>   # pin it: the default tag `latest` moves
platformUi:
  ingress:
    className: nginx                     # your ingress class; "" = deployment.target default
    hosts: [cheese.example.com]
    tls: [{ secretName: cheese-tls, hosts: [cheese.example.com] }]
networkPolicy:
  ingressFrom:                           # your ingress controller's pods
    - namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: ingress-nginx } }
    # ALB in IP mode: - ipBlock: { cidr: 10.0.0.0/16 }   (your VPC CIDR)
onprem:                                  # only for a mirror: docs/image-pulls.md
  registry: 815935788477.dkr.ecr.us-east-1.amazonaws.com
  pullSecret: cheese-ecr-pull
```

Memory sizing: [docs/v2-system-requirements.md](../docs/v2-system-requirements.md).

### 3. Install

The chart is in the same registry as the images, one tag per release:

```bash
aws ecr get-login-password --profile dmch-cheese --region us-east-1 \
  | helm registry login 815935788477.dkr.ecr.us-east-1.amazonaws.com --username AWS --password-stdin
helm install cheese oci://815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/cheese/charts/cheese --version <release> \
  -n cheese -f values-minimal.yaml -f my-site.yaml --timeout 2h
```

Given the package as a file: `helm install cheese ./cheese-<release>.tgz …`, and
`tar -xzOf cheese-<release>.tgz cheese/values-minimal.yaml > values-minimal.yaml`.
Keep `--timeout 2h` on every install and upgrade: Helm's 5-minute default also
limits the sync hook on upgrades.

### 4. Watch it come up

```bash
kubectl -n cheese get pods -w
kubectl -n cheese logs -f job/cheese-release-sync-install          # fetch / ok per folder, then exit 0
kubectl -n cheese logs -f deploy/cheese-platform -c wait-for-data  # waits for every manifest
kubectl -n cheese logs -f deploy/cheese-platform -c platform       # loading …, then "onprem_search_only_ready libraries=N"
kubectl -n cheese logs -f deploy/dmch-licensing-agent -c agent     # "license file renewed: expires …"
```

| Stage | Expect | Normal duration |
|---|---|---|
| licence agent 1/1 | activation, first licence file. Until it exists the API container exits with `No license found` and restarts, usually once | < 1 min |
| sync Job | `identity: …assumed-role/cheese-onprem-pull/…`, then `fetch` / `ok` per library and the model | your bandwidth: ~60 GiB for the full set |
| `wait-for-data` | exits when every manifest's sha256 matches | ends with the sync |
| `platform` Running, not Ready | `/health/ready` answers 503 while libraries load | minutes for small sets, ~30 min for the full set |
| `platform` Ready | `/health/ready` 200, every library `loaded` | |

The startup probe allows 2 h. **Do not restart a warming pod**: it starts over.

### 5. Verify

```bash
kubectl -n cheese get pods                                        # all Ready; sync Job Completed
kubectl -n cheese exec deploy/cheese-platform -c platform -- python -c \
  "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health/ready').read().decode())"
kubectl -n cheese exec deploy/cheese-platform -c platform -- \
  python -c "import entrypoint; entrypoint.main()" verify-license   # ✅ Valid license (license key, Kubernetes cluster, …)
kubectl -n cheese logs deploy/dmch-licensing-agent -c agent --tail=5   # license file renewed: expires …
curl -s https://cheese.example.com/health                         # {"status":"ok"}
```

A search per library, through the API:

```bash
kubectl -n cheese port-forward svc/cheese-platform 8000:8000 &
curl -s http://127.0.0.1:8000/api/v2/catalog | head -c 400; echo
for db in mcule-aa-in-stock vast-2026-h2; do                       # your database_ids
  curl -s -X POST http://127.0.0.1:8000/api/v2/search -H 'Content-Type: application/json' \
    -d "{\"query_smiles\":\"c1ccc(cc1)C(=O)N\",\"database_id\":\"$db\",\"limit\":3}" | head -c 300; echo
done
kill %1
```

The API has no egress (on a network plugin that enforces policies):

```bash
kubectl -n cheese exec deploy/cheese-platform -c platform -- python -c \
  "import socket; socket.create_connection(('1.1.1.1', 443), 4)"   # must time out
```

The [Python SDK](https://github.com/Deep-MedChem/deepmedchem-python) takes the
API's base URL; publish it with `platform.ingress`, behind your authentication.

## Upgrade and rollback

```bash
aws ecr get-login-password --profile dmch-cheese --region us-east-1 \
  | helm registry login 815935788477.dkr.ecr.us-east-1.amazonaws.com --username AWS --password-stdin
helm upgrade cheese oci://815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/cheese/charts/cheese --version <new release> \
  -n cheese -f values-minimal.yaml -f my-site.yaml --timeout 2h    # the new release's values-minimal.yaml
```

1. A `pre-upgrade` hook Job fetches the library folders the new release needs
   and the volume lacks, and checks each manifest's sha256. Helm changes nothing
   else until it succeeds.
2. If the hook fails (download, wrong hash, unsigned release), the upgrade fails
   and the running API keeps serving the old set.
3. The API restarts on the new set. With `platform.strategy: Recreate` (default)
   it is unavailable during warm-up. `RollingUpdate` keeps the old pod serving
   until the new one is ready, but needs memory for two pods on the node.
4. Rollback: `helm history cheese -n cheese`, then
   `helm rollback cheese <revision> -n cheese --timeout 2h`. Upgrades never delete a
   release folder: size the volume for the current and the previous release, and
   remove old folders under `releases/` by hand when you no longer need them.

Adding a library: enable it in `my-site.yaml` and `helm upgrade` to the same
version. Only that library is fetched.

## Rotate the AWS key

DeepMedChem issues a new key, then deactivates the old one once you confirm.

```bash
# 1. ~/.aws/credentials: the new key under [pharmaco]; then
aws sts get-caller-identity --profile dmch-cheese                   # assumed-role/cheese-onprem-pull/…
# 2. the sync Secret
read -rs -p 'AWS access key id: ' AKID; echo; read -rs -p 'AWS secret access key: ' SECRET; echo
kubectl -n cheese create secret generic cheese-aws-credentials --dry-run=client -o yaml \
  --from-literal=AWS_ACCESS_KEY_ID="$AKID" --from-literal=AWS_SECRET_ACCESS_KEY="$SECRET" | kubectl apply -f -
unset AKID SECRET
# 3. the pull Secret: your refresher, or the CronJob once
kubectl -n cheese create job --from=cronjob/ecr-refresh ecr-refresh-rotate
# 4. a sync with the new key: every folder "present"
helm upgrade cheese <same chart and version> -n cheese -f values-minimal.yaml -f my-site.yaml --timeout 2h
```

Without the CronJob, recreate `cheese-ecr-pull` as in [The three Secrets](#the-three-secrets)
(`kubectl -n cheese delete secret cheese-ecr-pull` first).

## Configuration notes

| Topic | Setting |
|---|---|
| Storage | `data.existingClaim` (yours) or `deployment.storage` (chart-provisioned, kept on `helm uninstall`). `data.stateClaim` puts the licence state on a separate claim. Layout and air-gapped seeding: [docs/pvc-data-runbook.md](docs/pvc-data-runbook.md) |
| Library source | `releaseSync.bucket` (required, from DeepMedChem), `.region`; the Job reads `releases/<db>/<release>/` and `models/<id>/<release>/` in place from the bucket root (`.prefix` if a mirror nests them). `.endpointUrl` for an S3-compatible mirror (then `.roleArn: ""` and the mirror's key in the Secret). `releaseSync.enabled: false` if you fill the volume yourself |
| Licence | the licence agent, a cluster licence file (`platform.licence.clusterBound`) or, for a first test, a one-node licence file: [docs/licensing-agent.md](docs/licensing-agent.md) |
| Images | `onprem.registry` (a mirror), `onprem.pullSecret`: [docs/image-pulls.md](docs/image-pulls.md); per component `image.digest` (support override). `image.tag` only for an unreleased chart |
| Network | `networkPolicy.ingressFrom` = your ingress controller (default: namespace `ingress-nginx`; ALB in IP mode: an `ipBlock` with the VPC CIDR). `networkPolicy.enabled: false` to manage policies yourself |
| API for the Python SDK | `platform.ingress` (off). The API is keyless: publish it only behind your own authentication (ALB OIDC, nginx `auth-url`, IP allow-list) |
| SSO for the UI | your ingress controller's authentication annotations on `platformUi.ingress.annotations` |
| Memory | `platform.resources`: memory request must equal the limit (the render enforces it), so the API is the last pod evicted. Default 32Gi (full set, node ≥ 48 GiB) |
| Warm cache | `platform.cache.type: pvc` keeps the model snapshot and indexes across restarts; requires `strategy: Recreate` |
| Replicas | `platform.replicas` (default 1). Each replica needs `platform.resources`. Across nodes: a licence that does not pin a node (licence key or cluster licence file), and the data claim (and the state claim, with the agent) readable on each node: `ReadWriteMany` or `ReadOnlyMany` |
| Pod Security | Everything fits `baseline`. `restricted` fits except the root init containers that hand a folder to the service user (release sync, licence agent, cache PVC). Disable them (`releaseSync.prepareDataDir`, `licensingAgent.prepareDataDir.enabled`) if you prepare the folders yourself. A one-node licence file mounts the node's `/etc/machine-id`, which needs `privileged`; the other licences mount nothing from the host |

## Air-gapped clusters

Follow [docs/airgap.md](docs/airgap.md): images by digest into your registry, libraries from
the core bundle onto your volume, a licence file bound to the cluster.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ImagePullBackOff` hours or days after install | the ECR token expired (12 h) | now: recreate `cheese-ecr-pull`; then [docs/image-pulls.md](docs/image-pulls.md) |
| `ImagePullBackOff` at install, `403` / `denied` | pull Secret made with the raw key, not the role profile | recreate it with `--profile dmch-cheese` |
| sync Job: `the pull role was not assumed`, `download of … failed`, `AccessDenied` | wrong or deactivated key; a library your key does not cover; wrong `bucket` / `prefix` | `aws sts get-caller-identity --profile dmch-cheese`; check the bucket and `prefix: ""`; else contact DeepMedChem |
| sync Job: `manifest sha256 … the release says …` | a folder on the volume, or the source, does not match the release | never edit release folders; contact DeepMedChem |
| sync Job: `is not signed (no manifest.sig)` | incomplete release data at the source | stop; contact DeepMedChem |
| licence errors (fingerprint, product, `409`, `401`, `403 … kube-system`, server unreachable) | | [docs/licensing-agent.md](docs/licensing-agent.md#when-it-goes-wrong) |
| `platform` Running, `/health/ready` 503 for long | warm-up (~30 min for the full set) | wait; worry only past the 2 h startup probe |
| `platform` `OOMKilled`, restarts in warm-up | memory below the libraries' peak | raise `platform.resources` (request = limit); check node allocatable |
| `platform` `Pending` | no node with that much free memory, or the RWO volume is on another node | `kubectl -n cheese describe pod -l app.kubernetes.io/component=platform`; bigger node or RWX |
| the no-egress check connects | the network plugin ignores NetworkPolicy | enable enforcement (EKS: VPC CNI network policy) |
| `helm install`/`upgrade`: `unauthorized` or `403` from the registry | Helm's registry login expired (12 h) | run the `helm registry login` from [3. Install](#3-install) again |
| UI 502/504 on long searches; `helm` timeout | ingress read timeout; Helm's 5-minute default | controller timeout ≥ 600 s; `--timeout 2h` |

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
  charts/cheese/            the chart; values.yaml (reference), values-minimal.yaml, values-offline.yaml, values-quickstart.yaml
  scripts/                  offline package, image transfer, data import, site check, support bundle
  tests/render.sh           lint, renders, kubeconform and render-guard tests (CI: k8s-chart workflow)
  docs/                     architecture, data volume, image pulls, licensing, production checklist, partner deployment, air-gapped install
  local-dev/                kind test cluster (cluster config, image and ingress scripts)
  manifests/offline/        air-gapped site values, data claim and egress examples
  manifests/base/           namespace and image-pull Secret examples
  manifests/ecr-refresh/    CronJob that renews the image pull Secret
```

A released chart contains `charts/cheese/release.yaml` (format `onprem-release/1`).
Without it (a git checkout),
set `platform.image.tag`, `platformUi.image.tag` and a `release:` block in your
values, as `values-quickstart.yaml` does.

## Teardown

```bash
helm uninstall cheese -n cheese
kubectl -n cheese delete pvc cheese-data-pvc   # only if you mean to delete the libraries; the chart keeps it
```
