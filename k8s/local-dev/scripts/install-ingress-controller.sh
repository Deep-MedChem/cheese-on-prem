#!/usr/bin/env bash
# Install ingress-nginx on a kind cluster and wait for it. Idempotent.
set -euo pipefail

: "${KIND_CLUSTER:=cheese}"
kubectl --context "kind-$KIND_CLUSTER" label node "$KIND_CLUSTER-control-plane" ingress-ready=true --overwrite
kubectl --context "kind-$KIND_CLUSTER" apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/controller-v1.12.1/deploy/static/provider/kind/deploy.yaml
kubectl --context "kind-$KIND_CLUSTER" -n ingress-nginx rollout status deploy/ingress-nginx-controller --timeout=240s
