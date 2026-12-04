# Install with a connected cluster licence

Complete the [site preparation](README.md#prepare-the-site) first. Allow the licensing agent outbound HTTPS only to the licensing origin approved in your handoff, plus the required internal DNS and Kubernetes API routes. The search API uses the internal Kubernetes API to confirm cluster identity. Keep usage forwarding disabled. The application's images and data arrive through your internal mirror and staging process.

Everything you need is in your 1Password item and the delivery. You make your own recipient key at the site and send nothing to DeepMedChem: no key, no lease, no identity reply. The delivered packages are the same for every site. The licensing service issues a small header per package for your key, and `personalise` puts it on the packages you imported. If DeepMedChem prepared packages for a key you sent beforehand, follow [Packages prepared for a key you sent](#packages-prepared-for-a-key-you-sent) instead.

Run the steps in order on the Linux staging workstation. The `./cheese` commands run from the verified kit directory. Messages from the installer name its own commands as `protected-site …`; run the `./cheese` command of the same name (`deploy` is `./cheese install`).

1. **Get the delivery.** [Download the delivery](README.md#download-the-delivery). The same three download commands are printed in your handoff item: run them from there, because the kit that holds this guide is itself in the download. Then check and extract the kit and add-on archives as described under [Receive and stage the release](README.md#receive-and-stage-the-release). It worked when every `sha256sum -c` line ends in `OK` and `./cheese --version` prints the release in your item.
2. **Mirror the images.** [Push the images to your registry](README.md#push-the-images-to-your-registry): the ordinary pair, the protected API, its paired UI and the licensing agent. It worked when `crane digest` prints the handoff digest for each.
3. **Prepare the namespace.** Use a fresh site namespace and release. Create the default-deny egress policy, the image-pull Secret and the Ingress as described under [Receive and stage the release](README.md#receive-and-stage-the-release). Prepare the data PVC and a **separate ReadWriteMany licensing-state PVC** (see [ReadWriteMany state claim](#readwritemany-state-claim)). Its licensing directory must be writable by the single agent (UID 2112, GID 0) and its lease readable by the API (UID 10001). Create the named Kubernetes Secret from the `Activation key` in your item using the key name `licenseKey`. Keep the value out of values files, transcripts and shell arguments: save it to a private file and create the Secret from that file. A trailing newline in the file is harmless with agent images from 4 December 2026 on.

   ```bash
   kubectl --context "$CONTEXT" -n <namespace> create secret generic <key Secret name> --from-file=licenseKey=<private key file>
   ```
4. **Fill in the site files.** <a id="site-file-placeholders"></a>The delivery holds a folder `site/` with four files. DeepMedChem has filled in everything it knows; what only your site knows is a `<...>` placeholder. Copy `delivery/site/` to a private folder, replace each placeholder listed below and leave everything else as delivered. Paths in `operator.yaml` are relative to that file.

   | File | Replace these placeholders |
   | --- | --- |
   | `operator.yaml` (the operator file) | `context`: your kubeconfig context. `namespace`: the site namespace. `cluster_uid`: the UID printed by the first command below. `url`: the HTTPS address your users open, such as `https://cheese.example.org`. `runtime_image`: your registry host and repository key in front of the delivered repository and digest. The paths to the add-on, the profile and the four key files are delivered as paths beside the operator file: unpack the connected add-on to `protected-addon/` there and copy `profile.json`, `publisher.pem` and `grant-issuer.pem` from the delivery next to it. Step 5 writes your key pair to `private/recipient.pem` and `recipient.pub.pem`. |
   | `site-protected.yaml` (Helm values) | `onprem.registry`: your registry host and repository key. `data.existingClaim` and `data.stateClaim`: the data claim and the state claim, such as `cheese-data` and `cheese-licence-state`. `offline.importNode`: the name of the media node. `networkPolicy.apiServer.egressTo`: the Kubernetes API Service address and the control-plane subnets, with the ports under `egressPorts`. `networkPolicy.ingressFrom`: who may reach the UI, see [the Ingress note](README.md#receive-and-stage-the-release). The agent key Secret is delivered as `dmch-license-key`; create it under that name in step 3. |
   | `site-stock-import.yaml` (import-only values) | `onprem.registry`, `data.existingClaim` and `networkPolicy.apiServer` with the same values as in `site-protected.yaml`. `offline.importNode`: the name of the media node. |
   | `connected.json` (connected policy) | `agent_image`: your registry host and repository key in front of the delivered repository and digest. `state_claim`: the state claim. The licensing origin, its approved addresses, the agent digest and the key Secret name are delivered filled in. |

   Find the cluster UID, the Kubernetes API Service address and the API server addresses with:

   ```bash
   kubectl --context "$CONTEXT" get namespace kube-system -o jsonpath='{.metadata.uid}{"\n"}'
   kubectl --context "$CONTEXT" -n default get service kubernetes -o jsonpath='{.spec.clusterIP}{"\n"}'
   kubectl --context "$CONTEXT" -n default get endpointslices -l kubernetes.io/service-name=kubernetes \
     -o jsonpath='{range .items[*].endpoints[*]}{.addresses[0]}{"\n"}{end}'
   ```

   List the Service address as a `/32`. On a managed control plane list the control-plane subnets instead of the single API server addresses, as described under [Kubernetes API addresses](README.md#kubernetes-api-addresses). Set `egressPorts` to the ports your API servers use: 443, 6443 or both.

   A site that writes its own files uses the kit's [operator.example.yaml](operator.example.yaml) and the values examples in this guide as the reference. The kit's `values-offline.yaml` is always applied first and turns on offline mode, so the connected site values must turn it off again. Otherwise the chart stops with `connected protected licensing requires the online agent and does not use offline licence settings`. The delivered `site-protected.yaml` already contains at least:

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
     stateClaim: cheese-licence-state
   ```

   The delivered operator file has these lines and no `cluster_licence` or `grant`. The two key files do not exist yet; the next step makes them. Then set `SITE` to the absolute path of the operator file.

   ```yaml
   connected_policy: ./connected.json
   recipient_key: ./private/recipient.pem          # private half, stays at the site
   recipient_public_key: ./recipient.pub.pem       # public half, given to every command
   ```

5. **Make the recipient key pair,** once:

   ```bash
   mkdir -p -m 700 "$(dirname "$SITE")/private"
   ./cheese keygen --site "$SITE"
   ```

   It prints both paths and the `fingerprint (sha256)` of the key. The private file has mode 0600 and is never replaced: a second run keeps it and prints the same fingerprint. Back it up now. The first key a licence is activated with stays bound to it, so a lost private key means asking DeepMedChem to reset the licence.
6. **Activate.** The agent starts, activates the licence key with the licensing service and fetches the signed lease, the data grant and one package header per library for your key.

   ```bash
   ./cheese activate --site "$SITE"
   ```

   It worked when the last line starts with `The agent holds its signed lease, the data grant and the package headers for the recipient key`, followed by your fingerprint. This takes up to three minutes. Otherwise read the agent log and see [When activate stops](#when-activate-stops):

   ```bash
   kubectl --context "$CONTEXT" -n <namespace> logs deploy/dmch-licensing-agent -c agent | tail
   ```

7. **Import the data.** [Import the selected stock catalogues and model](README.md#import-the-stock-catalogues-and-model) onto the data claim. On a managed cluster, where the data claim cannot be mounted on a workstation, use the Kubernetes Job route described there. The stock media is `delivery/stock`, and `CORE_CHECKSUM_DIGEST` is `sha256:` followed by the item's `Stock media checksum list sha256`. One run imports the model and every catalogue named under `Libraries` in the item, as enabled in `site-stock-import.yaml`. Copy the encrypted packages from the delivery into their own directory on the media worker, then import them:

   ```bash
   ./cheese import-stock --site "$SITE" --media "$STOCK_MEDIA" --data "$MOUNTED_DATA_PVC" --digest "$CORE_CHECKSUM_DIGEST"
   ./cheese import --site "$SITE" --media "$PACKAGE_DIR_ON_MEDIA_NODE"
   ```

   The stock import worked when the model and each stock catalogue named under `Libraries` report `ok` or `present`, one line each. The package import ends with `<n> protected packages are on volume claim <claim>. Next: protected-site personalise`.
8. **Personalise the packages.** This verifies the grant and the headers on your workstation, then writes your header over the first bytes of each imported package. The data is not copied. Allow the time of one read of the packages.

   ```bash
   ./cheese personalise --site "$SITE"
   ```

   It worked when it ends with `<n> protected packages on volume claim <claim> carry the headers for site <site id> and recipient key <fingerprint>`. After an error or interruption run it again: finished packages are checked and left alone.
9. **Install.**

   ```bash
   ./cheese install --site "$SITE"
   ```

   It worked when it prints `CHEESE <release> with <n> protected libraries is installed and verified` and the expiry date of the stored data grant. Allow for the [warm-up](README.md#verify-the-site-and-operate-it) before that line. If it says the packages do not carry the headers of the agent's grant, run step 8 and then this step again.
10. **Verify** through your site URL, as described under [Verify the site and operate it](README.md#verify-the-site-and-operate-it):

    ```bash
    ./cheese verify --site "$SITE"
    ```

    It worked when the command prints `<database> / <release>: catalogued and searched successfully` for every stock catalogue and protected library under `Libraries` in the item and exits 0.

If you resume in a fresh shell, set `SITE` to the saved operator file and reopen the same verified kit. Every step can be repeated.

## When activate stops

The agent stays installed and activated in each case. Keep it and the state PVC in place.

| What you see | What to do |
| --- | --- |
| Agent log: `recipient_mismatch`. `activate` ends with `registered for a different recipient key`, or `data grant is for the recipient key …, not for --recipient-public-key`. | The key file is not the one this licence was first activated with. Put the original `recipient_key` and `recipient_public_key` files back and repeat `activate`. If the private key is lost, contact DeepMedChem. |
| Agent log: `protected data grant not available (404 no_protected_scope)`. | The licence is not yet registered for protected data. Contact DeepMedChem; nothing is wrong at your site. Then repeat `activate`. |
| `the agent has written no data grant` after the three minutes, without either line above (for example `503` in the log). | The grant is not there yet. Repeat `activate`. The agent also asks again by itself at its daily renewal and when its pod restarts. |
| `the agent holds no package header for …` | Restart the agent with the `rollout restart` command that `activate` prints, then repeat `activate`. |
| `activate requires a new or agent-only installation` | The site is already installed. You do not need `activate` there. |
| `ERROR: helm: Error: context deadline exceeded` after about ten minutes, agent pod not ready. | The agent could not activate. Read its log (`kubectl -n <namespace> logs deploy/dmch-licensing-agent -c agent`): the usual causes are a wrong key in the Secret or no route to the licensing service. Correct it, restart the agent with `kubectl -n <namespace> rollout restart deploy/dmch-licensing-agent` and repeat `activate`. The Helm release may stay at revision 1 `failed`; `install` upgrades over it. |

Run `activate` before the first install only. After a pod restart, reschedule or worker replacement the agent reuses the activation stored on the state claim. To confirm, compare the activation ID before and after:

```bash
kubectl --context "$CONTEXT" -n <namespace> exec deploy/dmch-licensing-agent -c agent -- cat /data/licensing/agent-state.json
```

## Renewal

Routine lease renewal reuses the activation and the API reads the renewed lease in place. The data grant has its own expiry. In its last 14 days the agent fetches a replacement at a daily renewal. The grant ends with your licence, so a trial licence of two weeks or less is in that window from its first day. The running API does not read the agent's file: it uses the copy that `install` verified and stored in the cluster. Once the agent log shows a new `protected data grant written`, run `./cheese update --site "$SITE"` in a maintenance window before the old grant expires; the API restarts with the new copy. If you do not, the stored copy goes stale and the API stops when it expires. When the agent has to activate again, it fetches a grant for the new activation at once; the stored copy is bound to the old one, so run `./cheese update --site "$SITE"` then too. A renewed grant names the same headers, so the packages stay as they are. If `update` ever says the packages do not carry the headers of the agent's grant, run `./cheese personalise --site "$SITE"` and then `update`. After importing new protected packages for an update, run `personalise` before `update` as well. A rebuilt cluster is a new installation: start again at step 3.

## Check for and apply an update

1. **Check.** From the kit you installed, on a workstation that can reach `licensing.deepmedchem.com`, run:

   ```bash
   ./check-updates --key-file /private/activation.key
   ```

   It only reports: it downloads nothing and changes nothing. It sends your licence key, the kit's version and the library releases in `release.yaml`. If you installed fewer libraries than the release lists, add `--library ID=RELEASE` once for each entry under `libraries` in your `operator.yaml`. Exit status 0 means up to date, 10 means an update is available, 1 is an error. On 10, ask DeepMedChem for the matching kit and add-on. A corrected kit with the same version number is not reported by this check: DeepMedChem tells you directly and sends its checksum.
2. **Stage.** Download and verify the new delivery as in step 1 of the install. Push the changed images to your registry by digest. Keep the previous kit, site files and data for recovery. From the new kit, set `SITE` to the absolute path of the updated `operator.yaml`. If protected libraries changed, the agent must first hold the grant and package headers for the new releases, which DeepMedChem registers before sending the update. Restart it with `kubectl --context "$CONTEXT" -n <namespace> rollout restart deploy/dmch-licensing-agent` and wait for two new lines in its log: `package headers written: …`, which must list the changed libraries, and after it `protected data grant written: expires …`. Then run `./cheese import --site "$SITE" --media "$PACKAGE_DIR_ON_MEDIA_NODE"` and `./cheese personalise --site "$SITE"`. For a changed stock catalogue or model, repeat the stock import of step 7.
3. **Apply and verify.** In a maintenance window run `./cheese update --site "$SITE"`, then `./cheese verify --site "$SITE"`. `verify` checks the expected releases and runs a search against each library at your site URL. Allow about 35 minutes if the API restarts.

An update that changes the licensing agent image follows a separate procedure. Ask DeepMedChem before applying one.

## Packages prepared for a key you sent

Use this path only when your handoff says the packages were built for a recipient public key you sent to DeepMedChem ([Prepare the site](README.md#prepare-the-site), step 4). Leave `recipient_public_key` out of the operator file and set `recipient_key` to the private key you already hold. Skip steps 5 and 8: run `activate`, the two imports, `install` and `verify`. `activate` then ends with `The agent holds its signed lease and the data grant`.

If DeepMedChem issues your grant by hand on this path, set `grant` in `operator.yaml` to that file. It is verified the same way and takes precedence. `./cheese activate --site "$SITE" --output "$INITIAL_LEASE"` also exports the signed lease for that procedure. A site with `recipient_public_key` always uses the grant its agent fetched.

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
  name: cheese-licence-state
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
  name: cheese-licence-state
  namespace: <namespace>
spec:
  accessModes: [ReadWriteMany]
  storageClassName: ""
  volumeName: cheese-licence-state
  resources:
    requests: { storage: 1Gi }
```

On any platform, create the `licensing` directory on the claim, owned by 2112:0 with mode 0755, using a one-off pod. Use the delivered backend image that you mirrored in step 2 (the `dmc-platform-backend` entry under `Images` in the item): no extra image is delivered for this. Your namespace's Pod Security level must allow it to run as root once; otherwise ask the storage administrator to create the directory.

```bash
BACKEND_IMAGE=registry.example.org/cheese/<backend repository>@sha256:<backend digest, from Images in the item>
kubectl --context "$CONTEXT" -n <namespace> run cheese-state-init --rm -i --restart=Never \
  --image="$BACKEND_IMAGE" --overrides='{"spec":{"imagePullSecrets":[{"name":"cheese-registry"}],
    "containers":[{"name":"init","image":"'"$BACKEND_IMAGE"'","securityContext":{"runAsUser":0},
      "command":["sh","-c","mkdir -p /state/licensing && chown 2112:0 /state/licensing && chmod 0755 /state/licensing && ls -ldn /state/licensing"],
      "volumeMounts":[{"name":"state","mountPath":"/state"}]}],
    "volumes":[{"name":"state","persistentVolumeClaim":{"claimName":"cheese-licence-state"}}]}}'
```

The output should end with `drwxr-xr-x ... 2112 0 ... /state/licensing`.
