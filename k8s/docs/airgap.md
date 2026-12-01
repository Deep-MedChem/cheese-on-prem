# Install CHEESE on a disconnected cluster

The search API runs on one node, which the licence is bound to. Nodes pull only from your
registry, and no CHEESE pod needs the internet.

DeepMedChem supplies the selected library and model media, two private OCI image layouts, and a Kubernetes kit. One customer handoff item holds the transfer location, database releases, independent checksums for the kit, chart, release file and core manifest, and the node-bound licence when issued. Your Artifactory credentials and cluster credentials stay with your team.

| Host | Needs |
|---|---|
| Connected | AWS CLI, [crane](https://github.com/google/go-containerregistry), Python 3.9+ with PyYAML |
| Site | kubectl, Helm, crane, Python 3.9+ with PyYAML |

PyYAML is needed by `transfer-images` only. Without a site package mirror, carry the wheel for the
site host's Python: `pip download --only-binary=:all: --no-deps pyyaml -d wheels` on a matching
connected host, then `python3 -m venv ~/cheese-venv && . ~/cheese-venv/bin/activate` and
`pip install --no-index wheels/*.whl` on the site host.

The namespace must admit `hostPath` volumes: the API mounts the node's `/etc/machine-id`
read-only, and the import Job the media folder. Pod Security `baseline` and `restricted`
refuse both. Have the cluster administrator approve narrowly scoped access for the designated worker and paths. The application containers themselves run unprivileged. The host-mounted import Job is optional when storage administrators can populate the PVC directly.

## 1. Check the package and write your values

```bash
echo "<package sha256>  cheese-k8s-2026.12.0.tar.gz" | sha256sum -c -
tar -xzf cheese-k8s-2026.12.0.tar.gz && cd cheese-k8s-2026.12.0 && sha256sum -c --quiet SHA256SUMS
kubectl get nodes -L kubernetes.io/hostname
cp site.example.yaml site.yaml                # registry, licensed node, libraries
CHART=(cheese cheese-2026.12.0.tgz -n cheese -f values-offline.yaml -f site.yaml)
KUBE_VERSION=$(kubectl version -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["serverVersion"]["gitVersion"])')
helm template "${CHART[@]}" --kube-version "$KUBE_VERSION" > rendered.yaml   # the data pins the import reads
```

Every command below uses `CHART` and `rendered.yaml`. Render again whenever `site.yaml` or the
chart changes. Memory sizing is in the release notes; set `platform.resources` in `site.yaml`,
with the memory request equal to the memory limit (the chart refuses to render otherwise).

## 2. Mirror the images

DeepMedChem normally exports the OCI layouts on its connected staging host. If the layouts arrived with the media, go directly to the import command. For a vendor-side export, use the authorized read-only ECR profile:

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

The volume must be readable on the licensed node. Its layout, also used by Docker installs, is
`releases/<database_id>/<release_id>/` and `models/<manifest sha256>/`.

## 4. Import the data

Extract the core bundle, or just `SHA256SUMS`, `payload/models` and the `payload/releases`
folders you selected. Nothing on the media is executed.

**With a Job**, when the bundle is in a folder on the licensed node (here `/srv/cheese-core`):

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

## 5. License the node

```bash
JOB=$(helm template "${CHART[@]}" --kube-version "$KUBE_VERSION" --set offline.identityProbe=true \
  --show-only templates/offline-identity.yaml | kubectl -n cheese create -f - -o name)
kubectl -n cheese wait --for=condition=complete "$JOB" --timeout=30m
kubectl -n cheese logs "$JOB"                 # send this identity to DeepMedChem
```

Save the returned file without editing it, then:

```bash
kubectl -n cheese create secret generic cheese-offline-license \
  --from-file=license.json=<file> --dry-run=client -o yaml | kubectl -n cheese apply -f -
```

**Renewal:** repeat the last command with the new file, then
`kubectl -n cheese rollout restart deploy/cheese-platform`. The API is unavailable while its
libraries load. A replaced or reinstalled node has a new identity: change `nodeSelector` in
`site.yaml`, render, repeat this step and run `helm upgrade`.

## 6. Install and verify

```bash
helm install "${CHART[@]}" --wait --timeout 2h
kubectl -n cheese rollout status deploy/cheese-platform --timeout=2h
kubectl -n cheese exec deploy/cheese-platform -c platform -- \
  python -c "import entrypoint; entrypoint.main()" verify-license   # ✅ Valid license (offline license file, …); fails otherwise
kubectl -n cheese port-forward svc/cheese-platform-ui 3000:3000 &   # http://127.0.0.1:3000
./verify-site http://127.0.0.1:3000 mcule-aa-in-stock=2026-08-01.2 vast-2026-h2=2026-h2.3   # your libraries
# Expect a timeout or refusal; use a test endpoint known to be reachable from an unrestricted control pod.
kubectl -n cheese exec deploy/cheese-platform -c platform -- python -c \
  "import socket; socket.create_connection(('<site-test-endpoint-IP>', 443), 4)"
```

The API has no egress. The UI reaches the API and cluster DNS; configure cluster DNS not to
forward outside the site if your policy requires it. To publish the UI, create a TLS Secret
(`kubectl -n cheese create secret tls cheese-tls --cert=… --key=…`) and set in `site.yaml`:

```yaml
platformUi:
  ingress: { enabled: true, className: nginx, hosts: [cheese.example.com], tls: [{ secretName: cheese-tls, hosts: [cheese.example.com] }] }
networkPolicy:
  ingressFrom: [{ namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: ingress-nginx } } }]
```

## Update and roll back

1. Check and unpack the new package. Copy `site.yaml` into it and set `CHART` again (step 1).
2. Repeat steps 2 and 4. New folders appear beside the old ones, which keep serving.
3. `helm upgrade "${CHART[@]}" --wait --timeout 2h`, then verify as in step 6.

Helm alone selects the version: `helm rollback cheese <revision> -n cheese --wait --timeout 2h` returns
to the previous images and data. Keep the previous release's folders and images until you no
longer need it; nothing deletes them. Adding a library is the same without step 1.

Diagnostics and usage counts: `./support-bundle`, see [support.md](support.md).
