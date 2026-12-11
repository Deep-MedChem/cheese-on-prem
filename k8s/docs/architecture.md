# CHEESE on Kubernetes: architecture

```mermaid
flowchart LR
  user([Browser]) --> ing[Ingress controller]
  sdk([Python SDK]) -. "platform.ingress (off)" .-> ing
  ing --> ui["cheese-platform-ui<br/>:3000, uid 1000"]
  ing -. API host .-> api
  ui --> api["cheese-platform<br/>:8000, uid 10001<br/>no egress"]
  api -- ro --> data[("data claim<br/>releases/ · models/")]
  sync["release sync Job"] -- rw --> data
  sync --> s3[(S3 / mirror)]
  agent["dmch-licensing-agent"] -- rw --> state[("state claim<br/>licensing/")]
  api -- "ro /licenses/agent" --> state
  agent --> lic[(licensing server)]
```

## Pods

| Pod | Kind | Replicas | Strategy | Probes |
|---|---|---|---|---|
| `cheese-platform` | Deployment | `platform.replicas` (1) | `Recreate` (opt-in `RollingUpdate`, surge 1) | startup `/health/live` up to 2 h; readiness `/health/ready`; liveness `/health/live`, 6 × 10 s |
| `cheese-platform-ui` | Deployment | `platformUi.replicaCount` | RollingUpdate | `/health` |
| `dmch-licensing-agent` | Deployment | 1 | `Recreate` | readiness only |
| `<release>-release-sync-install` | Job | | | |
| `<release>-release-sync` | Job, `pre-upgrade` hook | | | |

The API loads and verifies every library before it listens, so `/health/live`
answers only after loading; the 2-hour startup probe covers that. Readiness stays
503 while catalogue indexes warm.

## Volumes in the API pod

| Path | Source | Mode |
|---|---|---|
| `/data/releases` | data claim, `subPath: releases` | ro |
| `/data/models` | data claim, `subPath: models` | ro |
| `/licenses/agent` | state claim, `subPath: licensing` (agent on) | ro |
| `/licenses/v0` | Secret `platform.licence.existingSecret` (licence file) | ro |
| `/licenses/host-id` | the node's `/etc/machine-id` (offline, one-node licence file) | ro |
| `/var/run/secrets/kubernetes.io/serviceaccount` | token of ServiceAccount `cheese-platform` (`platform.licence.clusterBound`) | ro |
| `/var/cache/dmc-platform` | `emptyDir` (or PVC: `platform.cache.type: pvc`) | rw |
| `/var/lib/dmc-platform`, `/tmp` | `emptyDir` | rw |

The root filesystem is read-only.

## Environment of the API (set by the chart, not overridable)

| Variable | From |
|---|---|
| `ENVIRONMENT=production`, `ONPREM_SEARCH_ONLY=true`, `CORS_ORIGINS=""` | fixed |
| `ONPREM_API_KEY` (API), `PLATFORM_API_KEY` (UI) | Secret `cheese-api-key`, made by the chart at install and kept across upgrades |
| `LOCAL_LIBRARY_MANIFESTS_JSON` | enabled `platform.libraries`, in release order |
| `MODEL_ROOT=/data/models/<sha256>`, `MODEL_MANIFEST_SHA256` | release `models[]` (`platform.modelId`) |
| `RELEASE_PUBLIC_KEY_B64` | `platform.releasePublicKeyB64`, checked against the release's data-signing key sha256 |
| `DMC_LICENSE_V1_FILE` / `DMC_LICENSE_FILE` | licence agent / offline licence Secret |
| `DMC_HOST_ID_FILE` | offline with a one-node licence file |
| `KUBERNETES_SERVICE_HOST`, `KUBERNETES_SERVICE_PORT` | Kubernetes; a cluster licence file is checked through that address |

The product name and the licence public keys are compiled into the image.

## Network policies

| Pod | Ingress from | Egress to |
|---|---|---|
| `cheese-platform` | UI pods; `networkPolicy.ingressFrom` when `platform.ingress` is on | none; with `platform.licence.clusterBound`, `networkPolicy.apiServer` (443, 6443) |
| `cheese-platform-ui` | `networkPolicy.ingressFrom` | `cheese-platform:8000`, DNS |
| `dmch-licensing-agent` | none | `networkPolicy.licensingAgent` (443, 6443), DNS |
| release sync | none | `networkPolicy.releaseSync` (443), DNS |

## Release file

A released chart carries `release.yaml` (format `onprem-release/1`). The chart reads:

| Field | Used for |
|---|---|
| `version` | must equal the chart `version` and `appVersion` |
| `components.<name>.image.{repository,digest}` | `dmc-platform-backend`, `cheese-search-ui` (and `dmch-licensing-agent` if listed) image references |
| `data[]` `{database_id, release_id, manifest_sha256, key_id}` | library selection, order, sync, checks |
| `models[]` `{id, release_id, manifest_sha256, key_id}` | model path, sync, checks |
| `keys[]` `{key_id, purpose, sha256, public_key_b64?}` | the data-signing key check |

Image precedence: `<component>.image.digest` > release digest > `<component>.image.tag`.
The render fails when none is set.
