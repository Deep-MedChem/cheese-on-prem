# Licensing on Kubernetes <kbd>☸️ k8s</kbd> <kbd>🌐 v1 licensing</kbd>

The CHEESE platform pod refuses to serve without a valid licence. The chart
supports three licence kinds:

| | ✈️ **v0, offline file** | ✈️ **v1ag, offline cluster file** | 🌐 **v1, licence key** (the agent) |
|---|---|---|---|
| You were given | a signed licence **file** | a signed licence **file** | a `DMCH-…` **key** |
| Bound to | **one machine's** hardware id | **the cluster** (its `kube-system` namespace UID) | **the cluster** (its `kube-system` namespace UID) |
| Valid for | the contract term | a fixed term, usually a year; renewed by a new file | 30 days, renewed daily by the agent |
| Needs network | never | the Kubernetes API, inside the cluster | a daily outbound HTTPS check-in |
| Chart setting | `platform.licence.existingSecret` | the same, plus `platform.licence.clusterBound: true` | `licensingAgent.enabled: true` |
| Fits | a single-node cluster you pin the pod to | any cluster without internet; nodes may come and go | any cluster; nodes may come and go |

The platform image verifies the licence's fingerprint. A cluster-bound (v1)
licence works only with an image that accepts it; check yours with
`verify-license` (see [Check the licence](#check-the-licence)) before you rely on it.

⚠️ A **`DMCH-PP-…` token is not a licence key.** It is a partner token that
issues keys via `POST /partner/v1/licenses`. The chart refuses to render with one.

## v1: the licence agent

### Enable it

```bash
read -rs -p 'Licence key (DMCH-…): ' LICKEY; echo
kubectl -n cheese create secret generic dmch-license-key --from-literal=licenseKey="$LICKEY"
unset LICKEY
```

```yaml
licensingAgent:
  enabled: true
  secret:
    existingSecret: dmch-license-key      # any Secret with a `licenseKey` key
```

`secret.licenseKey` (inline) also works; the chart then renders the Secret.

The agent writes `licensing/cheese_license_file.json` on the state claim
(`data.stateClaim`, else the data claim). The platform pod mounts that folder
read-only at `/licenses/agent`, so each daily rewrite is visible without a restart.

| Object | Namespace | Purpose |
|---|---|---|
| `Deployment/dmch-licensing-agent` | release | 1 replica, `Recreate`: the single writer of the licence file |
| `ServiceAccount/dmch-licensing-agent` | release | identity that reads the fingerprint |
| `Secret/dmch-license-key` | release | only without `secret.existingSecret` |
| `Role` + `RoleBinding` `<release>-licensing-agent-fingerprint` | `kube-system` | the one API permission below |
| `NetworkPolicy/dmch-licensing-agent` | release | egress: HTTPS (443, 6443) and DNS only |

### What the agent sends

The agent connects to `https://licensing.deepmedchem.com` by default. Activation presents the licence key
and sends the installation fingerprint, its type, the platform, agent pod hostname and configured app version.
Renewal presents the key and activation ID and sends the fingerprint. With `licensingAgent.usageCountersPath`
left empty (the default), its usage object is empty.

Keep that path empty for licence-only connectivity. The optional path forwards the site's JSON as provided.
For usage counts or diagnostics, use the [local reviewable report](support.md).
The chart's default NetworkPolicy allows outbound TCP 443 and 6443 by address range. Use site egress controls
to allow the licensing service and the internal Kubernetes API when approval names specific destinations.

The connected protected add-on uses the opt-in `platform.licence.connectedProtected` profile. It requires
a pre-existing key Secret, a digest-pinned agent image and a separate prepared state claim. It also
requires explicit per-address allowlists, with distinct rules for the agent's external HTTPS and the
internal Kubernetes API. The raw platform chart stays dark until the protected add-on selects
the connected runtime. Use the connected add-on's approved activation and grant procedure.

### One licence per cluster

The fingerprint is the UID of the `kube-system` namespace. It never changes, so
nodes can be replaced with nothing to do, and **every release in the same
cluster has the same fingerprint**: one licence covers one cluster. A partner
deploying at several end-customers needs one key per end-customer cluster.

`max_activations` (default 1) is how many live installations one key may have.
When it is full, activation fails with `409 max_activations_reached` and the log
lists the live activations.

### The one permission it needs

```yaml
rules:
  - apiGroups: [""]
    resources: ["namespaces"]
    resourceNames: ["kube-system"]
    verbs: ["get"]
```

A Role in `kube-system` grants exactly this (probed on v1.35: `get kube-system`
200; `list namespaces`, other namespaces, pods and secrets 403). If policy forbids
objects in `kube-system`, use `licensingAgent.rbac.scope: cluster` (a ClusterRole
narrowed by `resourceNames`, still no `list`). To wire it yourself:
`rbac.create: false` and `serviceAccount: {create: false, name: <yours>}`.

### What runs as root

The agent runs as `2112:0`, non-root, read-only root filesystem, no
capabilities. A volume root is usually owned by root, so a short init container
runs as root once per start and prepares only the licence and state folders,
non-recursively (`chgrp 0`, `chmod g+rwxs`; capabilities `CHOWN`, `FOWNER`,
`DAC_OVERRIDE`). `fsGroup` is not used: it is ignored on hostPath and NFS/EFS and
elsewhere chowns the whole volume on every start. On identity-enforcing volumes
(EFS access points) the change is refused, logged and skipped. Turn the init
container off with `licensingAgent.prepareDataDir.enabled: false` if you prepare
the folders yourself.

## v0: an offline licence file

For a cluster without outbound HTTPS. The file is bound to **one node** and runs
to the contract end; a replaced node needs a new file.

1. Pick the node and read its id with the platform image (it runs without a
   licence). The digest is the backend's in the chart's `release.yaml`:

```bash
DIGEST=$(tar -xzOf cheese-<release>.tgz cheese/release.yaml | awk '/dmc-platform-backend/{f=1} f&&/digest:/{print $2; exit}')
kubectl -n cheese run machine-id --rm -i --restart=Never \
  --image=815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/cheese/dmc-platform-backend@$DIGEST \
  --overrides='{"spec":{"nodeName":"<node>","imagePullSecrets":[{"name":"cheese-ecr-pull"}]}}' \
  --command -- python -c "import entrypoint; entrypoint.main()" machine-id
```

2. Send the number to DeepMedChem; you get a signed licence file. Do not edit or
   re-save it.
3. Install it and pin the platform to that node:

```bash
kubectl -n cheese create secret generic cheese-licence-v0 --from-file=license.json=<your file>
```

```yaml
licensingAgent: { enabled: false }
platform:
  licence:
    existingSecret: cheese-licence-v0
  nodeSelector:
    kubernetes.io/hostname: <the node the licence was issued for>
```

On cloud VMs, nodes of one instance type can share an id; pin the node anyway.

## v1ag: an offline cluster licence file

For a cluster without outbound HTTPS whose API should not be tied to one node.
The file names the cluster's `kube-system` namespace UID; the platform reads that
UID through the Kubernetes API with its own ServiceAccount, allowed only `get` on
that one Namespace.

1. Send DeepMedChem `kubectl get namespace kube-system -o jsonpath='{.metadata.uid}'`.
2. Store the file you get back as for v0 (`cheese-licence-v0` above).
3. Let the platform reach the Kubernetes API, and drop the node pin:

```yaml
licensingAgent: { enabled: false }
platform:
  licence:
    existingSecret: cheese-licence-v0
    clusterBound: true
networkPolicy:
  apiServer:
    egressTo:                       # the kubernetes Service IP and the API server addresses
      - ipBlock: { cidr: 10.96.0.1/32 }
      - ipBlock: { cidr: 172.18.0.2/32 }
```

Addresses, RBAC scope, Cilium and renewal: [airgap.md, Cluster licence](airgap.md#cluster-licence).

## Check the licence

```bash
kubectl -n cheese exec deploy/cheese-platform -c platform -- \
  python -c "import entrypoint; entrypoint.main()" verify-license
# ✅ Valid license (license key, customer=…, expires=…, source=/licenses/agent/…)
kubectl -n cheese logs deploy/dmch-licensing-agent -c agent
# INFO license file renewed: expires 2026-09-27 (contract 2027-08-28)
```

The agent's READY column is 1/1 only while a fresh licence is on disk. It has no
liveness probe on purpose: during an outage it reports 503, and a restart would
drop its retry backoff while the licence on disk stays valid for ~30 days.

## When it goes wrong

| Symptom | Cause | Fix |
|---|---|---|
| platform: `issued for a different machine (fingerprint mismatch)` or `host identity … is missing` with only the agent licence | the image does not accept cluster-bound licences | use an image that does, or a v0 file on a pinned node |
| agent: `403 … /namespaces/kube-system` | Role/RoleBinding missing, or another ServiceAccount | check `licensingAgent.rbac.create` / `serviceAccount.name`; try `rbac.scope: cluster` |
| platform: `License in … uses schema 3, which this image does not support` | a v1ag file on an image that predates it | update the image |
| platform: `… is bound to Kubernetes cluster X, but this is Kubernetes cluster Y` | a v1ag file for another (or a rebuilt) cluster | send DeepMedChem the UID it prints |
| platform: `… has no service account token` | `platform.licence.clusterBound` is off | set it; the chart then mounts a token |
| platform: `… may not read the kube-system namespace (403 Forbidden)` | the platform Role is missing | check `platform.rbac.create`; try `platform.rbac.scope: cluster` |
| platform: `… Kubernetes API at … could not be reached` / `was refused` | a NetworkPolicy blocks it | list the API server addresses in `networkPolicy.apiServer.egressTo` |
| platform: `License in … is not a cheese license.` | the key or file was issued for another product | ask DeepMedChem for a `cheese` licence |
| agent: `401 partner_token_not_a_license_key` | a `DMCH-PP-…` token was used | use the `DMCH-…` key |
| agent: `409` / `activation limit reached` | all `max_activations` slots in use | release the stale activation the log lists, or ask for more |
| agent: `licensing server unreachable (grace continues)` | no outbound HTTPS, or a NetworkPolicy blocks it | no immediate impact; fix egress (`networkPolicy.licensingAgent`) |
| agent: `Permission denied` writing the file | folders not prepared | re-enable `prepareDataDir`, or `chgrp 0` + `chmod g+rwxs` them |

## The image

`815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/licensing/dmch-licensing-agent`:
one agent for all DeepMedChem on-prem products, so it sits outside
`on-prem/cheese/`, and every product's pull role is granted `on-prem/licensing/*`.
Its tag is set in `licensingAgent.image.tag` and versions independently of
CHEESE; `licensingAgent.image.digest` pins it. A local build:

```yaml
licensingAgent:
  image: { registry: "", repository: dmch-licensing-agent, tag: dev, pullPolicy: Never }
```

## Notes

- The agent's `CHEESE_*` environment variables are its client contract; the
  server side was renamed to `DMCH_LICENSING_*`. Do not rename the client side.
- With `helm template` + `kubectl apply -n cheese`, the `kube-system` Role is
  refused (namespace mismatch). Apply that object without `-n`, or use `helm install`.
