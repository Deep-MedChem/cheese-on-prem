{{/* Ingress for one Service. Pass (list $ <ingress values> "<name>" "<component>" <service port> "<values path>"). */}}
{{- define "cheese.ingress" -}}
{{- $root := index . 0 -}}
{{- $ing := index . 1 -}}
{{- $name := index . 2 -}}
{{- $component := index . 3 -}}
{{- $port := index . 4 -}}
{{- $where := index . 5 -}}
{{- if not $ing.hosts }}{{ fail (printf "%s.ingress.enabled=true needs %s.ingress.hosts" $where $where) }}{{ end -}}
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {{ $name }}
  labels:
    {{- include "cheese.componentLabels" (list $root $component) | nindent 4 }}
  {{- with $ing.annotations }}
  annotations:
    {{- toYaml . | nindent 4 }}
  {{- end }}
spec:
  ingressClassName: {{ $ing.className | default (include "cheese.ingressClass" $root) }}
  {{- with $ing.tls }}
  tls:
    {{- toYaml . | nindent 4 }}
  {{- end }}
  rules:
    {{- range $ing.hosts }}
    - host: {{ . | quote }}
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: {{ $name }}
                port:
                  number: {{ $port }}
    {{- end }}
{{- end -}}
