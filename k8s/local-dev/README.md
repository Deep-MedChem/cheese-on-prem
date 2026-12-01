# local-dev: the chart on kind

A throwaway single-node cluster for trying and changing the chart. Not an
install profile; for a real cluster see [../README.md](../README.md).

| File | Purpose |
|---|---|
| `kind/cluster.yaml` | one node, ingress on host ports 80/443 |
| `scripts/install-ingress-controller.sh` | ingress-nginx for kind |
| `scripts/load-kind-images.sh` | side-load the backend and UI images as `cheese-backend:dev`, `cheese-search-ui:dev` |
| `../charts/cheese/values-quickstart.yaml` | the profile: node-local images, hostPath volume, `cheese.localtest.me`, one small library |

kind ≥ 0.24 enforces NetworkPolicy (kindnet), so the egress rules can be tested here.

## 1. Cluster

```bash
cd k8s/local-dev
kind create cluster --name cheese --config kind/cluster.yaml
KIND_CLUSTER=cheese ./scripts/install-ingress-controller.sh
```

## 2. Images

Build them (no registry access needed beyond public base images), or pull a
published build from ECR:

```bash
# backend, in dmc-platform-backend (needs the private wheels in wheelhouse/)
docker buildx build -f onprem/Dockerfile-on-prem --load \
  --build-arg DMC_REVISION="$(git rev-parse HEAD)" -t cheese-backend-onprem:dev .
# UI, in cheese-search-ui
docker build -f Dockerfile.cheese-classic-onprem \
  --build-arg SOURCE_REVISION="$(git rev-parse HEAD)" -t cheese-search-ui-onprem:dev .

BACKEND=cheese-backend-onprem:dev UI=cheese-search-ui-onprem:dev KIND_CLUSTER=cheese ./scripts/load-kind-images.sh
```

## 3. Data

The quickstart's `release:` block names one library and the model. Make it match
what you stage. Either copy them into the node from an offline bundle's payload:

```bash
node=cheese-control-plane
sha="$(sha256sum payload/models/manifest.json | cut -d' ' -f1)"
docker exec "$node" mkdir -p /cheese-data/releases/mcule-aa-in-stock /cheese-data/models
docker cp payload/releases/mcule-aa-in-stock/2026-08-01.2 "$node":/cheese-data/releases/mcule-aa-in-stock/
docker cp payload/models "$node":/cheese-data/models/"$sha"
```

or let the chart fetch them: `releaseSync.enabled: true` plus the
`cheese-aws-credentials` Secret ([../README.md](../README.md#1-credentials)).

## 4. Licence

The platform refuses to serve without one. kind reports its own hardware identity
(DMI `product_name` is `kind`), so a licence for your workstation does not
validate. Get the kind node's machine id and ask DeepMedChem for a v0 file for it:

```bash
kubectl create namespace cheese
kubectl -n cheese run machine-id --image=cheese-backend:dev --image-pull-policy=Never --restart=Never -- machine-id
kubectl -n cheese logs machine-id && kubectl -n cheese delete pod machine-id
kubectl -n cheese create secret generic cheese-licence-v0 --from-file=license.json=<file>
```

The id changes when you recreate the cluster.

## 5. Install and check

```bash
cd k8s
helm install cheese charts/cheese -n cheese -f charts/cheese/values-quickstart.yaml
kubectl -n cheese get pods -w
curl -s http://cheese.localtest.me/health
curl -s http://cheese.localtest.me/api/v2/catalog | head -c 300
curl -s -H 'content-type: application/json' http://cheese.localtest.me/api/v2/search \
  -d '{"database_id":"mcule-aa-in-stock","query_smiles":"NC(Cc1ccccc1)C(=O)O","limit":3}' | head -c 300
# the API must have no egress
kubectl -n cheese exec deploy/cheese-platform -c platform -- python -c \
  "import socket; socket.create_connection(('1.1.1.1', 443), 4)"   # TimeoutError
```

Open http://cheese.localtest.me/ in a browser.

## Teardown

```bash
kind delete cluster --name cheese     # the data volume lives inside the node and goes with it
```
