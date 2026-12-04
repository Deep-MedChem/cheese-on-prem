# Licensing on Kubernetes

The CHEESE platform pod refuses to serve without a valid licence. The chart
supports three kinds:

| | [**Licence key**](#licence-key-the-agent) (the agent) | [**Cluster licence file**](#cluster-licence-file) | [**One-node licence file**](#one-node-licence-file) |
|---|---|---|---|
| You were given | a `DMCH-…` **key** | a signed licence **file** | a signed licence **file** |
| Bound to | **the cluster** (its `kube-system` namespace UID) | **the cluster** (its `kube-system` namespace UID) | **one node's** hardware id |
| Valid for | 30 days, renewed daily by the agent | until the date in the file; renewed by a new file | until the date in the file |
| Needs network | a daily outbound HTTPS check-in | the Kubernetes API, inside the cluster | never |
| Chart setting | `licensingAgent.enabled: true` | `platform.licence.existingSecret` + `platform.licence.clusterBound: true` | `platform.licence.existingSecret` + `platform.nodeSelector` |
| Fits | any cluster with outbound HTTPS; nodes may come and go | any cluster without internet; nodes may come and go | a first test only: the API stops when that node is drained or replaced |

<details>
<summary>For partner deployments</summary>

A **`DMCH-PP-…` token is not a licence key.** It is a partner token that
issues keys via `POST /partner/v1/licenses`. The chart refuses to render with one.

</details>

## Licence key: the agent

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
the connected runtime. Use the connected add-on's approved activation procedure. The agent also
fetches the site's data grant: [Data grant](#data-grant-connected-protected-add-on).

### Data grant (connected protected add-on)

Protected libraries need a signed data grant bound to the activation and the cluster. With
`platform.licence.connectedProtected` the chart sets `DMCH_PROTECTED_GRANT_FILE` on the agent, and
only then. After activating, the agent asks the licensing server for the grant and writes it next to
the licence file. You do not request, download or store a grant file.

| | Path |
|---|---|
| Setting | `licensingAgent.protectedGrantFile`, default `licensing/protected_grant.json` on the state claim |
| In the agent pod | `/data/licensing/protected_grant.json` |
| In the platform pod | `/licenses/agent/protected_grant.json` (the existing read-only mount of the licence folder) |

The file must be in the folder of `licensingAgent.licenseFile`; the chart refuses any other place.

When the site makes its own recipient key, the add-on's `activate` sets `licensingAgent.recipientPublicKey`
to the public half (PEM) and the chart passes it to the agent as `DMCH_RECIPIENT_PUBLIC_KEY`. The agent
sends it with its grant request. The licensing server registers the first key it receives for the licence
and returns, with the grant, a package header for that key per protected library. The agent keeps them in
`protected_headers/` beside the grant, one `<library>.header` each, and the add-on writes them into the
delivered packages. The private key never leaves its file at the site. A request with a different key is
refused (`recipient_mismatch` in the agent log): use the key first registered, or ask DeepMedChem to clear it.
The request goes to the licensing origin the agent already uses. No NetworkPolicy changes, and the
platform pod still has no egress outside the cluster. `protectedGrantFile: ""` turns the request off,
for a site that installs a grant file from DeepMedChem by hand.

```bash
kubectl -n cheese logs deploy/dmch-licensing-agent -c agent | grep 'protected data grant'
# INFO protected data grant written: expires 2027-08-28
kubectl -n cheese exec deploy/dmch-licensing-agent -c agent -- ls -l /data/licensing
# cheese_license_file.json  protected_grant.json  …
```

If the log says `protected data grant not available (404 no_protected_scope); asking again at the
next renewal`, the licence has no protected scope registered yet: contact DeepMedChem. Nothing is
wrong at your site. The agent asks again at its next renewal (daily), or when its pod restarts.
`503` means the server cannot sign a grant right now; the agent retries the same way.

Renewal: at a daily renewal the agent asks for a new grant when the file is missing, unreadable or
within 14 days of its expiry. The protected runtime does not read this file. It reads the copy that
the add-on's installer verified and stored in the Secret `cheese-dmch-keys` at the last deploy. So
after the agent has written a renewed grant, run the add-on's deploy again (`./cheese update`) before
the stored copy expires. If you do not, the stored copy goes stale and the API stops when it expires.

### One licence per cluster

The fingerprint is the UID of the `kube-system` namespace. It never changes, so
nodes can be replaced with nothing to do, and **every release in the same
cluster has the same fingerprint**: one licence covers one cluster. A partner
deploying at several end-customers needs one key per end-customer cluster.

Each key allows a fixed number of live installations (`max_activations`).
When they are in use, activation fails with `409 max_activations_reached` and the log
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

## Cluster licence file

For a cluster without outbound HTTPS. The file names the cluster's `kube-system`
namespace UID; the platform reads that UID through the Kubernetes API with its own
ServiceAccount, allowed only `get` on that one Namespace.

1. Send DeepMedChem `kubectl get namespace kube-system -o jsonpath='{.metadata.uid}'`.
2. Store the file you get back, without editing it:

```bash
kubectl -n cheese create secret generic cheese-offline-license --from-file=license.json=<your file>
```

3. Let the platform reach the Kubernetes API:

```yaml
licensingAgent: { enabled: false }
platform:
  licence:
    existingSecret: cheese-offline-license
    clusterBound: true
networkPolicy:
  apiServer:
    egressTo:                       # the kubernetes Service IP and the API server addresses
      - ipBlock: { cidr: 10.96.0.1/32 }
      - ipBlock: { cidr: 172.18.0.2/32 }
```

Addresses, RBAC scope, Cilium and renewal: [airgap.md, Cluster licence](airgap.md#cluster-licence).

## One-node licence file

For a first test only. The file is bound to **one node**: the API runs on that node
with one replica, and does not start when the node is drained, replaced or
reinstalled until a file for its new node is installed.

On an air-gapped cluster, use [airgap.md, One-node trial](airgap.md#one-node-trial) instead.

1. Pick the node and read its id with the platform image (it runs without a
   licence). The digest is the backend's in the chart's `release.yaml`:

```bash
DIGEST=$(tar -xzOf cheese-<release>.tgz cheese/release.yaml | awk '/dmc-platform-backend/{f=1} f&&/digest:/{print $2; exit}')
kubectl -n cheese run machine-id --rm -i --restart=Never \
  --image=815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/cheese/dmc-platform-backend@$DIGEST \
  --override-type=strategic --overrides='{"spec":{"nodeName":"<node>",
    "imagePullSecrets":[{"name":"cheese-ecr-pull"}],
    "securityContext":{"runAsNonRoot":true,"runAsUser":10001,"runAsGroup":10001,"seccompProfile":{"type":"RuntimeDefault"}},
    "containers":[{"name":"machine-id","securityContext":{"allowPrivilegeEscalation":false,"readOnlyRootFilesystem":true,"capabilities":{"drop":["ALL"]}}}]}}' \
  --command -- python -c "import entrypoint; entrypoint.main()" machine-id
```

2. Send the number to DeepMedChem; you get a signed licence file. Do not edit or
   re-save it.
3. Install it and pin the platform to that node:

```bash
kubectl -n cheese create secret generic cheese-offline-license --from-file=license.json=<your file>
```

```yaml
licensingAgent: { enabled: false }
platform:
  licence:
    existingSecret: cheese-offline-license
  nodeSelector:
    kubernetes.io/hostname: <the node the licence was issued for>
```

On cloud VMs, nodes of one instance type can share an id; pin the node anyway.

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
| agent: `403 … /namespaces/kube-system` | Role/RoleBinding missing, or another ServiceAccount | check `licensingAgent.rbac.create` / `serviceAccount.name`; try `rbac.scope: cluster` |
| platform: `License in … uses schema 3, which this image does not support` | a cluster licence file on an image older than cluster licence files | update the image |
| platform: `… is bound to Kubernetes cluster X, but this is Kubernetes cluster Y` | a cluster licence file for another (or a rebuilt) cluster | send DeepMedChem the UID it prints |
| platform: `… was issued for a different machine (fingerprint mismatch)` | a one-node licence file, and the API runs on another node or the node was replaced or reinstalled | pin `platform.nodeSelector` to the licensed node, or send DeepMedChem the new node's identity |
| platform: `… has no service account token` | `platform.licence.clusterBound` is off | set it; the chart then mounts a token |
| platform: `… may not read the kube-system namespace (403 Forbidden)` | the platform Role is missing | check `platform.rbac.create`; try `platform.rbac.scope: cluster` |
| platform: `… Kubernetes API at … could not be reached` / `was refused` | a NetworkPolicy blocks it | list the API server addresses in `networkPolicy.apiServer.egressTo` |
| platform: `License in … is not a cheese license.` | the key or file was issued for another product | ask DeepMedChem for a `cheese` licence |
| agent: `401 partner_token_not_a_license_key` | a `DMCH-PP-…` token was used | use the `DMCH-…` key |
| agent: `409` / `activation limit reached` | all `max_activations` slots in use | release the stale activation the log lists, or ask for more |
| agent: `licensing server unreachable (grace continues)` | no outbound HTTPS, or a NetworkPolicy blocks it | no immediate impact; fix egress (`networkPolicy.licensingAgent`) |
| agent: `Permission denied` writing the file | folders not prepared | re-enable `prepareDataDir`, or `chgrp 0` + `chmod g+rwxs` them |
| agent: `protected data grant not available (404 no_protected_scope)` | connected protected add-on: the licence has no protected scope registered yet | contact DeepMedChem; the agent asks again at its next renewal |
| platform stops when the data grant expires, although the agent wrote a new one | the installed copy of the grant was not refreshed | run the add-on's deploy again (`./cheese update`) |

## The image

`815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/licensing/dmch-licensing-agent`:
one agent for all DeepMedChem on-prem products, so it sits outside
`on-prem/cheese/`. Its tag is set in `licensingAgent.image.tag` and versions
independently of CHEESE; `licensingAgent.image.digest` pins it.

## Notes

- With `helm template` + `kubectl apply -n cheese`, the `kube-system` Role is
  refused (namespace mismatch). Apply that object without `-n`, or use `helm install`.
