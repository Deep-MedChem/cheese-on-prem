# Disconnected install: the short path

`site-install` runs the Helm and kubectl steps of [airgap.md](airgap.md) from the unpacked kit. Set `KUBE_CONTEXT` to the intended Kubernetes context.
It needs kubectl, Helm and Python 3.9+ and reads every site fact from `site.yaml`.

**Before you start** (airgap.md, steps 1-3): kit and images verified and imported; a namespace
with `default-deny-egress.yaml`, the data PVC and the registry pull Secret; `site.yaml` copied from
`site.example.yaml` and edited. With `--media`, the namespace must admit the import Job's `hostPath`
volume (airgap.md, top).

```bash
SITE=(--context "$KUBE_CONTEXT" --namespace cheese)

./site-install identity "${SITE[@]}" > reply.txt        # 1. send reply.txt (the cluster ID) to DeepMedChem;
                                                        #    replace the networkPolicy block in site.yaml
                                                        #    with the lines it prints

./site-install deploy "${SITE[@]}" --license license.json \
  --media /srv/cheese-core --core-digest sha256:<core digest>   # 2. import, install, verify
```

`--media` is the extracted core bundle in a folder on `offline.importNode`. If the storage team imported the data
on a host, use `--data-present` instead of `--media` and `--core-digest`.

For a [one-node trial](airgap.md#one-node-trial), set `site.yaml` as described there: `identity` then
reports the node's identity, and `--media` is on that node.

| Later | Command |
|---|---|
| Application update, same data | in the new kit, with your `site.yaml`: `./site-install deploy "${SITE[@]}"` |
| New or updated library | the same, plus `--media` and `--core-digest` |
| Licence renewal | `./site-install deploy "${SITE[@]}" --license new.json --replace-license` |
| Is there an update? | on a connected workstation: `./check-updates --key-file <file>`, see airgap.md |
| Roll back | `helm rollback`, see airgap.md |

Each run applies `site.yaml` as the complete configuration: values set any other way are dropped.
It checks that a cluster licence names this cluster (a one-node file is checked by the API when it starts), and stores the licence only with `--license`, never replaces a different one without
`--replace-license`, and deletes nothing. The API is unavailable while its libraries load.

**After an error**, fix the cause and repeat the command. Imported data is verified again, not
copied again; a running import is waited for. A Job that cannot start, pods that keep
restarting, or a pod no node can take for a minute (the scheduler's reason is printed) end the
command at once instead of after the timeout (`--timeout`, default 2h).

**Interrupted deploy.** If `site-install` was killed, Helm can stay in `pending-install` or
`pending-upgrade`. Check that nobody else is deploying, then look at
`helm history cheese -n cheese`: run `helm rollback cheese <last deployed revision> -n cheese`, or
`helm uninstall cheese -n cheese` if there is none (your PVC and Secrets stay). Then repeat the command.
