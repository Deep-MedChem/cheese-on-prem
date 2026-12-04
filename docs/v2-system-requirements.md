# CHEESE V2 — system requirements <kbd>📦 v2 offline</kbd> <kbd>☸️ k8s</kbd>

**Installing a protected Kubernetes delivery?** Use the [protected cluster sizing table](../k8s/docs/cluster-install/README.md#prepare-the-site). Its API holds decrypted libraries in non-swapping memory. The reference measurements below cover the ordinary V2 bundle.

What a host or cluster needs to run CHEESE V2, and how to size it for the
libraries you install. The release notes of each release give its exact library
sizes and measured memory; the figures below are the reference measurements.

## Quick answer

| | Single host (offline bundle) | Kubernetes cluster |
|---|---|---|
| CPU | 8 vCPU, x86-64 | 8 vCPU for the API pod, x86-64 nodes |
| Memory, full library set | 32 GiB minimum, **48 GiB recommended** | API pod **32Gi** (request = limit), on a node with **≥ 48 GiB** |
| Disk | **200 GiB** free under the install prefix | data volume **≥ 120 GiB** + ~30 GiB free node ephemeral storage |
| Network | none | outbound HTTPS to the hosts listed below |
| Software | Linux, bash, coreutils, Docker Engine with compose v2 | Kubernetes ≥ 1.28, Helm 3 or 4, an ingress controller, a CNI that enforces NetworkPolicy |

A smaller library selection needs less memory and disk: see
[Sizing your selection](#sizing-your-selection).

## Reference measurements

Full library set of release 2026.12 (14 libraries: 8 synthon spaces and 6
in-stock catalogues), 8 vCPU / 32 GiB host, no swap:

| Measure | Value |
|---|---|
| Libraries on disk | 59 GiB |
| Offline bundle | 61 GiB |
| API peak memory | 27.5 GiB (22.4 GiB process memory + file cache) |
| UI memory | < 200 MiB |
| First start until ready | ~32 min |
| Restart with a warm file cache | ~3 min |

Seven libraries (5 synthon spaces, 2 in-stock catalogues), 8 vCPU / 32 GiB:

| Measure | Value |
|---|---|
| API memory | 22.5 GiB ready, 24 GiB after searches |
| Start until ready | 12–18 min |
| Similarity search, 100 hits, one library | 0.1–0.8 s catalogue, 4–10 s synthon space |
| Shape search, 100 hits, one library | 4.5–6.6 s catalogue, 4–28 s synthon space |
| Substructure search, 100 hits, one library | 0.1–1.2 s (up to ~6 s in the largest space) |
| Five users, each searching all seven libraries in turn | 54–56 s each, no errors |

Libraries load into memory at start and stay there. Memory grows with the
libraries you enable, not with the number of users.

## Sizing your selection

- **Memory:** take the measured peak for your selection from the release notes
  and add 4 GiB. Below that the API is killed out of memory during start or
  under load. Do not rely on swap.
- **Disk:** libraries are immutable folders. An update downloads only the
  libraries that changed, and the previous release's folders stay for rollback.
  Plan for twice the size of your selection.
- **Start time:** the first start reads every library from disk, so it grows
  with your selection and with disk speed (the full set took ~32 min on cloud
  block storage). Restarts are much faster while the file cache is warm.

## Single host (offline bundle) <kbd>📦 v2 offline</kbd>

| | |
|---|---|
| OS | Linux x86-64, bash, coreutils; `curl` only for `cheese v2 fetch` |
| Container runtime | Docker Engine with the compose v2 plugin |
| CPU / memory | see the table above |
| Disk | the bundle you install plus room for the next one during an update: 2 × bundle size + ~20 GiB for Docker. 200 GiB for the full set |
| Network | none; the bundle carries everything |
| Ports | UI and API listen on the loopback address only; publish them through your own reverse proxy |

Install: [v2-offline.md](v2-offline.md).

## Kubernetes cluster <kbd>☸️ k8s</kbd>

| | |
|---|---|
| Kubernetes | ≥ 1.28 |
| Helm | 3 or 4 |
| Nodes | x86-64 (the images are `linux/amd64` only) |
| API pod | one replica; memory request = limit = your selection's peak + 4 GiB (32Gi for the full set). The node must have that much **allocatable** memory: a 32 GiB node cannot schedule a 32Gi pod, so use ≥ 48 GiB nodes for the full set |
| Data volume | one `ReadWriteOnce` volume, ≥ 2 × your selection (≥ 120 GiB for the full set). The API mounts it read-only |
| Node ephemeral storage | ~30 GiB free: images (~3.5 GB), the structure-index cache (up to 20 GiB) and scratch space |
| Ingress | any ingress controller; only the UI is exposed by default |
| Network policy | a CNI that enforces NetworkPolicy (Calico, Cilium, EKS VPC CNI with network policy on). Without it the API's "no outbound network" rule is not enforced |

**Outbound HTTPS (443) the cluster needs.** Nothing else leaves the cluster; the
search API itself has no outbound network.

| From | To | Why |
|---|---|---|
| nodes (image pulls) | `815935788477.dkr.ecr.us-east-1.amazonaws.com`, `*.s3.us-east-1.amazonaws.com` | images; ECR serves layers from S3 |
| nodes (image pulls) | `public.ecr.aws` | the `aws-cli` image of the library sync Job |
| library sync Job | `s3.us-east-1.amazonaws.com`, `*.s3.us-east-1.amazonaws.com`, `sts.amazonaws.com` | download libraries and the model |
| licence agent | `licensing.deepmedchem.com`, the Kubernetes API | daily licence renewal (not needed with an offline licence file) |
| your workstation | `815935788477.dkr.ecr.us-east-1.amazonaws.com` | the Helm chart, if you pull it rather than receive the package |

Install: the Helm chart under [k8s/](../k8s/).

## Verify before you install

```bash
# host or node: CPU architecture, cores, memory, disk
uname -m                      # x86_64
nproc                         # >= 8
free -g                       # total >= your selection's peak + 4
df -h <install prefix>        # free >= 2 x your selection

# cluster: version, allocatable memory per node
kubectl version
kubectl get nodes -o custom-columns=NAME:.metadata.name,ARCH:.status.nodeInfo.architecture,MEM:.status.allocatable.memory,CPU:.status.allocatable.cpu
```
