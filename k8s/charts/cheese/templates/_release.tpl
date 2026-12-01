{{/*
The release this chart serves, as YAML: release.yaml packaged in the chart
(format onprem-release/1), else .Values.release (unreleased checkouts).
*/}}
{{- define "cheese.release" -}}
{{- $file := .Files.Get "release.yaml" -}}
{{- if $file -}}
{{- $r := fromYaml $file -}}
{{- if hasKey $r "Error" }}{{ fail (printf "release.yaml is not valid YAML: %s" $r.Error) }}{{ end -}}
{{- if not (regexMatch "^onprem-release/1(\\.[0-9]+)?$" (toString $r.format)) -}}
{{- fail (printf "release.yaml format %q is not supported by this chart (reads onprem-release/1)" (toString $r.format)) -}}
{{- end -}}
{{- if ne (toString $r.product) "cheese" }}{{ fail (printf "release.yaml is for product %q, not cheese" (toString $r.product)) }}{{ end -}}
{{- if or (ne (toString $r.version) .Chart.Version) (ne (toString $r.version) (toString .Chart.AppVersion)) -}}
{{- fail (printf "release.yaml is version %s but the chart is version %s / appVersion %s; they must be equal" (toString $r.version) .Chart.Version (toString .Chart.AppVersion)) -}}
{{- end -}}
{{- if .Values.release -}}
{{- fail "this chart is a release (it carries release.yaml): remove `release:` from your values" -}}
{{- end -}}
{{- toYaml $r -}}
{{- else -}}
{{- toYaml (.Values.release | default (dict)) -}}
{{- end -}}
{{- end -}}

{{/* True ("true") when the chart carries release.yaml. */}}
{{- define "cheese.isRelease" -}}
{{- if .Files.Get "release.yaml" }}true{{ end -}}
{{- end -}}

{{/*
Libraries to serve, in release order, as a JSON list of
{database_id, release_id, manifest_sha256, key_id}. Fails on an empty
selection or on a database_id the release does not have.
*/}}
{{- define "cheese.libraries" -}}
{{- $rel := include "cheese.release" . | fromYaml -}}
{{- $want := .Values.platform.libraries | default (dict) -}}
{{- $idRe := "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$" -}}
{{- $known := list -}}
{{- $out := list -}}
{{- range $i, $d := ($rel.data | default list) -}}
{{- $db := toString $d.database_id -}}
{{- $known = append $known $db -}}
{{- if dig $db "enabled" false $want -}}
{{- $relId := toString $d.release_id -}}
{{- if not (and (regexMatch $idRe $db) (regexMatch $idRe $relId)) }}{{ fail (printf "release data[%d]: invalid database_id/release_id %q/%q" $i $db $relId) }}{{ end -}}
{{- if not (regexMatch "^[0-9a-f]{64}$" (toString $d.manifest_sha256)) }}{{ fail (printf "release data[%d] (%s): manifest_sha256 must be 64 hex" $i $db) }}{{ end -}}
{{- $out = append $out (dict "database_id" $db "release_id" $relId "manifest_sha256" (toString $d.manifest_sha256) "key_id" ($d.key_id | default "")) -}}
{{- end -}}
{{- end -}}
{{- range $db, $cfg := $want -}}
{{- if and (kindIs "map" $cfg) $cfg.enabled (not (has $db $known)) -}}
{{- fail (printf "platform.libraries.%s is enabled but this release has no such library (available: %s)" $db (join ", " $known)) -}}
{{- end -}}
{{- end -}}
{{- if not $out -}}
{{- fail (printf "no library selected: enable at least one under platform.libraries (available: %s)" (join ", " $known)) -}}
{{- end -}}
{{- toJson $out -}}
{{- end -}}

{{/*
LOCAL_LIBRARY_MANIFESTS_JSON. Built by concatenation: toJson would sort the keys,
and the order is the release's library order. Ids are validated above.
*/}}
{{- define "cheese.libraryManifestsJson" -}}
{{- $mount := trimSuffix "/" .Values.data.mountPath -}}
{{- $parts := list -}}
{{- range (include "cheese.libraries" . | fromJsonArray) -}}
{{- $parts = append $parts (printf "%q:%q" .database_id (printf "%s/releases/%s/%s/manifest.json" $mount .database_id .release_id)) -}}
{{- end -}}
{{- printf "{%s}" (join "," $parts) -}}
{{- end -}}

{{/* The model entry (platform.modelId) as JSON {id, release_id, manifest_sha256, key_id}. */}}
{{- define "cheese.model" -}}
{{- $rel := include "cheese.release" . | fromYaml -}}
{{- $want := .Values.platform.modelId -}}
{{- $found := dict -}}
{{- range ($rel.models | default list) -}}
{{- if eq (toString .id) $want }}{{ $found = . }}{{ end -}}
{{- end -}}
{{- if not $found }}{{ fail (printf "the release has no model %q (release models[].id)" $want) }}{{ end -}}
{{- if not (regexMatch "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$" (toString $found.release_id)) }}{{ fail (printf "release model %s: invalid release_id" $want) }}{{ end -}}
{{- if not (regexMatch "^[0-9a-f]{64}$" (toString $found.manifest_sha256)) }}{{ fail (printf "release model %s: manifest_sha256 must be 64 hex" $want) }}{{ end -}}
{{- toJson (dict "id" (toString $found.id) "release_id" (toString $found.release_id) "manifest_sha256" (toString $found.manifest_sha256) "key_id" ($found.key_id | default "")) -}}
{{- end -}}

{{/*
RELEASE_PUBLIC_KEY_B64. The backend trusts one data key, so every selected
library and the model must name the same key_id. When the release lists that
key, the configured key must match its sha256 (over the DER bytes).
*/}}
{{- define "cheese.releasePublicKey" -}}
{{- $rel := include "cheese.release" . | fromYaml -}}
{{- $ids := list -}}
{{- range (include "cheese.libraries" . | fromJsonArray) }}{{ if .key_id }}{{ $ids = append $ids .key_id }}{{ end }}{{ end -}}
{{- $model := include "cheese.model" . | fromJson -}}
{{- if $model.key_id }}{{ $ids = append $ids $model.key_id }}{{ end -}}
{{- $ids = uniq $ids -}}
{{- if gt (len $ids) 1 }}{{ fail (printf "the selected libraries and model are signed by different keys (%s); this backend trusts one" (join ", " $ids)) }}{{ end -}}
{{- $entry := dict -}}
{{- if $ids -}}
{{- range ($rel.keys | default list) }}{{ if eq (toString .key_id) (first $ids) }}{{ $entry = . }}{{ end }}{{ end -}}
{{- if not $entry }}{{ fail (printf "key %s is not in the release keyring" (first $ids)) }}{{ end -}}
{{- if ne (toString $entry.purpose) "data-signing" }}{{ fail (printf "key %s is not a data-signing key" (first $ids)) }}{{ end -}}
{{- end -}}
{{- $b64 := .Values.platform.releasePublicKeyB64 | default $entry.public_key_b64 | default "" | nospace -}}
{{- if not $b64 }}{{ fail "platform.releasePublicKeyB64 is empty and the release does not carry the data-signing public key" }}{{ end -}}
{{- if not (regexMatch "^[A-Za-z0-9+/]+=*$" $b64) }}{{ fail "platform.releasePublicKeyB64 is not base64" }}{{ end -}}
{{- with $entry.sha256 -}}
{{- if ne (b64dec $b64 | sha256sum) (toString .) -}}
{{- fail (printf "platform.releasePublicKeyB64 is not data-signing key %s (sha256 %s expected)" (first $ids) (toString .)) -}}
{{- end -}}
{{- end -}}
{{- $b64 -}}
{{- end -}}

{{/*
Files every pod start needs, as "<path>=<sha256>" lines: each library's
manifest.json and the model's manifest.json.
*/}}
{{- define "cheese.releaseChecks" -}}
{{- $mount := trimSuffix "/" .Values.data.mountPath -}}
{{- range (include "cheese.libraries" . | fromJsonArray) }}
{{ printf "%s/releases/%s/%s/manifest.json=%s" $mount .database_id .release_id .manifest_sha256 }}
{{- end }}
{{- $m := include "cheese.model" . | fromJson }}
{{ printf "%s/models/%s/manifest.json=%s" $mount $m.manifest_sha256 $m.manifest_sha256 }}
{{- end -}}
