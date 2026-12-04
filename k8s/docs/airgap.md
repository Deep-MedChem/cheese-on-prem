# Install CHEESE on a disconnected cluster

The licence is a file bound to your cluster: the search API may run on any node, and no CHEESE pod
needs the internet. Nodes pull only from your registry. For a first test on a single node, see
[One-node trial](#one-node-trial).

DeepMedChem supplies the selected library and model media, two private OCI image layouts and a Kubernetes kit, and separately the transfer location, the database releases, checksums for the kit, chart, release file and core manifest, and the licence file. Your Artifactory credentials and cluster credentials stay with your team.

These media hold only the stock catalogues you selected and the model. Synthon libraries are never delivered as readable files: they arrive separately as encrypted `.dmch` packages with the protected add-on, see [cluster-install/README.md](cluster-install/README.md).

| Host | Needs |
|---|---|
| Connected (to export the images yourself, or to download the PyYAML wheel) | AWS CLI and [crane](https://github.com/google/go-containerregistry) for the export, Python 3.9+ with PyYAML |
| Site | kubectl, Helm, crane, Python 3.9+ with PyYAML |

PyYAML is needed by `transfer-images` only. Without a site package mirror, carry the wheel for the
site host's Python: `pip download --only-binary=:all: --no-deps pyyaml -d wheels` on a matching
connected host, then `python3 -m venv ~/cheese-venv && . ~/cheese-venv/bin/activate` and
`pip install --no-index wheels/*.whl` on the site host.

The application containers run unprivileged and mount nothing from the host. The optional import
Job mounts the media folder from one node (`hostPath`), which Pod Security `baseline` and
`restricted` refuse: have the cluster administrator approve it for that node and path, or have the
storage administrators populate the PVC directly and skip the Job.

## 1. Check the package and write your values

```bash
echo "<package sha256>  cheese-k8s-2026.12.0.tar.gz" | sha256sum -c -
tar -xzf cheese-k8s-2026.12.0.tar.gz && cd cheese-k8s-2026.12.0 && sha256sum -c --quiet SHA256SUMS
kubectl get nodes -L kubernetes.io/hostname
cp site.example.yaml site.yaml                # registry, libraries, import node, Kubernetes API addresses
CHART=(cheese cheese-2026.12.0.tgz -n cheese -f values-offline.yaml -f site.yaml)
KUBE_VERSION=$(kubectl version -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["serverVersion"]["gitVersion"])')
helm template "${CHART[@]}" --kube-version "$KUBE_VERSION" > rendered.yaml   # the data pins the import reads
```

The chart refuses to render until `networkPolicy.apiServer.egressTo` in `site.yaml` lists the
Kubernetes API addresses: the two commands under [Cluster licence](#cluster-licence) print them.
Every command below uses `CHART` and `rendered.yaml`. Render again whenever `site.yaml` or the
chart changes. Memory sizing is in the release notes; set `platform.resources` in `site.yaml`,
with the memory request equal to the memory limit (the chart refuses to render otherwise).

## 2. Mirror the images

The OCI layouts normally arrive with the media: go to the import command. If you have pull access to DeepMedChem's registry instead, export them on a connected host with your read-only profile:

```bash
aws ecr get-login-password --profile dmch-cheese --region us-east-1 \
  | crane auth login 815935788477.dkr.ecr.us-east-1.amazonaws.com -u AWS --password-stdin
./transfer-images export --registry 815935788477.dkr.ecr.us-east-1.amazonaws.com \
  --release release.yaml --release-sha256 <release.yaml sha256> --media images
```

`--registry` on the site host equals `onprem.registry`. The transfer pulls and pushes OCI layouts by
digest and fails unless the registry serves the release digest; repeat it after an error. Carry
`images/` and the core bundle in. On the site host:

```bash
crane auth login registry.example.com -u <site-push-user> --password-stdin < /private/push-token
./transfer-images import --registry registry.example.com/cheese \
  --release release.yaml --release-sha256 <release.yaml sha256> --media images
```

If your registry uses a private CA, the site host and every node must trust it. On the host,
add it to the system store or set `SSL_CERT_FILE`. On containerd nodes:

```toml
# /etc/containerd/certs.d/registry.example.com/hosts.toml
server = "https://registry.example.com"
[host."https://registry.example.com"]
  ca = "/etc/containerd/certs.d/registry.example.com/ca.crt"
```

## 3. Prepare the namespace

```bash
kubectl create namespace cheese
kubectl -n cheese apply -f default-deny-egress.yaml
# Use a dedicated Docker config containing only the site's read-only robot credential.
kubectl -n cheese create secret generic cheese-registry --type=kubernetes.io/dockerconfigjson \
  --from-file=.dockerconfigjson=/private/site-pull-config.json
cp data-pvc.example.yaml data-pvc.yaml        # edit storageClassName and size before applying
kubectl -n cheese apply -f data-pvc.yaml      # your edited data-pvc.example.yaml
```

The volume must be readable on every node the API may run on. Its layout, also used by Docker
installs, is `releases/<database_id>/<release_id>/` and `models/<manifest sha256>/`.

## 4. Import the data

Extract the core bundle, or just `SHA256SUMS`, `payload/models` and the `payload/releases`
folders you selected (and `sdk` for the [Python SDK](#python-sdk-optional)). Nothing on the media is executed.
The bundle holds the selected stock catalogues and the model only, no synthon libraries.

**With a Job**, when the bundle is in a folder on one node (here `/srv/cheese-core`). Name that
node in `site.yaml` as `offline.importNode`:

```bash
kubectl -n cheese create configmap cheese-import --from-file=import-offline-data \
  --from-file=rendered.yaml --dry-run=client -o yaml | kubectl -n cheese apply -f -
JOB=$(helm template "${CHART[@]}" --kube-version "$KUBE_VERSION" --set offline.importMedia=/srv/cheese-core \
  --set offline.trustedDigest=<core digest> --show-only templates/offline-import.yaml \
  | kubectl -n cheese create -f - -o name)
until kubectl -n cheese logs -f "$JOB"; do sleep 5; done   # repeats until the container starts; if it never does: kubectl -n cheese get events
kubectl -n cheese wait --for=condition=complete "$JOB" --timeout=1m
```

The Job runs as uid 10001. Storage that ignores `fsGroup` (hostPath, local-path, most NFS) needs
its root owned by 10001 first.

**On a host** that has the volume mounted:

```bash
./import-offline-data --rendered rendered.yaml --media /srv/cheese-core \
  --data /mnt/cheese-data --trusted-digest <core digest>
```

| Output | Meaning |
|---|---|
| `ok` | copied, read back, matches `SHA256SUMS`, then put in place by one rename |
| `present` | already there; every file verified again |
| `ERROR` | that folder was not installed, or an existing one differs. Fix the media and repeat the same command. An existing folder is never changed |
| `ERROR: another import is writing` | nothing was touched. Wait for the running import, then repeat the command |

Run imports for one volume from one host at a time: the lock on the volume root holds between
Jobs and host runs on that host, not necessarily between NFS clients. Links below the volume
root are refused, so `releases`, `models` and the folders in them must be real directories.

## 5. Licence

### Cluster licence

One file for the whole cluster, valid until the date in the file. It is bound to the UID of the
`kube-system` namespace. Send DeepMedChem this cluster ID:

```bash
kubectl get namespace kube-system -o jsonpath='{.metadata.uid}{"\n"}'
```

The API checks that ID through the Kubernetes API when it starts and once a day. It must reach the
API at start. If a later check cannot reach it, the API keeps serving for up to 7 days and
retries hourly. List the API's addresses for the NetworkPolicy:

```bash
kubectl -n default get service kubernetes -o jsonpath='{.spec.clusterIP}{"\n"}'
kubectl -n default get endpointslices -l kubernetes.io/service-name=kubernetes \
  -o jsonpath='{range .items[*].endpoints[*]}{.addresses[0]}{"\n"}{end}'
```

List both kinds: many network plugins see the API server's own address and port (often 6443),
not the Service address. A managed control plane (EKS, AKS, GKE) replaces its API server addresses
without notice: list the control-plane subnet there instead, or the API loses the check when they
change. In `site.yaml`:

```yaml
platform:
  licence: { clusterBound: true }
networkPolicy:
  apiServer:
    egressTo:                       # the addresses above, one /32 each, or the control-plane subnet
      - ipBlock: { cidr: 10.96.0.1/32 }
      - ipBlock: { cidr: 172.18.0.2/32 }
    # egressPorts: [443, 6443]      # the default; add the API server's port if it differs
offline:
  importNode: node-1                # for the import Job (step 4): the node holding the media
```

What the chart adds: a ServiceAccount `cheese-platform` whose token is mounted in the API pod, and a Role in
`kube-system` that allows only `get` on the `kube-system` Namespace. If you may not create Roles
there, set `platform.rbac.scope: cluster` for a ClusterRole with the same single rule, or
`platform.rbac.create: false` and grant it yourself. The API gets egress to `egressTo` only. With
Cilium, an `ipBlock` does not match the API server: add a CiliumNetworkPolicy for the API pods
with `toEntities: [kube-apiserver]`.

Save the returned file without editing it, then:

```bash
kubectl -n cheese create secret generic cheese-offline-license \
  --from-file=license.json=<file> --dry-run=client -o yaml | kubectl -n cheese apply -f -
```

**Renewal:** the API log warns 30 days before the file ends. Repeat the last command with the new
file, then `kubectl -n cheese rollout restart deploy/cheese-platform`. The API is unavailable
while its libraries load. A rebuilt cluster has a new ID and needs a new file; a cluster restored
from an etcd backup keeps its ID.

`platform.replicas` may be more than 1. Replicas on different nodes each need the memory in
`platform.resources`, and the data volume must be readable on all of those nodes
(`ReadWriteMany` or `ReadOnlyMany`).

### One-node trial

For a first test, DeepMedChem can issue a file for a single node instead. The API then runs only on
that node, with one replica. If the node is drained, replaced or reinstalled, the API does not
start until a file for its new node is installed. Use it to evaluate, not to run CHEESE.

In `site.yaml`, remove `platform.licence`, `networkPolicy.apiServer` and `offline.importNode`,
and pin the node:

```yaml
platform:
  nodeSelector:
    kubernetes.io/hostname: node-1  # the licensed node; it also holds the media for step 4
```

The API then mounts the node's `/etc/machine-id` read-only (`hostPath`) and has no egress, and so
does the identity Job below: like the import Job, both need the `hostPath` approved for that node
and path. Render again (step 1), then read the node's identity and send it to DeepMedChem:

```bash
JOB=$(helm template "${CHART[@]}" --kube-version "$KUBE_VERSION" --set offline.identityProbe=true \
  --show-only templates/offline-identity.yaml | kubectl -n cheese create -f - -o name)
kubectl -n cheese wait --for=condition=complete "$JOB" --timeout=30m
kubectl -n cheese logs "$JOB"
```

Store the returned file in the same Secret as above. A replaced or reinstalled node has a new
identity: change `nodeSelector` in `site.yaml`, render, read the identity again, store the new
file and run `helm upgrade "${CHART[@]}" --wait --timeout 2h`.

**To move to the cluster licence**, remove `platform.nodeSelector` from `site.yaml` and set it as
in [Cluster licence](#cluster-licence). Render, store the new file and run the same `helm upgrade`.
With the `nodeSelector` left in, the API stays on that one node.

## 6. Install and verify

```bash
helm install "${CHART[@]}" --wait --timeout 2h
kubectl -n cheese rollout status deploy/cheese-platform --timeout=2h
kubectl -n cheese exec deploy/cheese-platform -c platform -- \
  python -c "import entrypoint; entrypoint.main()" verify-license   # ✅ Valid license (…); fails otherwise
kubectl -n cheese port-forward svc/cheese-platform-ui 3000:3000 &   # http://127.0.0.1:3000
./verify-site http://127.0.0.1:3000 mcule-aa-in-stock=2026-08-01.2 vast-2026-h2=2026-h2.3   # your libraries
# Expect a timeout or refusal; use a test endpoint known to be reachable from an unrestricted control pod.
kubectl -n cheese exec deploy/cheese-platform -c platform -- python -c \
  "import socket; socket.create_connection(('<site-test-endpoint-IP>', 443), 4)"
```

The API reaches only the Kubernetes API (one-node trial: nothing). The UI reaches the API and
cluster DNS; configure cluster DNS not to forward outside the site if your policy requires it. To
publish the UI, create a TLS Secret (`kubectl -n cheese create secret tls cheese-tls --cert=… --key=…`)
and set in `site.yaml`:

```yaml
platformUi:
  ingress: { enabled: true, className: nginx, hosts: [cheese.example.com], tls: [{ secretName: cheese-tls, hosts: [cheese.example.com] }] }
networkPolicy:
  ingressFrom: [{ namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: ingress-nginx } } }]
```

## Python SDK (optional)

The core bundle carries the SDK as wheels in `sdk/wheelhouse`, checked by the bundle's
`SHA256SUMS`: carry that folder in with the media. The wheels are for Linux x86-64 and
CPython 3.11, with its `venv` module. Nothing is downloaded:

```bash
WHEELS=/srv/cheese-core/sdk/wheelhouse
(cd "$WHEELS" && sha256sum --check --strict --quiet SHA256SUMS)
python3.11 -m venv ~/cheese-sdk
~/cheese-sdk/bin/pip install --no-index --require-hashes --find-links "$WHEELS" -r "$WHEELS/requirements.lock"
```

Use the origin your users open in the browser: the UI serves the API under `/api/v2`, behind
the same site authentication.

```python
from deepmedchem import Client

with Client(api_url="https://cheese.example.com") as cheese:
    print([library["database_id"] for library in cheese.catalog()["libraries"]])
    hits = cheese.search("NC(Cc1ccccc1)C(=O)O", database="mcule-aa-in-stock", limit=5)
```

Name the `database`: a search without one skips in-stock catalogues unless you pass
`include_catalogues=True`, and answers "No database supports this request" when nothing else is
installed.

For a shared Jupyter server, `./install-notebook-kernel "$WHEELS" /opt/cheese-kernel/bin/python
/opt/jupyter https://cheese.example.com` installs the SDK into that CPython 3.11 environment
(it needs `ipykernel`) and registers the kernel **CHEESE (on-prem)**; notebooks then use
`Client(on_prem=True)`.

## Update and roll back

1. Check and unpack the new package. Copy `site.yaml` into it and set `CHART` again (step 1).
2. Repeat steps 2 and 4. New folders appear beside the old ones, which keep serving.
3. `helm upgrade "${CHART[@]}" --wait --timeout 2h`, then verify as in step 6.

Helm alone selects the version: `helm rollback cheese <revision> -n cheese --wait --timeout 2h` returns
to the previous images and data. Keep the previous release's folders and images until you no
longer need it; nothing deletes them. Adding a library is the same without step 1.

## Check for updates

`check-updates` asks DeepMedChem's licensing service whether a newer CHEESE version or library
release exists. It only reports: it downloads nothing and changes nothing. The site cannot reach
the service, so run it from the unpacked kit on any connected workstation with Python 3.9+:

```bash
./check-updates --key-file /private/licence-key     # or: --key-file - to read the key from standard input
```

It sends your licence key (`DMCH-…`), the kit's version and the library releases in `release.yaml`.
If you installed fewer libraries, name them: `--library vast-2026-h2=2026-h2.3`, once for each.
It prints the newer version with its note, the libraries with a newer release and the new
libraries. Exit status: 0 up to date, 10 an update is available, 1 error.

Diagnostics and usage counts: `./support-bundle`, see [support.md](support.md).
