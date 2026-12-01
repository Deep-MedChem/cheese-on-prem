# Deploying CHEESE on your Kubernetes cluster

<kbd>👤 partner</kbd> <kbd>☸️ kubernetes</kbd> <kbd>⭐ single helm install</kbd>

The search API, the search UI, the libraries and the licence, brought up by one
`helm install`. [The k8s README](../README.md) explains what runs; this page is
the sequence.

## What DeepMedChem gives you

| | What | Used for |
|---|---|---|
| 🔑 | An **AWS access key** (`AKIA…` + secret) | pulling the images **and** fetching the libraries |
| 📄 | A **licence key** (`DMCH-…`) | the licence agent exchanges it for a licence file and renews it |
| 📋 | The **release notes** of the chart version | library `database_id`s, sizes and the measured memory peak |

The access key's only right is assuming a read-only role: if it leaks, someone
can download what you are already licensed for.

> A `DMCH-PP-…` **partner token is not a licence key.** It issues keys for your
> end-customers via the partner API; each cluster needs its own `DMCH-…` key.

## What you provide

- A volume for the libraries: the current and the previous release (rollback).
- A node with the memory from the release notes for the libraries you enable
  (full set: ≥ 48 GiB RAM; [sizing](../../docs/v2-system-requirements.md)).
- Outbound HTTPS to AWS `us-east-1` (ECR, S3, STS) and to the licensing service.
  Nothing inbound except your ingress.

## 1. Secrets

```bash
kubectl create namespace cheese
cheese aws-auth --target k8s --namespace cheese      # writes cheese-aws-credentials after checking the key
kubectl -n cheese create secret docker-registry cheese-ecr-pull \
  --docker-server=815935788477.dkr.ecr.us-east-1.amazonaws.com --docker-username=AWS \
  --docker-password="$(aws ecr get-login-password --region us-east-1 --profile dmch-cheese)"
kubectl -n cheese create secret generic dmch-license-key --from-literal=licenseKey='DMCH-…'
```

`--profile` is required: the key cannot call ECR directly. Profile setup and the
12-hour pull-token expiry: [README, Credentials](../README.md#1-credentials).

## 2. Install

```yaml
# my-site.yaml
data:
  existingClaim: cheese-data
platform:
  libraries:
    mcule-aa-in-stock: { enabled: true }
platformUi:
  ingress:
    hosts: [cheese.example.com]
```

```bash
helm install cheese oci://ghcr.io/deep-medchem/charts/cheese --version <release> \
  -n cheese -f values-minimal.yaml -f my-site.yaml --timeout 2h
```

## 3. Watch it come up

```bash
kubectl -n cheese get pods -w
kubectl -n cheese logs job/cheese-release-sync-install -f    # libraries + model onto the volume
kubectl -n cheese logs deploy/cheese-platform -c wait-for-data
kubectl -n cheese logs deploy/cheese-platform -c platform -f  # loading, then "onprem_search_only_ready"
```

| Pod | Ready means |
|---|---|
| `dmch-licensing-agent` | a valid licence file is on disk |
| `cheese-platform` | every enabled library is loaded and searchable |
| `cheese-platform-ui` | the UI answers `/health` |

Then open `https://cheese.example.com/`.

## Notes

- Each end-customer cluster is one installation: one `DMCH-…` key each, and
  `max_activations` counts clusters, not nodes.
- `helm upgrade` to a new release fetches only the libraries the volume lacks,
  before anything restarts. Use `--timeout 2h`.
- Moving from a test cluster to production: [production-checklist.md](production-checklist.md).
