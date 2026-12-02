{{/* Chart-wide labels. */}}
{{- define "cheese.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "cheese.labels" -}}
helm.sh/chart: {{ include "cheese.chart" . }}
app.kubernetes.io/name: cheese
app.kubernetes.io/instance: {{ .Release.Name }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: cheese
{{- end }}

{{/* Per-component labels. Pass (list $ "<component>"). */}}
{{- define "cheese.componentLabels" -}}
{{- $root := index . 0 -}}
{{- $component := index . 1 -}}
{{ include "cheese.labels" $root }}
app.kubernetes.io/component: {{ $component }}
{{- end -}}

{{- define "cheese.componentSelectorLabels" -}}
{{- $root := index . 0 -}}
{{- $component := index . 1 -}}
app.kubernetes.io/name: cheese
app.kubernetes.io/instance: {{ $root.Release.Name }}
app.kubernetes.io/component: {{ $component }}
{{- end -}}

{{/* Release-prefixed name for per-release objects (Jobs, cluster RBAC). */}}
{{- define "cheese.fullname" -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/*
Image reference. Pass (list $ <image values> "<release component>").
Precedence: image.digest > release.yaml digest > image.tag; none → render fails.
Registry: image.registry if the key is set (may be ""), else onprem.registry.
*/}}
{{- define "cheese.image" -}}
{{- $root := index . 0 -}}
{{- $img := index . 1 -}}
{{- $component := index . 2 -}}
{{- $registry := $root.Values.onprem.registry | default "" -}}
{{- if hasKey $img "registry" }}{{ $registry = $img.registry | default "" }}{{ end -}}
{{- $rel := include "cheese.release" $root | fromYaml -}}
{{- $relImage := dig "components" $component "image" (dict) $rel | default (dict) -}}
{{- $repo := $img.repository -}}
{{- $ref := "" -}}
{{- if $img.digest -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" $img.digest) }}{{ fail (printf "%s: image.digest %q is not sha256:<64 hex>" $component $img.digest) }}{{ end -}}
{{- $ref = printf "%s@%s" $repo $img.digest -}}
{{- else if $relImage.digest -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" $relImage.digest) }}{{ fail (printf "release.yaml: components.%s.image.digest is not sha256:<64 hex>" $component) }}{{ end -}}
{{- $ref = printf "%s@%s" ($relImage.repository | default $repo) $relImage.digest -}}
{{- else if $img.tag -}}
{{- $ref = printf "%s:%s" $repo (toString $img.tag) -}}
{{- else -}}
{{- fail (printf "%s: no image. A released chart takes the digest from release.yaml; this chart has none for it, so set image.tag (unreleased checkouts and kind only) or image.digest." $component) -}}
{{- end -}}
{{- if $registry }}{{ printf "%s/%s" (trimSuffix "/" $registry) $ref }}{{ else }}{{ $ref }}{{ end -}}
{{- end -}}

{{/* imagePullSecrets block from onprem.pullSecret. Pass root context. */}}
{{- define "cheese.imagePullSecrets" -}}
{{- with .Values.onprem.pullSecret -}}
imagePullSecrets:
  - name: {{ . }}
{{- end -}}
{{- end -}}

{{/* existingSecret if set, else the chart's name. Pass (list <existingSecret> <default>). */}}
{{- define "cheese.secretName" -}}
{{- $existing := index . 0 -}}
{{- $default := index . 1 -}}
{{- if $existing }}{{ $existing }}{{ else }}{{ $default }}{{ end -}}
{{- end -}}

{{/*
Pod annotations plus a checksum of the Secret the chart renders for the pod, so
a changed Secret rolls the pods. Skipped for existingSecret (not visible here).
Pass (list $root $podAnnotations $existingSecret "/<secret template>.yaml").
*/}}
{{- define "cheese.podAnnotations" -}}
{{- $root := index . 0 -}}
{{- $ann := index . 1 -}}
{{- $existing := index . 2 -}}
{{- $secretTemplate := index . 3 -}}
{{- with $ann }}{{ toYaml . }}{{ "\n" }}{{ end }}
{{- if not $existing }}checksum/secret: {{ include (print $root.Template.BasePath $secretTemplate) $root | sha256sum | quote }}{{ end }}
{{- end -}}

{{/* revisionHistoryLimit: component key, else chart-wide, else 10. Pass (list $root <component values>). */}}
{{- define "cheese.revisionHistoryLimit" -}}
{{- $root := index . 0 -}}
{{- $cfg := index . 1 -}}
{{- $v := $root.Values.revisionHistoryLimit -}}
{{- if and (kindIs "map" $cfg) (hasKey $cfg "revisionHistoryLimit") -}}
{{- $v = $cfg.revisionHistoryLimit -}}
{{- end -}}
{{- if or (kindIs "invalid" $v) (eq (toString $v) "") -}}
{{- $v = 10 -}}
{{- end -}}
{{- $v | int -}}
{{- end -}}

{{/* --- volumes ------------------------------------------------------------ */}}

{{/* Data claim: releases/ and models/. */}}
{{- define "cheese.dataClaimName" -}}
{{- .Values.data.existingClaim | default .Values.data.pvcName -}}
{{- end -}}

{{/* State claim: licence folder + agent state; data.stateClaim or the data claim. */}}
{{- define "cheese.stateClaimName" -}}
{{- .Values.data.stateClaim | default (include "cheese.dataClaimName" .) -}}
{{- end -}}

{{/* Pod volume name for the state claim: "state" if separate, else "data". */}}
{{- define "cheese.stateVolumeName" -}}
{{- if eq (include "cheese.stateClaimName" .) (include "cheese.dataClaimName" .) -}}data{{- else -}}state{{- end -}}
{{- end -}}

{{/* --- licence agent ------------------------------------------------------ */}}

{{- define "cheese.licensingAgentSecretName" -}}
{{- include "cheese.secretName" (list .Values.licensingAgent.secret.existingSecret "dmch-license-key") -}}
{{- end -}}

{{- define "cheese.licensingAgentServiceAccountName" -}}
{{- $sa := .Values.licensingAgent.serviceAccount -}}
{{- if $sa.name }}{{ $sa.name }}{{ else }}dmch-licensing-agent{{ end -}}
{{- end -}}

{{/* Licence file path relative to the state claim root. */}}
{{- define "cheese.licenseFileRelPath" -}}
{{- $v := .Values.licensingAgent.licenseFile | default "" | trimPrefix "/" -}}
{{- if not $v }}{{ fail "licensingAgent.licenseFile is empty" }}{{ end -}}
{{- $v -}}
{{- end -}}

{{/* Folder of the licence file; pods mount it, so it cannot be the claim root. */}}
{{- define "cheese.licenseDir" -}}
{{- $rel := include "cheese.licenseFileRelPath" . -}}
{{- $d := dir $rel -}}
{{- if or (eq $d ".") (eq $d "") -}}
{{- fail (printf "licensingAgent.licenseFile %q is at the volume root; pods mount its folder, so use e.g. \"licensing/%s\"." $rel (base $rel)) -}}
{{- end -}}
{{- $d -}}
{{- end -}}

{{/* --- kube-system reader (licence agent; platform with a cluster licence) -- */}}

{{- define "cheese.platformServiceAccountName" -}}
{{- $sa := .Values.platform.serviceAccount -}}
{{- if $sa.name }}{{ $sa.name }}{{ else }}cheese-platform{{ end -}}
{{- end -}}

{{/*
`get` on the kube-system Namespace only. scope namespace = Role in kube-system;
cluster = ClusterRole narrowed by resourceNames.
dict: root, key (values path), component, name, sa, rbac.
*/}}
{{- define "cheese.kubeSystemReader" -}}
{{- $root := .root -}}
{{- if not (has .rbac.scope (list "namespace" "cluster")) -}}
{{- fail (printf "%s.rbac.scope %q is not supported (use 'namespace' or 'cluster')" .key .rbac.scope) -}}
{{- end -}}
{{- $kind := ternary "Role" "ClusterRole" (eq .rbac.scope "namespace") }}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: {{ $kind }}
metadata:
  name: {{ .name }}
  {{- if eq $kind "Role" }}
  namespace: kube-system
  {{- end }}
  labels:
    {{- include "cheese.componentLabels" (list $root .component) | nindent 4 }}
rules:
  - apiGroups: [""]
    resources: ["namespaces"]
    resourceNames: ["kube-system"]
    verbs: ["get"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: {{ $kind }}Binding
metadata:
  name: {{ .name }}
  {{- if eq $kind "Role" }}
  namespace: kube-system
  {{- end }}
  labels:
    {{- include "cheese.componentLabels" (list $root .component) | nindent 4 }}
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: {{ $kind }}
  name: {{ .name }}
subjects:
  - kind: ServiceAccount
    name: {{ .sa }}
    namespace: {{ $root.Release.Namespace }}
{{- end -}}
