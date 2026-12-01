# Image pulls <kbd>☸️ k8s</kbd> <kbd>⏱ 12-hour token</kbd>

The chart pulls from `815935788477.dkr.ecr.us-east-1.amazonaws.com` with the
Secret `onprem.pullSecret` (default `cheese-ecr-pull`), an ECR token of the role
`arn:aws:iam::815935788477:role/cheese-onprem-pull`. **The token expires after
12 hours**: the next pod reschedule, node replacement or upgrade then fails with
`ImagePullBackOff`. Pick one option below. Your node role (EKS included) cannot
pull instead: the repositories grant only `cheese-onprem-pull`, no other account.

## Option 1: mirror the images into your registry

Nothing expires and nodes need no route to AWS. Copy the images once per release.

| Image | Values key | Rewritten by `onprem.registry` |
|---|---|---|
| `on-prem/cheese/dmc-platform-backend@<digest>` | `platform.image` | yes |
| `on-prem/cheese/cheese-search-ui@<digest>` | `platformUi.image` | yes |
| `on-prem/licensing/dmch-licensing-agent` (`licensingAgent.image.digest`/`.tag`) | `licensingAgent.image` | yes, unless `licensingAgent.image.registry` is set |
| `public.ecr.aws/aws-cli/aws-cli:<tag>@<digest>` (release sync Job) | `releaseSync.image` | **no**: set `releaseSync.image.repository` |

`onprem.registry: registry.example.com/cheese` prefixes the repository paths
(`registry.example.com/cheese/on-prem/cheese/…@sha256:…`). Your exact list:

```bash
helm template cheese <chart> -n cheese -f values-minimal.yaml -f my-site.yaml \
  | grep -oE 'image: "?[^" ]+' | sed -E 's/^image: "?//' | sort -u
```

Copy **by digest**: the chart pulls by digest, so the mirror must serve the same one.

```bash
SRC=815935788477.dkr.ecr.us-east-1.amazonaws.com
DST=registry.example.com/cheese
aws ecr get-login-password --profile dmch-cheese --region us-east-1 \
  | skopeo login -u AWS --password-stdin "$SRC"
skopeo copy --all --preserve-digests \
  docker://$SRC/on-prem/cheese/dmc-platform-backend@sha256:<digest> \
  docker://$DST/on-prem/cheese/dmc-platform-backend:<release>
# same for cheese-search-ui and dmch-licensing-agent; aws-cli without its tag:
skopeo copy --all --preserve-digests docker://public.ecr.aws/aws-cli/aws-cli@sha256:<digest> \
  docker://$DST/aws-cli/aws-cli:<tag>
skopeo inspect --raw docker://$DST/on-prem/cheese/dmc-platform-backend:<release> | sha256sum   # = <digest>
```

`crane copy <src>@sha256:… <dst>:<tag>` works too; skopeo refuses `tag@digest`. Then:

```yaml
onprem:
  registry: registry.example.com/cheese
  pullSecret: my-registry-pull          # your registry's Secret, or "" if nodes authenticate
releaseSync:
  image: { repository: registry.example.com/cheese/aws-cli/aws-cli }   # keep the chart's tag
```

## Option 2: your own secret tooling

Anything that rewrites `cheese-ecr-pull` (`kubernetes.io/dockerconfigjson`, key
`815935788477.dkr.ecr.us-east-1.amazonaws.com`) within 12 h. External Secrets
Operator, for example (**not tested by us**; fields from ESO's `ECRAuthorizationToken` docs):

```yaml
apiVersion: generators.external-secrets.io/v1alpha1
kind: ECRAuthorizationToken
metadata: { name: cheese-ecr, namespace: cheese }
spec:
  region: us-east-1
  role: arn:aws:iam::815935788477:role/cheese-onprem-pull
  auth:
    secretRef:
      accessKeyIDSecretRef: { name: cheese-aws-credentials, key: AWS_ACCESS_KEY_ID }
      secretAccessKeySecretRef: { name: cheese-aws-credentials, key: AWS_SECRET_ACCESS_KEY }
---
apiVersion: external-secrets.io/v1
kind: ExternalSecret
metadata: { name: cheese-ecr-pull, namespace: cheese }
spec:
  refreshInterval: 8h
  target:
    name: cheese-ecr-pull
    template:
      type: kubernetes.io/dockerconfigjson
      data:
        .dockerconfigjson: '{"auths":{"815935788477.dkr.ecr.us-east-1.amazonaws.com":{"auth":"{{ printf "%s:%s" .username .password | b64enc }}"}}}'
  dataFrom:
    - sourceRef:
        generatorRef: { apiVersion: generators.external-secrets.io/v1alpha1, kind: ECRAuthorizationToken, name: cheese-ecr }
```

## Option 3: the example CronJob

[`../manifests/ecr-refresh/ecr-refresh.yaml`](../manifests/ecr-refresh/ecr-refresh.yaml),
every 8 h, one container (the chart's pinned aws-cli image): assumes
`cheese-onprem-pull` with the key in `cheese-aws-credentials` (the sync's Secret;
`AWS_SESSION_TOKEN` optional) and PATCHes the Secret through the Kubernetes API.
Non-root, read-only root, token only in a memory `emptyDir`, nothing printed.

Its Role grants only `patch` on `cheese-ecr-pull`, so create the Secret first
([README](../README.md#the-three-secrets)): `create` cannot be limited to one
name, and would let the job create any Secret in the namespace.

```bash
kubectl apply -f k8s/manifests/ecr-refresh/ecr-refresh.yaml   # other namespace: edit `namespace: cheese`
kubectl -n cheese create job --from=cronjob/ecr-refresh ecr-refresh-now
```

## Verify

```bash
kubectl -n cheese logs job/ecr-refresh-now                     # renewed cheese-ecr-pull at <time>
kubectl -n cheese get cronjob ecr-refresh                      # LAST SCHEDULE within 8 h (after the first scheduled run)
kubectl -n cheese get secret cheese-ecr-pull \
  -o jsonpath='{.type} {.metadata.annotations.ecr-refresh/renewed-at}{"\n"}'   # kubernetes.io/dockerconfigjson <time>
kubectl -n cheese get secret cheese-ecr-pull -o jsonpath='{.data.\.dockerconfigjson}' \
  | base64 -d | jq -r '.auths | keys[]'                        # the registry host; never print .auth
kubectl -n cheese run pull-check --rm -i --restart=Never --image-pull-policy=Always \
  --image=815935788477.dkr.ecr.us-east-1.amazonaws.com/on-prem/licensing/dmch-licensing-agent:latest \
  --overrides='{"spec":{"imagePullSecrets":[{"name":"cheese-ecr-pull"}]}}' \
  --command -- python -c "print('pull ok')"                    # a real pull with the Secret
```

The patch keeps `creationTimestamp`; `ecr-refresh/renewed-at` is the renewal time.

## Notes

- One failed run leaves the old token ~4 h of life: alert on failed `ecr-refresh`
  Jobs (`kubectl -n cheese get jobs`), not on a single retry.
- Job log `curl: (22) … 404`: the Secret does not exist; `403`: Role or namespace
  mismatch; AWS `AccessDenied`: the key cannot assume the role (rotated, revoked).
- `ImagePullBackOff` with `403`/`denied` at install: the Secret was made with the
  raw key, not the role profile.
- Air-gapped clusters: option 1, plus [the data volume](pvc-data-runbook.md#fill-it-without-network-access-air-gapped)
  and a [v0 licence file](licensing-agent.md#v0-an-offline-licence-file).
