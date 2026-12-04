# Install with an offline cluster licence

Complete the [site preparation and media checks](README.md) first. The cluster needs access to its own Kubernetes API, internal DNS, registry and storage. DeepMedChem issues the signed cluster file on its side. Your site can remain disconnected through installation, searching, worker replacement and renewal.

1. Return the cluster UID and the site recipient public key through the agreed handoff. DeepMedChem returns the signed cluster licence and the data grant bound to that licence, site, recipient and package roster. Save them into a private directory on the installation workstation.
2. Open the **offline cluster** values supplied for your site. Check that `platform.licence.clusterBound` is true, the licensing agent is disabled, and the API can reach the internal Kubernetes API Service and its actual endpoints on the listed ports. On a managed control plane list the control-plane subnet, as described under [Kubernetes API addresses](README.md#kubernetes-api-addresses). The API service account needs only `get` on the named `kube-system` namespace for identity. Set the media worker under `offline.importNode` if you use the import job.
3. [Import the selected stock catalogues and model](README.md#import-the-stock-catalogues-and-model) onto the data claim using the site's import-only values. They need the same `platform.licence.clusterBound` and `networkPolicy.apiServer` settings as the site values. The trusted core digest is the item's `Stock media checksum list sha256`: the SHA-256 of the stock media's own root `SHA256SUMS`, with the `sha256:` prefix. Use the release's rendered import values for your selection. Stage encrypted packages in their own media directory.
4. In your private `operator.yaml`, set `cluster_licence` and `grant` to the matched files from DeepMedChem. Confirm the recipient key and public trust-key paths. From the verified kit, import the protected packages and install:

```bash
./cheese import --site "$SITE" --media "$PACKAGE_DIR_ON_MEDIA_NODE"
./cheese install --site "$SITE"
```

Wait for the catalogue checks, then [verify the installation through the site HTTPS address](README.md#verify-the-site-and-operate-it). At renewal, obtain a fresh signed cluster file and its matching grant in the updated handoff. Point the operator file at the new pair and run `./cheese update --site "$SITE"` during a maintenance window. For a rebuilt cluster, register the new UID and request replacement credentials. An offline file already delivered remains usable until its signed expiry on the cluster for which it was issued.
