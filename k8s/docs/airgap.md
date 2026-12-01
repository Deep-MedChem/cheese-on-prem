# Install CHEESE on a disconnected cluster

The search API runs on one node, which the licence is bound to. Nodes pull only from your
registry, and no CHEESE pod needs the internet.

You receive one 1Password entry. It holds the AWS download key, the sha256 of the Kubernetes
package and of `release.yaml`, the trusted digest of the core bundle, the bundle download
details and, after step 5, the licence file. Read digests from that entry, never from the media they check. For 2026.12.0
the core digest is `sha256:54c81bdc8b68cb07a0b210f843525475251e834f116ef274c16df87ceb4b1164`.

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
refuse both, so label the namespace `privileged` or grant your policy engine's exemption.

## 1. Check the package and write your values

```bash
echo "<package sha256>  cheese-k8s-2026.12.0.tar.gz" | sha256sum -c -
tar -xzf cheese-k8s-2026.12.0.tar.gz && cd cheese-k8s-2026.12.0 && sha256sum -c --quiet SHA256SUMS
kubectl get nodes -L kubernetes.io/hostname
cp site.example.yaml site.yaml                # registry, licensed node, libraries
CHART=(cheese cheese-2026.12.0.tgz -n cheese -f values-offline.yaml -f site.yaml)
helm template "${CHART[@]}" > rendered.yaml   # the data pins the import reads
```

Every command below uses `CHART` and `rendered.yaml`. Render again whenever `site.yaml` or the
chart changes. Memory sizing is in the release notes; set `platform.resources` in `site.yaml`.

## 2. Mirror the images

On the connected host, with the role profile from the [README](https://github.com/Deep-MedChem/cheese-on-prem/blob/main/k8s/README.md#your-aws-profile):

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
crane auth login registry.example.com -u <user> --password-stdin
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
kubectl label namespace cheese pod-security.kubernetes.io/enforce=privileged
kubectl -n cheese apply -f default-deny-egress.yaml
kubectl -n cheese create secret docker-registry cheese-registry \
  --docker-server=registry.example.com --docker-username=<user> --docker-password="$(cat password-file)"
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
JOB=$(helm template "${CHART[@]}" --set offline.importMedia=/srv/cheese-core \
  --set offline.trustedDigest=<core digest> --show-only templates/offline-import.yaml \
  | kubectl -n cheese create -f - -o name)
kubectl -n cheese logs -f "$JOB" --pod-running-timeout=10m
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

## 5. License the node

```bash
JOB=$(helm template "${CHART[@]}" --set offline.identityProbe=true \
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
helm install "${CHART[@]}" --timeout 2h
kubectl -n cheese rollout status deploy/cheese-platform --timeout=2h
kubectl -n cheese exec deploy/cheese-platform -c platform -- \
  python -c "import entrypoint; entrypoint.main()" verify-license
kubectl -n cheese port-forward svc/cheese-platform-ui 3000:3000 &   # http://127.0.0.1:3000
./verify-site http://127.0.0.1:3000 mcule-aa-in-stock=2026-08-01.2 vast-2026-h2=2026-h2.3   # your libraries
# must time out; if it connects, the network plugin does not enforce NetworkPolicy
kubectl -n cheese exec deploy/cheese-platform -c platform -- python -c \
  "import socket; socket.create_connection(('1.1.1.1', 443), 4)"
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
3. `helm upgrade "${CHART[@]}" --timeout 2h`, then verify as in step 6.

Helm alone selects the version: `helm rollback cheese <revision> -n cheese --timeout 2h` returns
to the previous images and data. Keep the previous release's folders and images until you no
longer need it; nothing deletes them. Adding a library is the same without step 1.

Diagnostics and usage counts: `./support-bundle`, see [support.md](support.md).
