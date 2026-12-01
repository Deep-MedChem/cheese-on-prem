{{/*
deployment.target → storage and ingress class names. An explicit
deployment.storage.className / deployment.ingress.className wins.
  local: hostPath PV (cheese-local-manual), nginx
  aws:   gp3 (RWO) or efs-sc (RWX), alb
*/}}

{{- define "cheese.storageClass" -}}
{{- $d := .Values.deployment -}}
{{- if $d.storage.className -}}
{{- $d.storage.className -}}
{{- else if eq $d.target "local" -}}
cheese-local-manual
{{- else if eq $d.target "aws" -}}
{{- if eq $d.storage.accessMode "ReadWriteMany" -}}efs-sc{{- else -}}gp3{{- end -}}
{{- else -}}
{{- fail (printf "deployment.target %q is not supported (use 'local' or 'aws'; azure is deprecated)" $d.target) -}}
{{- end -}}
{{- end -}}

{{- define "cheese.ingressClass" -}}
{{- $d := .Values.deployment -}}
{{- if $d.ingress.className -}}
{{- $d.ingress.className -}}
{{- else if eq $d.target "aws" -}}
alb
{{- else -}}
nginx
{{- end -}}
{{- end -}}
