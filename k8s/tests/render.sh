#!/usr/bin/env bash
# Chart render tests: lint, profile renders, schema check, and one expected
# failure per render guard. No cluster, no credentials.
#
#   k8s/tests/render.sh                  # needs helm and docker (kubeconform)
#   HELM=/path/to/helm KUBECONFORM="kubeconform" k8s/tests/render.sh
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
chart_src="$here/../charts/cheese"
HELM="${HELM:-helm}"
KUBE_VERSION="${KUBE_VERSION:-1.28.0}"
KUBECONFORM_IMAGE="ghcr.io/yannh/kubeconform:v0.6.7@sha256:0925177fb05b44ce18574076141b5c3d83235e1904d3f952182ac99ddc45762c"
KUBECONFORM="${KUBECONFORM:-docker run --rm -i $KUBECONFORM_IMAGE}"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failed=0
pass() { printf 'ok    %s\n' "$1"; }
bad() { printf 'FAIL  %s\n' "$1" >&2; failed=1; }

# dev: the chart as checked out (no release.yaml). rel: what the release cut packages.
cp -R "$chart_src" "$work/dev"
cp -R "$chart_src" "$work/rel"
cp "$here/release.yaml" "$work/rel/release.yaml"
version="$(sed -n 's/^version: //p' "$here/release.yaml")"
sed -i "s/^version: .*/version: $version/; s/^appVersion: .*/appVersion: \"$version\"/" "$work/rel/Chart.yaml"

render() { # name chart args...
  local name="$1" chart="$2"; shift 2
  if "$HELM" template cheese "$chart" -n cheese --kube-version "$KUBE_VERSION" "$@" >"$work/$name.yaml" 2>"$work/$name.err"; then
    pass "render $name"
  else
    bad "render $name: $(cat "$work/$name.err")"
  fi
}

expect_fail() { # name message chart args...
  local name="$1" message="$2" chart="$3"; shift 3
  if "$HELM" template cheese "$chart" -n cheese --kube-version "$KUBE_VERSION" "$@" >/dev/null 2>"$work/x.err"; then
    bad "guard $name: rendered, expected failure"
  elif grep -qF -- "$message" "$work/x.err"; then
    pass "guard $name"
  else
    bad "guard $name: failed for another reason: $(cat "$work/x.err")"
  fi
}

minimal=(-f "$chart_src/values-minimal.yaml" -f "$here/site.yaml")

if "$HELM" lint "$work/rel" "${minimal[@]}" >/dev/null; then pass "lint released"; else bad "lint released"; fi
if "$HELM" lint "$work/dev" -f "$chart_src/values-quickstart.yaml" >/dev/null; then pass "lint quickstart"; else bad "lint quickstart"; fi

render released-minimal "$work/rel" "${minimal[@]}"
render released-upgrade "$work/rel" "${minimal[@]}" --is-upgrade
render released-defaults "$work/rel" -f "$here/site.yaml" \
  --set platform.licence.existingSecret=cheese-licence-v0 --set 'platformUi.ingress.hosts={cheese.test}'
render released-options "$work/rel" "${minimal[@]}" \
  --set platform.cache.type=pvc --set platform.ingress.enabled=true --set 'platform.ingress.hosts={api.cheese.test}' \
  --set data.stateClaim=cheese-state --set licensingAgent.rbac.scope=cluster \
  --set platform.strategy=Recreate --set releaseSync.roleArn= --set releaseSync.endpointUrl=https://s3.mirror.test
render quickstart "$work/dev" -f "$chart_src/values-quickstart.yaml"
render released-prefix "$work/rel" "${minimal[@]}" --set releaseSync.prefix=/mirror/v2/
# Cluster licence (v1ag): own service account, read of kube-system only, egress to the API only.
api_egress=(--set 'networkPolicy.apiServer.egressTo[0].ipBlock.cidr=10.96.0.1/32'
  --set 'networkPolicy.apiServer.egressTo[1].ipBlock.cidr=172.18.0.2/32')
cluster=(--set licensingAgent.enabled=false --set platform.licence.existingSecret=cheese-licence
  --set platform.licence.clusterBound=true "${api_egress[@]}")
render released-cluster "$work/rel" "${minimal[@]}" "${cluster[@]}" --set platform.replicas=2
render released-cluster-scope "$work/rel" "${minimal[@]}" "${cluster[@]}" --set platform.rbac.scope=cluster
render released-cluster-no-policy "$work/rel" "${minimal[@]}" "${cluster[@]}" --set networkPolicy.enabled=false \
  --set networkPolicy.apiServer.egressTo=null
render cluster-rbac "$work/rel" "${minimal[@]}" "${cluster[@]}" --show-only templates/platform-rbac.yaml
connected=(--set platform.licence.connectedProtected=true --set data.stateClaim=licence-state
  --set releaseSync.enabled=false --set licensingAgent.prepareDataDir.enabled=false
  --set licensingAgent.image.digest="sha256:$(printf 'a%.0s' $(seq 64))" "${api_egress[@]}"
  --set 'networkPolicy.licensingAgent.egressTo[0].ipBlock.cidr=192.0.2.2/32')
render released-protected-connected "$work/rel" "${minimal[@]}" "${connected[@]}"
expect_fail connected-usage "leaves usage forwarding disabled" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set licensingAgent.usageCountersPath=counters.json
expect_fail connected-shared-state "separate prepared state claim" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set data.stateClaim=
expect_fail connected-wide-egress "must name individual" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.licensingAgent.egressTo[0].ipBlock.cidr=0.0.0.0/0'
expect_fail connected-ipv6-range "must name individual" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.licensingAgent.egressTo[0].ipBlock.cidr=2000::/32'
expect_fail connected-api-wide-egress "its control-plane subnet" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.apiServer.egressTo[1].ipBlock.cidr=0.0.0.0/0'
expect_fail connected-api-subnet-too-wide "its control-plane subnet" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.apiServer.egressTo[1].ipBlock.cidr=172.16.0.0/15'
expect_fail connected-api-ipv6-too-wide "its control-plane subnet" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.apiServer.egressTo[1].ipBlock.cidr=2001:db8::/63'
# A managed control plane changes its addresses: the site names the control-plane subnet.
render released-protected-connected-subnet "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.apiServer.egressTo[1].ipBlock.cidr=172.18.0.0/24' \
  --set 'networkPolicy.apiServer.egressTo[2].ipBlock.cidr=2001:db8:0:1::/64'
expect_fail connected-api-ports-empty "needs networkPolicy.apiServer.egressPorts" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set networkPolicy.apiServer.egressPorts=null
expect_fail connected-api-ports-other "allows only ports 443 and 6443" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.apiServer.egressPorts={443,5432}'
expect_fail connected-dns-empty "needs networkPolicy.dns" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set networkPolicy.dns=null
expect_fail connected-dns-wide "must name one DNS address" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.dns[0].ipBlock.cidr=0.0.0.0/0'
render released-protected-connected-ipv6 "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set 'networkPolicy.licensingAgent.egressTo[0].ipBlock.cidr=2001:db8::2/128' --set 'networkPolicy.dns[0].ipBlock.cidr=10.96.0.10/32'
if grep -Fq 'args: ["--help"]' "$work/released-protected-connected.yaml" &&
   grep -Fq 'cidr: 192.0.2.2/32' "$work/released-protected-connected.yaml"; then
  pass "raw connected protected API stays dark"
else
  bad "raw connected protected API must stay dark"
fi
# Data grant: the agent is told where to keep it, in the folder the API already mounts read-only. Only in this profile.
r="$work/released-protected-connected.yaml"
if [ "$(grep -c 'DMCH_PROTECTED_GRANT' "$r")" = 1 ] \
   && grep -A1 'name: DMCH_PROTECTED_GRANT_FILE$' "$r" | grep -Fq 'value: "/data/licensing/protected_grant.json"' \
   && grep -A1 'name: CHEESE_LICENSE_FILE_PATH$' "$r" | grep -Fq 'value: "/data/licensing/cheese_license_file.json"' \
   && [ "$(grep -c 'mountPath: /licenses/agent$' "$r")" = 1 ] \
   && grep -A2 'mountPath: /licenses/agent$' "$r" | tr -d '\n' | grep -Eq 'subPath: "licensing" +readOnly: true'; then
  pass "connected agent keeps the data grant beside the licence file"
else
  bad "connected agent keeps the data grant beside the licence file"
fi
render released-protected-connected-no-grant "$work/rel" "${minimal[@]}" "${connected[@]}" --set licensingAgent.protectedGrantFile=
if [ "$(diff "$work/released-protected-connected-no-grant.yaml" "$r" | grep -c '^[<>]')" = 2 ] \
   && ! grep -q 'DMCH_PROTECTED_GRANT' "$work/released-protected-connected-no-grant.yaml"; then
  pass "the data grant path adds only the agent variable"
else
  bad "the data grant path adds only the agent variable"
fi
render released-protected-connected-folder "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set licensingAgent.licenseFile=lease/licence.json --set licensingAgent.protectedGrantFile=/lease/grant.json
if grep -A1 'name: DMCH_PROTECTED_GRANT_FILE$' "$work/released-protected-connected-folder.yaml" | grep -Fq 'value: "/data/lease/grant.json"' \
   && grep -Fq 'subPath: "lease"' "$work/released-protected-connected-folder.yaml"; then
  pass "the data grant follows the licence folder"
else
  bad "the data grant follows the licence folder"
fi
# Self-service: the site's recipient public key goes to the agent with the grant request, nowhere else.
recipient_pem=$'-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VuAyEAhSDwCYkwp1R0i33ctD73Wg2/Og0mOBr066SpjqqbTmo=\n-----END PUBLIC KEY-----\n'
render released-protected-connected-recipient "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set-string licensingAgent.recipientPublicKey="$recipient_pem"
if [ "$(diff "$work/released-protected-connected-recipient.yaml" "$r" | grep -c '^[<>]')" = 2 ] \
   && grep -A1 'name: DMCH_RECIPIENT_PUBLIC_KEY$' "$work/released-protected-connected-recipient.yaml" \
      | grep -Fq 'value: "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VuAyEA'; then
  pass "the recipient public key adds only the agent variable"
else
  bad "the recipient public key adds only the agent variable"
fi
expect_fail connected-recipient-private "must be the PEM of the recipient PUBLIC key" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set-string licensingAgent.recipientPublicKey=$'-----BEGIN PRIVATE KEY-----\nMC4CAQAwBQYDK2VuBCIEIA==\n-----END PRIVATE KEY-----\n'
expect_fail connected-recipient-no-grant "needs licensingAgent.protectedGrantFile" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set licensingAgent.protectedGrantFile= --set-string licensingAgent.recipientPublicKey="$recipient_pem"
expect_fail recipient-not-connected "only for connected protected licensing" "$work/rel" "${minimal[@]}" \
  --set-string licensingAgent.recipientPublicKey="$recipient_pem"
expect_fail connected-grant-other-folder "must be its own file in the folder" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set licensingAgent.protectedGrantFile=grants/protected_grant.json
expect_fail connected-grant-at-root "must be its own file in the folder" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set licensingAgent.protectedGrantFile=protected_grant.json
expect_fail connected-grant-is-licence "must be its own file in the folder" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set licensingAgent.protectedGrantFile=licensing/cheese_license_file.json
expect_fail connected-grant-is-state "must be its own file in the folder" "$work/rel" "${minimal[@]}" "${connected[@]}" \
  --set licensingAgent.statePath=licensing/state.json --set licensingAgent.protectedGrantFile=licensing/state.json
# Custom libraries: a writable custom-libraries folder on the data claim, or its own claim.
render custom-libraries "$work/rel" "${minimal[@]}" --set platform.customLibraries.enabled=true \
  --set platform.customLibraries.signingKeySecret=cheese-custom-key
if grep -q 'subPath: custom-libraries' "$work/custom-libraries.yaml" \
  && grep -q 'value: /custom-libraries' "$work/custom-libraries.yaml" \
  && grep -q 'name: "cheese-custom-key", key: CUSTOM_LIBRARY_SIGNING_KEY_B64' "$work/custom-libraries.yaml" \
  && grep -q 'prepare-custom-libraries' "$work/custom-libraries.yaml"; then
  pass "custom libraries mounted"; else bad "custom libraries mounted"; fi
render custom-libraries-claim "$work/rel" "${minimal[@]}" --set platform.customLibraries.enabled=true \
  --set platform.customLibraries.existingClaim=cheese-custom
if grep -q 'claimName: "cheese-custom"' "$work/custom-libraries-claim.yaml"; then
  pass "custom libraries claim"; else bad "custom libraries claim"; fi
if grep -q 'CUSTOM_LIBRARIES_DIR' "$work/released-minimal.yaml"; then
  bad "custom libraries off by default"; else pass "custom libraries off by default"; fi
# Imports go through the chart's UI ingress: its 16m cap is lifted, a site's own value is kept, off changes nothing.
ui_body() { awk '/^kind: Ingress/{f=1} f&&/proxy-body-size/{print $2; exit}' "$1" | tr -d '"'; }
ui_buffering() { awk '/^kind: Ingress/{f=1} f&&/proxy-request-buffering/{print $2; exit}' "$1" | tr -d '"'; }
render custom-libraries-ingress "$work/rel" "${minimal[@]}" --set platform.customLibraries.enabled=true
render custom-libraries-ingress-own "$work/rel" "${minimal[@]}" --set platform.customLibraries.enabled=true \
  --set-string 'platformUi.ingress.annotations.nginx\.ingress\.kubernetes\.io/proxy-body-size=200m'
if [ "$(ui_body "$work/custom-libraries-ingress.yaml")" = 4g ] && [ "$(ui_buffering "$work/custom-libraries-ingress.yaml")" = off ] \
   && [ "$(ui_body "$work/custom-libraries-ingress-own.yaml")" = 200m ] && [ "$(ui_body "$work/released-minimal.yaml")" = 16m ] \
   && [ -z "$(ui_buffering "$work/released-minimal.yaml")" ]; then
  pass "custom libraries lift the UI ingress upload cap"; else bad "custom libraries lift the UI ingress upload cap"; fi
# The README's site-values example (Install, 2. Your values), placeholders filled in.
agent_digest="sha256:$(printf 'a%.0s' $(seq 64))"
awk '/^# my-site.yaml$/{f=1} f&&/^```$/{exit} f' "$here/../README.md" \
  | sed -E "s/<bucket from your onboarding pack>/example-bucket/; s/sha256:<agent digest[^>]*>/$agent_digest/" >"$work/readme-site-values.yaml"
render readme-site "$work/rel" -f "$chart_src/values-minimal.yaml" -f "$work/readme-site-values.yaml"
if grep -q "dmch-licensing-agent@$agent_digest" "$work/readme-site.yaml" && grep -q 'ingressClassName: nginx' "$work/readme-site.yaml"; then
  pass "readme site values applied"; else bad "readme site values applied"; fi

for name in released-minimal released-upgrade released-defaults released-options quickstart readme-site \
  released-cluster released-cluster-scope released-cluster-no-policy released-protected-connected \
  custom-libraries custom-libraries-claim; do
  if $KUBECONFORM -strict -summary -kubernetes-version "$KUBE_VERSION" <"$work/$name.yaml" >"$work/kc.out" 2>&1; then
    pass "kubeconform $name"
  else
    bad "kubeconform $name: $(cat "$work/kc.out")"
  fi
done

# Released renders pull the backend and UI by digest only.
for name in released-minimal released-defaults released-options released-cluster; do
  refs="$(grep -E '^\s+image: ' "$work/$name.yaml" | grep -E 'dmc-platform-backend|cheese-search-ui' | sort -u)"
  if [ -n "$refs" ] && ! grep -vqE '@sha256:[0-9a-f]{64}"?$' <<<"$refs"; then pass "digests $name"; else bad "digests $name: $refs"; fi
done
# Library order is the release's, not alphabetical.
want='{\"vast-2026-h2\":\"/data/releases/vast-2026-h2/2026-h2.3/manifest.json\",\"mcule-aa-in-stock\":\"/data/releases/mcule-aa-in-stock/2026-08-01.2/manifest.json\",\"d2b-spacem1\":\"/data/releases/d2b-spacem1/2026-10-21.1/manifest.json\"}'
if grep -qF "\"$want\"" "$work/released-minimal.yaml"; then pass "library order"; else bad "library order"; fi
if grep -q 'helm.sh/hook: pre-upgrade' "$work/released-upgrade.yaml"; then pass "sync is a pre-upgrade hook on upgrade"; else bad "upgrade hook"; fi
if grep -q 'helm.sh/hook' "$work/released-minimal.yaml"; then bad "install sync must not be a hook"; else pass "sync is a plain Job on install"; fi
# Sync keys: releases/… and models/cheese/… at the bucket root by default; under a prefix when set.
sync_keys() { grep -oE '^\s+- "[^"|]*\|[^"|]*\|[0-9a-f]{64}"$' "$work/$1.yaml" | sed -E 's/^\s+- "//; s/\|.*//'; }
lib_key="releases/vast-2026-h2/2026-h2.3"
model_key="models/cheese/2026-08-25.1"
keys="$(sync_keys released-minimal)"
if [ "$(wc -l <<<"$keys")" = 4 ] && grep -qx "$lib_key" <<<"$keys" && grep -qx "$model_key" <<<"$keys" \
  && ! grep -qE '^/|//' <<<"$keys"; then pass "sync keys at bucket root"; else bad "sync keys at bucket root: $keys"; fi
keys="$(sync_keys released-prefix)"
if grep -qx "mirror/v2/$lib_key" <<<"$keys" && grep -qx "mirror/v2/$model_key" <<<"$keys" \
  && ! grep -qE '^/|//' <<<"$keys"; then pass "sync keys under prefix"; else bad "sync keys under prefix: $keys"; fi
if grep -A3 'resources:' "$work/released-defaults.yaml" | grep -q 'memory: 32Gi'; then pass "platform memory default 32Gi"; else bad "platform memory default"; fi
r="$work/cluster-rbac.yaml"
if [ "$(grep -c 'verbs:' "$r")" = 1 ] && grep -q 'verbs: \["get"\]' "$r" && grep -q 'resourceNames: \["kube-system"\]' "$r" \
  && grep -q 'resources: \["namespaces"\]' "$r" && grep -q 'namespace: kube-system' "$r" \
  && grep -q 'name: cheese-platform$' "$r"; then pass "cluster rbac: get kube-system only"; else bad "cluster rbac: $(cat "$r")"; fi
if grep -q 'kind: ClusterRole$' "$work/released-cluster-scope.yaml" && grep -q 'name: cheese-platform-cluster-id' "$work/released-cluster-scope.yaml"; then
  pass "cluster rbac scope cluster"; else bad "cluster rbac scope cluster"; fi
r="$work/released-cluster.yaml"
if grep -q 'serviceAccountName: cheese-platform$' "$r" && grep -q 'automountServiceAccountToken: true' "$r" \
  && grep -q 'replicas: 2' "$r" && grep -q 'cidr: 10.96.0.1/32' "$r" && grep -q 'cidr: 172.18.0.2/32' "$r"; then
  pass "cluster licence wiring"; else bad "cluster licence wiring"; fi
if grep -qE 'cheese-platform-cluster-id|serviceAccountName: cheese-platform$' "$work/released-minimal.yaml"; then
  bad "no platform token without a cluster licence"; else pass "no platform token without a cluster licence"; fi

# Guards.
expect_fail no-image "no image" "$work/dev" -f "$chart_src/values-quickstart.yaml" --set platform.image.tag=
expect_fail cache-pvc-rolling "needs platform.strategy=Recreate" "$work/rel" "${minimal[@]}" \
  --set platform.cache.type=pvc --set platform.strategy=RollingUpdate
expect_fail classic-key "CHEESE Classic setting" "$work/rel" "${minimal[@]}" --set database.enabled=true
expect_fail image-tag-channel "onprem.imageTag is gone" "$work/rel" "${minimal[@]}" --set onprem.imageTag=latest
expect_fail fingerprint-override "fingerprintOverride is gone" "$work/rel" "${minimal[@]}" --set licensingAgent.fingerprintOverride=x
expect_fail release-and-values "carries release.yaml" "$work/rel" "${minimal[@]}" -f "$chart_src/values-quickstart.yaml"
expect_fail unknown-library "no such library" "$work/rel" "${minimal[@]}" --set platform.libraries.nope.enabled=true
expect_fail no-library "no library selected" "$work/rel" -f "$chart_src/values-minimal.yaml" \
  --set data.existingClaim=x --set releaseSync.bucket=example-bucket --set platform.libraries.mcule-aa-in-stock.enabled=false
expect_fail memory "must equal the memory limit" "$work/rel" "${minimal[@]}" --set platform.resources.limits.memory=30Gi
expect_fail no-licence "platform needs a licence" "$work/rel" -f "$here/site.yaml" --set 'platformUi.ingress.hosts={cheese.test}'
expect_fail wrong-data-key "is not data-signing key" "$work/rel" "${minimal[@]}" \
  --set platform.releasePublicKeyB64=MCowBQYDK2VwAyEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
expect_fail licence-at-root "is at the volume root" "$work/rel" "${minimal[@]}" --set licensingAgent.licenseFile=lic.json
expect_fail partner-token "partner token" "$work/rel" "${minimal[@]}" \
  --set licensingAgent.secret.existingSecret= --set licensingAgent.secret.licenseKey=DMCH-PP-x
expect_fail ui-ingress-hosts "needs platformUi.ingress.hosts" "$work/rel" -f "$here/site.yaml" \
  --set platform.licence.existingSecret=x
expect_fail reserved-env "release contract" "$work/rel" "${minimal[@]}" \
  --set 'platform.extraEnv[0].name=MODEL_ROOT' --set 'platform.extraEnv[0].value=/x'
expect_fail sync-no-bucket "releaseSync.bucket" "$work/rel" -f "$chart_src/values-minimal.yaml" --set data.existingClaim=x
expect_fail sync-endpoint "releaseSync.endpointUrl" "$work/rel" "${minimal[@]}" --set 'releaseSync.endpointUrl=x;y'
expect_fail hostpath-rwx "on a hostPath PV" "$work/dev" -f "$chart_src/values-quickstart.yaml" \
  --set deployment.storage.accessMode=ReadWriteMany
expect_fail kube-version "kubeVersion" "$work/rel" "${minimal[@]}" --kube-version 1.27.9
expect_fail cluster-no-secret "the Secret holding the cluster licence" "$work/rel" "${minimal[@]}" \
  --set platform.licence.clusterBound=true "${api_egress[@]}"
expect_fail cluster-no-egress "needs networkPolicy.apiServer.egressTo" "$work/rel" "${minimal[@]}" \
  --set licensingAgent.enabled=false --set platform.licence.existingSecret=x --set platform.licence.clusterBound=true
expect_fail cluster-rbac-scope "platform.rbac.scope" "$work/rel" "${minimal[@]}" "${cluster[@]}" --set platform.rbac.scope=all
expect_fail replicas "use a whole number, 1 or more" "$work/rel" "${minimal[@]}" --set platform.replicas=0
expect_fail cache-pvc-replicas "needs platform.replicas=1" "$work/rel" "${minimal[@]}" \
  --set platform.cache.type=pvc --set platform.replicas=2
expect_fail reserved-kube-env "release contract" "$work/rel" "${minimal[@]}" \
  --set 'platform.extraEnv[0].name=KUBERNETES_SERVICE_HOST' --set 'platform.extraEnv[0].value=10.0.0.1'
expect_fail custom-libraries-replicas "needs platform.replicas: 1" "$work/rel" "${minimal[@]}" \
  --set platform.customLibraries.enabled=true --set platform.replicas=2
expect_fail custom-libraries-replicas-claim "needs platform.replicas: 1" "$work/rel" "${minimal[@]}" \
  --set platform.customLibraries.enabled=true --set platform.customLibraries.existingClaim=rwx \
  --set platform.replicas=2
expect_fail custom-libraries-rolling "needs platform.strategy: Recreate" "$work/rel" "${minimal[@]}" \
  --set platform.customLibraries.enabled=true --set platform.strategy=RollingUpdate
expect_fail reserved-custom-env "release contract" "$work/rel" "${minimal[@]}" \
  --set 'platform.extraEnv[0].name=CUSTOM_LIBRARIES_DIR' --set 'platform.extraEnv[0].value=/x'

cp -R "$work/rel" "$work/rel-v"
sed -i 's/^version: .*/version: 2026.12.1/' "$work/rel-v/Chart.yaml"
expect_fail version-mismatch "they must be equal" "$work/rel-v" "${minimal[@]}"
cp -R "$work/rel" "$work/rel-f"
sed -i 's#^format: .*#format: onprem-release/2#' "$work/rel-f/release.yaml"
expect_fail release-format "is not supported by this chart" "$work/rel-f" "${minimal[@]}"

# Offline profile: rendered from the package a site receives. RELEASE_YAML selects another release.
release="${RELEASE_YAML:-$here/release.yaml}"
HELM="$HELM" "$here/../scripts/package-offline" "$release" "$work/pkg" >/dev/null
tar -xzf "$work"/pkg/cheese-k8s-*.tar.gz -C "$work/pkg" --strip-components=1
if (cd "$work/pkg" && sha256sum -c --quiet SHA256SUMS); then pass "offline package sums"; else bad "offline package sums"; fi
if [ -x "$work/pkg/install-notebook-kernel" ]; then pass "offline package sdk kernel installer"; else bad "offline package sdk kernel installer"; fi
if [ -x "$work/pkg/check-updates" ]; then pass "offline package update check"; else bad "offline package update check"; fi
off_chart="$(ls "$work"/pkg/cheese-[0-9]*.tgz)"
# The example site: cluster licence, import Job on offline.importNode.
offline=(-f "$work/pkg/values-offline.yaml" -f "$work/pkg/site.example.yaml" "${api_egress[@]}")
digest="sha256:$(printf 'b%.0s' $(seq 64))"
render offline "$off_chart" "${offline[@]}"
render offline-import "$off_chart" "${offline[@]}" --set offline.importMedia=/srv/core --set offline.trustedDigest=$digest \
  --show-only templates/offline-import.yaml
# One-node trial: API and import Job pinned to the licensed node, which the identity Job reads.
offline_node=("${offline[@]}" --set platform.licence.clusterBound=false --set offline.importNode= \
  --set-string 'platform.nodeSelector.kubernetes\.io/hostname=node-1')
render offline-node "$off_chart" "${offline_node[@]}"
# The trial site.yaml as airgap.md describes it: no platform.licence, networkPolicy.apiServer or offline.importNode.
printf '%s\n' 'onprem: {registry: registry.example.com/cheese}' 'platform:' \
  '  nodeSelector: {kubernetes.io/hostname: node-1}' '  libraries: {mcule-aa-in-stock: {enabled: true}}' >"$work/site-trial.yaml"
render offline-trial "$off_chart" -f "$work/pkg/values-offline.yaml" -f "$work/site-trial.yaml"
render offline-node-identity "$off_chart" "${offline_node[@]}" --set offline.identityProbe=true --show-only templates/offline-identity.yaml
render offline-node-import "$off_chart" "${offline_node[@]}" --set offline.importMedia=/srv/core --set offline.trustedDigest=$digest \
  --show-only templates/offline-import.yaml
for name in offline offline-import offline-node offline-node-identity offline-node-import; do
  if $KUBECONFORM -strict -summary -kubernetes-version "$KUBE_VERSION" <"$work/$name.yaml" >"$work/kc.out" 2>&1; then
    pass "kubeconform $name"; else bad "kubeconform $name: $(cat "$work/kc.out")"; fi
  if grep -E '^ +image:' "$work/$name.yaml" | grep -qvE 'image: "registry\.example\.com/cheese/on-prem/cheese/[a-z-]+@sha256:[0-9a-f]{64}"$'; then
    bad "site images $name"; else pass "site images $name"; fi
done
for name in offline offline-node; do
  if grep -qE 'kind: (Job|Ingress|PersistentVolume)' "$work/$name.yaml"; then bad "$name has no job, ingress or PV"; else pass "$name has no job, ingress or PV"; fi
done
r="$work/offline.yaml"
if ! grep -qE 'hostPath|DMC_HOST_ID_FILE|kubernetes.io/hostname' "$r" && grep -q 'automountServiceAccountToken: true' "$r" \
  && grep -q 'cidr: 172.18.0.2/32' "$r"; then pass "offline: no host mounts or pin"; else bad "offline: no host mounts or pin"; fi
if grep -q 'kubernetes.io/hostname: "node-1"' "$work/offline-import.yaml"; then pass "import on importNode"; else bad "import on importNode"; fi
if grep -q 'path: /etc/machine-id' "$work/offline-node.yaml" && grep -q 'egress: \[\]' "$work/offline-node.yaml" \
  && grep -q 'kubernetes.io/hostname: node-1' "$work/offline-node-import.yaml"; then pass "one-node trial: identity, no egress, pinned import"; else bad "one-node trial: identity, no egress, pinned import"; fi
# The importer reads the real render: it must get past the pins to the (absent) media.
mkdir "$work/vol"
out="$(python3 -I "$here/../scripts/import-offline-data" --rendered "$work/offline.yaml" --media "$work/none" --data "$work/vol" --trusted-digest $digest 2>&1 || true)"
if grep -q "none/SHA256SUMS" <<<"$out"; then pass "importer reads the render"; else bad "importer reads the render: $out"; fi
expect_fail offline-sync "releaseSync and licensingAgent off" "$off_chart" "${offline[@]}" --set releaseSync.enabled=true
expect_fail offline-node "licensed kubernetes.io/hostname" "$off_chart" -f "$work/pkg/values-offline.yaml" \
  --set onprem.registry=r.test --set platform.libraries.mcule-aa-in-stock.enabled=true
expect_fail offline-registry "site mirror" "$off_chart" "${offline[@]}" --set onprem.registry=
expect_fail offline-image-digest "release digests" "$off_chart" "${offline[@]}" --set platform.image.digest=$digest
expect_fail offline-dev-chart "packaged release.yaml" "$work/dev" "${offline[@]}"
expect_fail offline-digest "trustedDigest" "$off_chart" "${offline[@]}" --set offline.importMedia=/srv/core
expect_fail offline-cluster-identity "the licence request is the cluster ID" "$off_chart" "${offline[@]}" \
  --set offline.identityProbe=true
expect_fail offline-cluster-import-node "needs offline.importNode" "$off_chart" "${offline[@]}" --set offline.importNode= \
  --set offline.importMedia=/srv/core --set offline.trustedDigest=$digest
expect_fail offline-egress "needs networkPolicy.apiServer.egressTo" "$off_chart" -f "$work/pkg/values-offline.yaml" \
  -f "$work/pkg/site.example.yaml"

# No other profile, online or offline, tells the agent to fetch a data grant.
with_grant="$(cd "$work" && grep -l 'DMCH_PROTECTED_GRANT' ./*.yaml | sort | tr '\n' ' ')"
if [ "$with_grant" = "./released-protected-connected-folder.yaml ./released-protected-connected-ipv6.yaml ./released-protected-connected-recipient.yaml ./released-protected-connected-subnet.yaml ./released-protected-connected.yaml " ]; then
  pass "data grant only with connectedProtected"; else bad "data grant only with connectedProtected: $with_grant"; fi

if [ "$failed" != 0 ]; then echo "chart checks FAILED" >&2; exit 1; fi
echo "all chart checks passed"
