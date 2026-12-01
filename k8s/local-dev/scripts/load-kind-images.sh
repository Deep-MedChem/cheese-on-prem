#!/usr/bin/env bash
# Side-load the CHEESE platform images into a kind cluster under the names
# values-quickstart.yaml uses (cheese-backend:dev, cheese-search-ui:dev).
#
#   BACKEND=<local backend image> UI=<local UI image> ./scripts/load-kind-images.sh
#
# One image per `kind load` call: a multi-image load of a multi-platform image fails.
set -euo pipefail

: "${KIND_CLUSTER:=cheese}"
: "${BACKEND:?set BACKEND to a local backend image (docker images)}"
: "${UI:?set UI to a local UI image (docker images)}"

docker tag "$BACKEND" cheese-backend:dev
docker tag "$UI" cheese-search-ui:dev
for image in cheese-backend:dev cheese-search-ui:dev; do
  kind load docker-image --name "$KIND_CLUSTER" "$image"
done
