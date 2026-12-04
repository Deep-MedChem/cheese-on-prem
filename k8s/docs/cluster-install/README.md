# Install CHEESE on your Kubernetes cluster

Start here if your DeepMedChem handoff names a **protected Kubernetes installation**. You will run the CHEESE V2 browser and search API at one internal HTTPS address. Your installation uses the Kubernetes kit, the protected add-on and the database releases listed together in your delivery item. Check that the item names your site and release before opening the media.

## Start with the Kubernetes CLI

Use the `cheese` executable at the root of your verified Kubernetes kit. From that directory, run `./cheese --help` and `./cheese --version`. You can also put the verified kit directory on your workstation PATH. Keep the executable with its kit helpers when moving it. Each installation command takes an explicit site file and checks the live cluster UID against it.

**Choose a cluster-bound licence for Kubernetes.** Both modes below survive worker replacement. The node-bound file is for a separate single-node trial. The protected Kubernetes CLI accepts only the two cluster modes.

## Choose the guide named in your handoff

| Your site's network policy | Your installation guide | What you receive for licensing |
| --- | --- | --- |
| CHEESE runs without internet access | [Offline cluster licence](offline.md) | A signed file for the cluster and a matching signed data grant |
| One licensing agent may reach the approved licensing service over HTTPS | [Connected cluster licence](connected.md) | An activation key. You make your own recipient key and the agent fetches the signed data grant itself |

Both licences follow the cluster across worker replacements. Image and database transfer use your staging host and internal registry in both guides. Permission for the licensing agent to connect does not imply permission for application workloads to download data. If your handoff omits the mode, release, add-on or approved catalogue list, give the delivery contact the missing field before installing. An operator using an assistant can also give it the [site operator instructions](AGENTS.md).

The connected agent activates the customer key at `https://licensing.deepmedchem.com` and renews its lease automatically. It also fetches the protected data grant for that activation; you handle no grant file. For the offline mode, send the UID and recipient public key together so DeepMedChem can return the signed licence and grant in one delivery. Read the UID with `kubectl --context "$CONTEXT" get namespace kube-system -o jsonpath='{.metadata.uid}'`. You do not need the kit for this step; `./cheese identity` from the kit prints the same value.

## Prepare the site

Use the [2026.12.0 capacity sheet and database sizes](capacity-2026.12.0.md) to choose catalogues and size the data volume, staging disk and registry. It lists all 14 standard databases and the seven opt-in Legacy collections.

1. Give DeepMedChem your chosen mode, Kubernetes version, namespace, registry Docker endpoint and repository key, approved database IDs, StorageClass or claim, ingress class, HTTPS hostname and access-control requirements. Name the people who will receive the private handoff and review a test search. Exchange credential values through the restricted 1Password handoff.
2. Provide Linux/amd64 workers, a CNI enforcing NetworkPolicy, internal DNS, a TLS certificate trusted by your clients and storage reachable from the workers eligible to run CHEESE. Use the allocatable memory, disk and scratch requirements of your **specific catalogue roster**. Protected libraries use non-swapping memory at runtime. Allow room on the data volume for the active and rollback releases, plus staging space for an update.
   The protected 2026.12.0 rehearsal used eight synthon libraries and one enumerated in-stock catalogue. Use these figures for that selection:

   **Recommended setup**

   | Item | Recommendation | Why |
   | --- | --- | --- |
   | Worker for the API | One Linux/amd64 node with 16 vCPU and 128 GiB RAM, reserved for CHEESE by a label and taint. | The API pod requests 99 GiB of memory and must fit on one node. A 128 GiB node offers about 121 GiB **allocatable**. A 96 GiB node cannot schedule the pod. |
   | Second worker | Optional. Same size, in the zone of the data volume, pulling from the same registry. | Without it, draining the worker stops search until the node returns and the libraries reload. |
   | Swap | None. | Decrypted libraries live in memory-backed volumes that count toward the pod limit. |
   | Data volume | 100 GiB ReadWriteOnce on SSD block storage. | The eight encrypted packages occupy 39.5 GiB (about 42 GB). The selected stock catalogue and model add less than 1 GB. The rest is room for an update and a rollback copy. |
   | Licensing state | 1 GiB ReadWriteMany, connected mode only. | Shared by the licensing agent and the API. |
   | Node disk | 50 GiB free for images and logs. Add about 42 GiB if the import reads staged media from the worker. | Pulled images take about 7 GiB on the node. The pods write almost nothing to node disk. |
   | Registry | 5 GiB in Artifactory or another internal OCI registry. | The delivered images are about 3 GiB compressed. The rest is room for the next release. |
   | Kubernetes | 1.28 or newer, a CNI enforcing NetworkPolicy, an ingress controller with a TLS certificate. | The chart refuses older versions. The rehearsal ran on Kubernetes 1.37. |
   | First search after an API restart | Allow 26–38 minutes. Do not shorten the start-up probe. | The eight protected libraries load into memory before the API is ready. The chart waits up to two hours. |

   **Pods of one installation**

   Requests and limits as the 2026.12.0 kit renders them for this selection, with the memory measured in the rehearsal.

   | Pod | Runs | CPU request | Memory request | Memory limit | Measured memory |
   | --- | --- | ---: | ---: | ---: | ---: |
   | API (`cheese-platform`) | Always, one replica | 2 (no limit) | 99 GiB | 99 GiB | 77 GiB peak |
   | UI (`cheese-platform-ui`) | Always, one replica | 0.1 | 256 MiB | 1 GiB | 68 MiB |
   | Licensing agent | Always, connected mode only | 0.01 (limit 0.2) | 32 MiB | 128 MiB | 19 MiB |
   | Stock import job | Once per install or update | 0.5 | 256 MiB | 1 GiB | not recorded |
   | Protected package import job | Once per install or update | 0.1 | 256 MiB | 256 MiB | not recorded |

   Of the API's 77 GiB peak, 41 GiB are the decrypted libraries held in memory, about 22 GiB the search engine and the rest file cache. The limit of 99 GiB also covers protected scratch in memory.

   **All 14 standard databases on the same worker**

   A full install of 2026.12.0 with the eight synthon libraries and all six in-stock catalogues ran on one worker of this size. The kit rendered the same API request and limit of 99 GiB: the memory plan in the profile covers the protected packages, and the stock catalogues share that limit.

   | Measure | Result |
   | --- | --- |
   | Ready after the first start | 38 minutes, no restarts. |
   | API memory, sampled every 60 s | 73.0 GiB at ready. Highest sample 74.2 GiB, after single-user similarity, shape, ESP and substructure searches run one after another. |
   | CPU while loading | About 1 core for most of the load, 4–10 cores near the end. |
   | Node memory requested after install | 83% of allocatable, so a second API replica does not fit on the same worker. |
   | Data volume used in that install | 150 GiB. One full copy of all 14 takes 58.65 GiB. |
   | Whole install by a first-time operator | About 1 hour 45 minutes, including download, both imports and the first start. |

   Concurrent searches across all 14 have not been measured. The four-user and eight-user figures below are from the nine-library selection.

   **CPU measured on the 16 vCPU worker**

   | Phase | Measured |
   | --- | --- |
   | Loading the libraries at start | About 4 cores on average for 24–28 minutes. |
   | Idle | Under 0.01 core. |
   | One user, similarity search, 100 hits | 0.7–4.4 s per library, 3–4 CPU-seconds per search. |
   | Four users searching all nine libraries in turn | About 5 cores, median response 2.8 s, slowest 5.0 s, no errors. |
   | Eight or more simultaneous searches | The API answers HTTP 429 to the searches it cannot start at once. Retry them. Accepted searches finished within 6 s. |

   A worker with fewer than 16 vCPU has not been tested. Shape, ESP and substructure searches under load have not been measured; CPU demand depends on query type and concurrency.

   For a different selection, add up the files for your approved catalogues in the capacity sheet. Size **four locations** separately:

   - **Staging workstation and import worker.** Reserve disk for the files each holds. The workstation receives encrypted packages, stock data, model, SDK, image layouts and the kit. The import worker needs space for the staged media it reads. S3 or transferred media can supply the files. A customer-owned S3 bucket is optional.
   - **Data PVC.** Add the sizes of the selected stock data, model and encrypted packages. During an update, count the active files, changed incoming files and any distinct versions retained for rollback. Allow additional room for import and filesystem overhead.
   - **Registry and node image storage.** Give the internal registry space for the mirrored images and retained versions. Allow separate node disk for pulled and unpacked image layers.
   - **Licensing state.** Connected mode also needs a [separate writable ReadWriteMany claim](connected.md#readwritemany-state-claim). Offline mode uses the signed cluster file and grant.

   **Large enumerated catalogues and optional Legacy downloads.** Plan for the bulk data to live in S3 or on low-cost persistent disk. Size worker RAM for the search engine, active indexes and cache; measure CPU, storage throughput and latency for the intended queries. The largest enumerated catalogue in the 2026.12.0 delivery has 7.55 million records. This protected kit imports the released catalogues to the data PVC and searches the mounted files. A delivery may also grant download rights for separately provisioned Legacy clustered indexes. Their bulk storage is separate from the standard data PVC. Leave all Legacy collections unselected unless the site owner requests specific names and confirms their sizes and storage destination. The protected installation and its verification cover the selected V2 libraries. Serving Legacy searches requires a compatible engine and a verified integration at the site.

   One eligible worker can serve the installation. For worker maintenance, provide another worker with sufficient allocatable memory, access to the data volume in its zone and access to the same image registry. Qualify larger catalogue selections by measuring cold-start and peak memory under representative concurrent searches.

3. On the site workstation, have Bash, kubectl, Helm 3, crane, OpenSSL 3, sha256sum and Python 3.9+ with PyYAML. Use a Linux workstation: the protected installer does not support Helm 4 or LibreSSL. The offline Python SDK is optional and the installation does not use it. Its wheelhouse is on the stock media at `sdk/wheelhouse`: in a downloaded delivery that is `delivery/stock/sdk/wheelhouse`, and its files are in the stock media's `SHA256SUMS`. The wheels need CPython 3.11 on Linux x86-64. For a shared Jupyter server, the kit's `./install-notebook-kernel` takes that folder as its first argument. Select the intended context and verify the site identity. The installer needs namespace deployment permissions and the scoped grant for reading the identity of the `kube-system` namespace. Your platform administrator can provision the required permissions.
   The *installer account* also reads the `kubernetes` Service and lists its EndpointSlices in `default`. Check with the same account that will install the release. Each command below should print `yes`.

   ```bash
   : "${CONTEXT:?Set CONTEXT to the target kubeconfig context}"
   kubectl --context "$CONTEXT" auth can-i get namespace/kube-system
   kubectl --context "$CONTEXT" auth can-i get service/kubernetes -n default
   kubectl --context "$CONTEXT" auth can-i list endpointslices.discovery.k8s.io -n default
   ```

4. **Offline licence only.** A connected site makes its key later with `./cheese keygen` and sends nothing: continue with [Receive and stage the release](#receive-and-stage-the-release). Generate the site's X25519 recipient key on a private filesystem. Keep a recoverable private copy under site control. Send the **public** key, its verified fingerprint and site identifier to your delivery contact. For initial registration, run the commands below in an empty private directory. For an existing site, reuse its key. Rebuilding the cluster changes the UID.

```bash
umask 077
kubectl --context "$CONTEXT" get namespace kube-system -o jsonpath='{.metadata.uid}{"\n"}'
# First registration only. On a repeat visit, use the existing private key.
if [ -e recipient.pem ]; then
  echo "Using the existing site key"
else
  openssl genpkey -algorithm X25519 -out recipient.pem
fi
openssl pkey -in recipient.pem -pubout -out recipient.pub.pem &&
  (set -o pipefail; openssl pkey -pubin -in recipient.pub.pem -outform DER | tail -c 32 | sha256sum)
```

Send the printed namespace UID, `recipient.pub.pem`, and the SHA-256 printed for its raw X25519 public key. Confirm the fingerprint with the delivery contact through the agreed second channel.

### Kubernetes API addresses

The search API confirms the cluster identity through the Kubernetes API when it starts and once a day, and that is its only permitted egress. Your site values list where it may connect under `networkPolicy.apiServer.egressTo`. The installer compares the list with the live `kubernetes` Service and its EndpointSlices before it writes anything.

- **Self-managed control plane.** List the Service address and each API server address as a single address (`/32`, or `/128` on IPv6).
- **Managed control plane (EKS, AKS, GKE).** The provider replaces the API server addresses without notice. List the Service address and the control-plane subnet instead: on EKS, the cluster subnets chosen when the cluster was created. List every one of them, up to 16: a subnet may hold no API server today and receive one later. A block may be `/16` or narrower (`/64` on IPv6) and must be private address space. The API pod can reach every address in a listed block on the API ports.

```yaml
networkPolicy:
  apiServer:
    egressTo:
      - ipBlock: { cidr: 10.100.0.1/32 }      # kubernetes Service
      - ipBlock: { cidr: 192.168.64.0/19 }    # control-plane subnet
      - ipBlock: { cidr: 192.168.96.0/19 }
    egressPorts: [443]
```

```bash
kubectl --context "$CONTEXT" -n default get service kubernetes -o jsonpath='{.spec.clusterIP}{"\n"}'
kubectl --context "$CONTEXT" -n default get endpointslices -l kubernetes.io/service-name=kubernetes \
  -o jsonpath='{range .items[*].endpoints[*]}{.addresses[0]}{"\n"}{end}'
```

If the installer reports API addresses that your site values do not cover, the control plane has moved. Add the addresses or the subnet to the site values and to the import-only values, then repeat the command. On an installed site run `./cheese update --site "$SITE"` with the corrected values. A running API whose policy no longer covers the control plane keeps serving for up to 7 days while it retries, and cannot start again until the values are corrected.

## Receive and stage the release

Open your recipient-restricted 1Password share. [Download the delivery](#download-the-delivery) with the links in the item on the approved staging workstation, or receive it on approved offline media. Use the item's `Kit sha256` and `Add-on sha256` values to check the kit and add-on **before extraction**, then check their `SHA256SUMS`. Verify the release manifest (`release.yaml sha256`), profile (`Profile sha256`), trust keys (`Publisher key sha256`, `Grant issuer key sha256`), image digests (`Images`), model and selected database versions (`Libraries`) against the same item. Use the site files and mode-specific add-on from your delivery. Keep the previous working set together for recovery.

The site files are not in the kit. They come with the delivery, in the folder `site/`: `site/operator.yaml` (the operator file), `site/site-protected.yaml` (Helm values), `site/site-stock-import.yaml` (import-only values) and, for a connected licence, `site/connected.json`. DeepMedChem has filled in everything it knows. What only your site knows is marked with a `<...>` placeholder. Copy `delivery/site/` to a private site directory, replace each placeholder and leave everything else as delivered. Keep the profile and the add-on at the paths `operator.yaml` names. The connected guide [lists the placeholders](connected.md#site-file-placeholders). A site that writes its own files uses the kit's [operator.example.yaml](operator.example.yaml) and the values examples in this guide as the reference. Set `SITE` to the absolute path of your `operator.yaml` for the examples below. The operator file contains paths to credentials. Store the credential values in the private files. Relative paths in `operator.yaml` resolve beside that file. Keep a versioned copy with each approved release. Copy archive and profile SHA-256 values as 64 hex digits. Copy the full runtime image reference, including its registry path and `@sha256:` digest.

| Value | Where it comes from |
| --- | --- |
| Kubernetes context, namespace, data claim, optional state claim, ingress URL and registry repository key | Your platform administrator. Confirm where the data volume can attach after a worker moves. |
| Helm release name, chart filename, add-on, site and import values, image digests, expected database/release pairs | Your delivery item. Use its exact Helm release name even when your namespace has a different name. |
| Media paths on the staging host and the import worker, private paths for keys/grants, and writable paths for outputs | Your site operator. An import Job reads the worker's media path. |
| Licensing policy, key Secret and initial lease output | The connected installation only. Your delivery contact supplies the approved origin and the site confirms how to reach it. |

For each archive, use the expected checksum from the item: `Kit sha256` for the kit and `Add-on sha256` for the add-on. Run the following in a private staging directory with the archive filename, digest and archive root for this delivery. Repeat for the add-on.

```bash
printf '%s  %s\n' "$EXPECTED_SHA256" "$ARCHIVE" | sha256sum -c - &&
  tar -xzf "$ARCHIVE" &&
  (cd "$ARCHIVE_ROOT" && sha256sum -c --quiet SHA256SUMS)
```

For Artifactory, request the **Docker registry endpoint** and repository key from the registry administrator. For example, image names under a path-based registry may begin with `registry.example.org/cheese/`. Use a registry of your own: the protected renderer refuses an AWS ECR address (`is not a site mirror`). Without Artifactory, any OCI registry that every eligible worker can pull from will do, including one you run inside the cluster. Give it storage that survives the loss of a worker, or the API cannot start on another one. Authenticate to the registry host using the site's push credential on the staging host. Use a separate read-only robot credential for the Kubernetes image-pull Secret. Install the site's CA on the staging host and every eligible worker. [Push the delivered images](#push-the-images-to-your-registry) and verify every mirrored reference with `crane digest` against the handoff. Include the protected API and paired UI and, for connected licensing, the agent. Mirror the ordinary backend and UI pair named in the kit's `release.yaml` as well: the stock import Job runs the ordinary backend image. A successful push of the base images alone covers only part of the delivery.

Prepare the dedicated namespace, default-deny egress policy, storage, image-pull Secret and site ingress using the names in your handoff. Create the Ingress yourself, outside the Helm release: the protected installer refuses a release that contains one. Route your HTTPS hostname to the Service `cheese-platform-ui` on its `http` port (3000); the UI forwards API requests itself. The chart's NetworkPolicy lets only the sources named under `networkPolicy.ingressFrom` in your site values reach the UI, and the default is the namespace `ingress-nginx`. With any other ingress set it, or the site answers `504 Gateway Time-out` although every pod is ready: for a controller in another namespace, a `namespaceSelector` naming that namespace; for a load balancer that sends traffic straight to pod addresses (an AWS ALB with target type `ip`), an `ipBlock` for each subnet the load balancer sits in. The installer requires the image-pull Secret `cheese-registry` of type `kubernetes.io/dockerconfigjson` in the namespace, even when your registry allows anonymous pulls. Without it, `activate` and `install` stop with `no registry credential Secret cheese-registry`. Create it from a private Docker config file holding the read-only robot credential, or with an empty credential list for an anonymous registry:

```bash
# Read-only robot credential, from a private Docker config file
kubectl --context "$CONTEXT" -n <namespace> create secret generic cheese-registry \
  --type=kubernetes.io/dockerconfigjson --from-file=.dockerconfigjson=<private config.json>
# Anonymous registry
kubectl --context "$CONTEXT" -n <namespace> create secret generic cheese-registry \
  --type=kubernetes.io/dockerconfigjson --from-literal=.dockerconfigjson='{"auths":{}}'
```

The import job may need a narrowly scoped mount on the media worker. The search API must remain schedulable on another eligible worker. Follow **only the licence guide selected above** to activate and deploy.

## Download the delivery

If your delivery item contains a read-only AWS key and a release folder, follow the download command in the item on the approved staging workstation. Verify the supplied checksums there. Keep the delivery credentials on the staging workstation. For a disconnected cluster, transfer the verified files through your site's approved channel.

Use this section when your 1Password item carries the two files `downloads.txt` and `SHA256SUMS`. You need no DeepMedChem or AWS account. The item's `Download checksum list sha256` is the SHA-256 of this `SHA256SUMS` file; compare it with `sha256sum SHA256SUMS` after saving the file. The three commands below are also printed in the item, so you can run them before you have the kit: the kit is itself part of the download. Each line of `downloads.txt` is a file path, a space and an HTTPS link. **The links are secrets**: anyone who has one can download that file. Keep `downloads.txt` in a private directory and out of tickets, chat and assistant prompts. The links expire 7 days after they were made.

Have free disk for the whole delivery on the staging workstation: about 42 GB for the protected libraries of the 2026.12.0 roster, plus the stock media and the images. Save both files in a private directory and run there:

```bash
mkdir -p delivery && cd delivery
while read -r path url; do curl -fL --retry 5 -C - --create-dirs -o "$path" "$url" || break; done < ../downloads.txt
sha256sum -c ../SHA256SUMS
```

It worked when `sha256sum` prints `OK` for every file and no warning. The loop stops at the first file it cannot fetch.

- **Interrupted, or a file is reported `FAILED`.** Run the loop again. It resumes a partial file and skips the bytes it already has. Then repeat the `sha256sum` line. If the same file fails again, delete that file and run the loop once more.
- **`The requested URL returned error: 403`.** The links have expired. Ask your delivery contact for a new `downloads.txt`. The files you already have stay valid.

The `delivery` folder now holds the kit and add-on archives, the stock media under `stock/`, the encrypted packages, the site files under `site/` and one folder per image under `images/`. Continue with the archive check under [Receive and stage the release](#receive-and-stage-the-release).

## Push the images to your registry

Each folder under `images/` in the delivery is one image as an OCI layout, already checked by `SHA256SUMS`. You push the folders from your disk. No access to a DeepMedChem registry is needed. Log in to your registry with the push credential, then push the ordinary backend and UI pair from the verified kit directory. `--registry` is your Docker registry endpoint and repository key, the same value as `onprem.registry` in your site values:

```bash
crane auth login registry.example.org -u <site-push-user> --password-stdin < /private/push-token
./transfer-images import --registry registry.example.org/cheese \
  --release release.yaml --release-sha256 <release.yaml sha256 from the item> --media "$DELIVERY/images"
```

It prints one line per image with its digest, and fails unless the registry serves the release digest. Repeat it after an error.

Push every other folder (the protected API, its paired UI and, for connected licensing, the agent) to the repository and digest that the item's `Images` field gives for that folder:

```bash
DIGEST=sha256:<digest of this image, from Images in the item>
TARGET=registry.example.org/cheese/<repository of this image, from Images in the item>
crane push "$DELIVERY/images/<folder>" "$TARGET:sha256-${DIGEST#sha256:}"
crane digest "$TARGET:sha256-${DIGEST#sha256:}"      # must print the value of DIGEST
```

The folder is pushed whole, with every platform, so the digest stays the one in the handoff. Your values and operator file keep referring to the image as `<repository>@sha256:…`.

If you have pull access to a source registry instead of folders, copy each image by the digest in the handoff with `crane copy SOURCE@sha256:… TARGET@sha256:…` and no `--platform` option: a single-platform copy has a different digest, and the push fails or the installer refuses the image.

## Import the stock catalogues and model

Use this step when your selected licence guide calls for the ordinary-data import. You need the verified kit directory, your import-only site values, the stock/model media and the trusted digest of the media's root checksum list. In a downloaded delivery the stock media is the folder `delivery/stock`. Set `import_values` in the operator file to your import-only Helm values. One run imports the model and every stock catalogue enabled in those values. Run one import at a time.

The import always renders the chart in offline mode, also for a connected site. The import-only values therefore need the cluster licence setting and the same Kubernetes API egress as your site values, or the import does not render. For example, `site-stock-import.yaml`:

```yaml
data:
  existingClaim: cheese-data
onprem:
  registry: registry.example.org/cheese
platform:
  licence:
    clusterBound: true            # also for a connected site: the import renders in offline mode
  libraries:                      # every stock catalogue named under Libraries in your item
    mcule-aa-in-stock: { enabled: true }
    mcule-in-stock: { enabled: true }
networkPolicy:
  apiServer:
    egressTo:                     # copy from your site values
      - ipBlock: { cidr: 10.96.0.1/32 }
      - ipBlock: { cidr: 192.0.2.10/32 }
    egressPorts: [443, 6443]
offline:
  importNode: <media worker>      # only for the import Job below
```

A delivery can carry up to six in-stock catalogues: `chemspace-screening`, `enamine-aa`, `mcule-aa-in-stock`, `mcule-in-stock`, `mcule-unnatural-aa-in-stock` and `molport-in-stock`. Enable each one that is named under `Libraries` in your item, here and in your site values, and list each with its release under `libraries` in the operator file. The delivered `site/` files already do this.

Set the trusted digest from the item's `Stock media checksum list sha256` field, with the `sha256:` prefix. It is the SHA-256 of the stock media's own root checksum list, `stock/SHA256SUMS`. That list is the signed list of the whole release archive, so it names thousands of files your delivery does not contain. Do not run `sha256sum -c` on it yourself: it reports every absent file as `FAILED open or read`. The import checks the files it copies against it, and the delivery's own checksum list has already covered every file you downloaded. Do not use `Download checksum list sha256`: that is the hash of the `SHA256SUMS` file saved from the item, a different file. To check before importing, run `sha256sum "$STOCK_MEDIA/SHA256SUMS"` and compare the result with the item.

```bash
STOCK_MEDIA=$DELIVERY/stock
CORE_CHECKSUM_DIGEST=sha256:<64 hex digits of Stock media checksum list sha256 from the item>
```

With the wrong digest the import copies nothing and stops with `ERROR: <media>/SHA256SUMS is sha256:<its real digest>, not the trusted sha256:<the value you gave>`.

**On a workstation** with the data PVC mounted and the approved site kubeconfig:

```bash
./cheese import-stock --site "$SITE" --media "$STOCK_MEDIA" \
  --data "$MOUNTED_DATA_PVC" --digest "$CORE_CHECKSUM_DIGEST"
```

**With a Kubernetes Job**, when you cannot mount the data PVC on a workstation (common on managed clusters). Create a folder on one worker, here `/srv/cheese-core`, copy the stock/model media into it and name that worker as `offline.importNode` in the import-only values. The Job mounts that folder with `hostPath` and type `Directory`, so the folder must exist on the node before the Job starts; a pod of your own that stages the media can create it with a `hostPath` of type `DirectoryOrCreate`. Make the staged media world-readable with `chmod -R a+rX /srv/cheese-core`: the import Job runs as another user (UID 10001). Have the cluster administrator approve the mount for that node and path. Run from the verified kit directory, with `NS` set to your namespace:

```bash
CHART=(cheese-protected-eval "cheese-$(cat VERSION).tgz" -n "$NS" -f values-offline.yaml -f "$IMPORT_VALUES")
KUBE_VERSION=$(kubectl --context "$CONTEXT" version -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["serverVersion"]["gitVersion"])')
helm template "${CHART[@]}" --kube-version "$KUBE_VERSION" > rendered.yaml
kubectl --context "$CONTEXT" -n "$NS" create configmap cheese-import --from-file=import-offline-data \
  --from-file=rendered.yaml --dry-run=client -o yaml | kubectl --context "$CONTEXT" -n "$NS" apply -f -
JOB=$(helm template "${CHART[@]}" --kube-version "$KUBE_VERSION" --set offline.importMedia=/srv/cheese-core \
  --set offline.trustedDigest="$CORE_CHECKSUM_DIGEST" --show-only templates/offline-import.yaml \
  | kubectl --context "$CONTEXT" -n "$NS" create -f - -o name)
until kubectl --context "$CONTEXT" -n "$NS" logs -f "$JOB"; do sleep 5; done
kubectl --context "$CONTEXT" -n "$NS" wait --for=condition=complete "$JOB" --timeout=1m
```

The Job runs as UID 10001. Storage that ignores `fsGroup` (hostPath, local-path, most NFS) needs its root owned by 10001 first. If the Job never starts, check `kubectl -n "$NS" get events`.

The import prints one line for the model and one for each enabled catalogue, such as `ok       releases/mcule-in-stock/<release> (<n> files)`. Check that each catalogue named under `Libraries` in your item and the model reports `ok` (copied and verified) or `present` (already on the volume and verified). An `ERROR` line or a nonzero exit means the import is incomplete: correct the cause and run it again. Continue in the chosen licence guide for encrypted package import and deployment.

## Verify the site and operate it

The protected installer checks the catalogue through a local port-forward. Verify ingress separately from a scientist's workstation. The standalone verifier makes HTTPS requests without browser cookies or an Authorization header and stops on redirects. If your ingress requires interactive SSO, use the site's approved browser and authenticated API/SDK workflow for the external check. Keep the port-forward result as evidence for the in-cluster service and record any missing authenticated API procedure with your delivery contact.

From the verified kit, run the following against the site file. `status` shows the installed Helm release and revision, then exercises the exact roster and a search on each database through the configured site origin. An unsuccessful ingress search returns a nonzero exit code. For a separate search check use `verify`. It compares the served catalogue with `libraries` in the operator file, which must list every stock catalogue and protected library of your item with its release, no more and no fewer. It then runs one small search on each and prints `<database> / <release>: catalogued and searched successfully` per library. A missing or extra library stops it with `Site check failed: catalogue mismatch`.

```bash
./cheese status --site "$SITE"
./cheese verify --site "$SITE"
```

Allow for warm-up after `install`, `update` or an API restart. The API loads the protected libraries one after another and reports ready only when all are loaded. With eight protected libraries this took about 33 minutes on a test cluster. Until then `status`, `verify` and `diagnostics` report the API as not ready. Follow progress with `kubectl -n <namespace> logs deploy/cheese-platform -f`.

Open that same URL from a scientist's workstation, select one of the installed databases and run a known query. Check the returned structure and database, then repeat against the same origin from the supplied Python SDK or the V2 API. Keep the release, catalogue IDs and result of the check in your installation record.

For an update, stage the newly approved media, verify its digests and keep the current profile, image references, still-valid grant and site values. From the newly verified kit run `./cheese update --site "$SITE"` with the operator file for the new release. For new protected packages, run `./cheese import` first as in the selected mode guide. Verify the served database/release pairs after an application update, database change or rollback. The protected add-on's release instructions describe how to restore the previous files and Kubernetes release together. Reserve a maintenance window for data reload.

For support, run the following from the kit using the installed Helm release name. Review the local JSON, including its log coverage, before sharing it with your support contact.

```bash
./cheese diagnostics --site "$SITE" --since 24h --output cheese-support.json
```

`diagnostics` never overwrites a report. If the file exists, choose a new name or remove the old report.
