# Install with a connected cluster licence

Complete the [site preparation and media checks](README.md) first. Allow the licensing agent outbound HTTPS only to the licensing origin approved in your handoff, plus the required internal DNS and Kubernetes API routes. The search API uses the internal Kubernetes API to confirm cluster identity. Keep usage forwarding disabled. The application's images and data arrive through your internal mirror and staging process.

1. Use a fresh site namespace and release. Prepare the data PVC and a **separate ReadWriteMany licensing-state PVC** (see [ReadWriteMany state claim](#readwritemany-state-claim)). Its licensing directory must be writable by the single agent (UID 2112, GID 0) and its lease readable by the API (UID 10001). Create the named Kubernetes Secret from the customer activation key in 1Password using the key name `licenseKey`. Keep the value out of values files, transcripts and shell arguments.
2. From the verified handoff, enter the site-specific licensing origin and approved addresses, agent digest, state claim and existing Secret name in the connected policy. Compare the internal API addresses and ports with the target cluster. On a managed control plane list the control-plane subnet, as described under [Kubernetes API addresses](README.md#kubernetes-api-addresses). Use the supplied connected site values and add-on. The kit's `values-offline.yaml` is always applied first and turns on offline mode, so the connected site values must turn it off again. Otherwise the chart stops with `connected protected licensing requires the online agent and does not use offline licence settings`. Check that your site values contain at least:

```yaml
offline:
  enabled: false                 # values-offline.yaml sets true
licensingAgent:
  enabled: true
  prepareDataDir: { enabled: false }   # you prepare the licensing directory yourself
platform:
  licence:
    connectedProtected: true
    existingSecret: ""           # no offline licence Secret
data:
  existingClaim: cheese-data
  stateClaim: cheese-licensing-state
```
3. In the operator file set `connected_policy` to the approved JSON policy and omit `cluster_licence` and `grant`. Your handoff includes the key, compatible kit and add-on, site values, approved profile and image references. From the verified kit, start the agent. It contacts the licensing service itself, activates the key and fetches the signed data grant for this activation and cluster.

```bash
./cheese activate --site "$SITE"
```

4. The command returns when the agent has written its signed lease and the data grant to the state PVC. You do not wait for, download or store a grant file, and you send nothing back to DeepMedChem. To see it yourself:

```bash
kubectl --context "$CONTEXT" -n <namespace> logs deploy/dmch-licensing-agent -c agent | grep 'protected data grant'
# INFO protected data grant written: expires 2027-08-28
kubectl --context "$CONTEXT" -n <namespace> exec deploy/dmch-licensing-agent -c agent -- ls /data/licensing
# agent-state.json  cheese_license_file.json  protected_grant.json
```

   If `activate` reports that there is no data grant and the log says `protected data grant not available (404 no_protected_scope)`, the licence has no protected scope registered yet. Contact DeepMedChem; nothing is wrong at your site. The agent asks again at its next renewal (daily) or when its pod restarts. Then repeat `activate`. Keep the agent and state PVC in place. If you resume in a fresh shell, set `SITE` to the saved operator file and reopen the same verified kit.

   Run `activate` once, before the first install. On an installed site it stops with `activate requires a new or agent-only installation`; you do not need it there. After a pod restart, reschedule or worker replacement the agent reuses the activation stored on the state claim. To confirm, compare the activation ID in `agent-state.json` before and after:

```bash
kubectl --context "$CONTEXT" -n <namespace> exec deploy/dmch-licensing-agent -c agent -- cat /data/licensing/agent-state.json
```
5. [Import the selected stock catalogues and model](README.md#import-the-stock-catalogues-and-model) onto the data claim. Stage the encrypted packages in their own media directory, then run:

```bash
./cheese import --site "$SITE" --media "$PACKAGE_DIR_ON_MEDIA_NODE"
./cheese install --site "$SITE"
```

[Verify the site](README.md#verify-the-site-and-operate-it). Routine lease renewal reuses the activation and the API reads the renewed lease in place. The data grant has its own expiry. In its last 14 days the agent fetches a replacement at a daily renewal. The grant ends with your licence, so a trial licence of two weeks or less is in that window from its first day. The running API does not read the agent's file: it uses the copy that `install` verified and stored in the cluster. Once the agent log shows a new `protected data grant written`, run `./cheese update --site "$SITE"` in a maintenance window before the old grant expires; the API restarts with the new copy. If you do not, the stored copy goes stale and the API stops when it expires. When the agent has to activate again, it fetches a grant for the new activation at once; the stored copy is bound to the old one, so run `./cheese update --site "$SITE"` then too. A rebuilt cluster is a new installation: start again at step 1.

If DeepMedChem issues your grant by hand instead, set `grant` in `operator.yaml` to that file. It is verified the same way and takes precedence. `./cheese activate --site "$SITE" --output "$INITIAL_LEASE"` also exports the signed lease for that procedure.

## ReadWriteMany state claim

The licensing-state claim needs `ReadWriteMany`. Block-storage classes such as EKS `gp3` and `gp2` are `ReadWriteOnce` only. Use any RWX class your platform provides, such as NFS, Azure Files or Google Filestore.

On EKS, Amazon EFS works:

1. Create an EFS file system with a mount target in each node subnet. Give the mount targets a security group that allows TCP 2049 from the cluster security group.
2. Install the `aws-efs-csi-driver` EKS add-on.
3. Create a static PersistentVolume for the file system and bind the claim to it by name:

```yaml
apiVersion: v1
kind: PersistentVolume
metadata:
  name: cheese-licensing-state
spec:
  capacity: { storage: 1Gi }
  accessModes: [ReadWriteMany]
  persistentVolumeReclaimPolicy: Retain
  storageClassName: ""
  csi:
    driver: efs.csi.aws.com
    volumeHandle: fs-0123456789abcdef0
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: cheese-licensing-state
  namespace: <namespace>
spec:
  accessModes: [ReadWriteMany]
  storageClassName: ""
  volumeName: cheese-licensing-state
  resources:
    requests: { storage: 1Gi }
```

On any platform, create the `licensing` directory on the claim, owned by 2112:0 with mode 0755, using a one-off pod with any small shell image mirrored to your registry. Your namespace's Pod Security level must allow it to run as root once; otherwise ask the storage administrator to create the directory.

```bash
kubectl --context "$CONTEXT" -n <namespace> run cheese-state-init --rm -i --restart=Never \
  --image=registry.example.org/cheese/busybox:1.36 --overrides='{"spec":{"imagePullSecrets":[{"name":"cheese-registry"}],
    "containers":[{"name":"init","image":"registry.example.org/cheese/busybox:1.36",
      "command":["sh","-c","mkdir -p /state/licensing && chown 2112:0 /state/licensing && chmod 0755 /state/licensing && ls -ldn /state/licensing"],
      "volumeMounts":[{"name":"state","mountPath":"/state"}]}],
    "volumes":[{"name":"state","persistentVolumeClaim":{"claimName":"cheese-licensing-state"}}]}}'
```

The output should end with `drwxr-xr-x ... 2112 0 ... /state/licensing`.
