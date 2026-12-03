# Install with an offline cluster licence

Complete the [site preparation and media checks](README.md) first. The cluster needs access to its own Kubernetes API, internal DNS, registry and storage. DeepMedChem issues the signed cluster file on its side. Your site can remain disconnected through installation, searching, worker replacement and renewal.

1. Return the cluster UID and the site recipient public key through the agreed handoff. DeepMedChem returns the signed cluster licence and the data grant bound to that licence, site, recipient and package roster. Save them into a private directory on the installation workstation.
2. Open the **offline cluster** values supplied for your site. Check that `platform.licence.clusterBound` is true, the licensing agent is disabled, and the API can reach the internal Kubernetes API Service and its actual endpoints on the listed ports. The API service account needs only `get` on the named `kube-system` namespace for identity. Set the media worker under `offline.importNode` if you use the import job.
3. [Import the selected stock catalogues and model](README.md#import-the-stock-catalogues-and-model) onto the data claim using the site's import-only values. The trusted core digest is the digest of the root checksum list in the handoff. Use the release's rendered import values for your selection. Stage encrypted packages in their own media directory.
4. From the unpacked Kubernetes kit, use the protected add-on and values verified against your handoff. Set the variables below to the site values and private file paths from that handoff. The runtime reference must include the mirror path and approved digest.

```bash
COMMON=(--context "$CONTEXT" --namespace "$NAMESPACE" --claim "$DATA_CLAIM"
        --kit "$PWD" --values "$SITE_VALUES" --profile "$PROFILE"
        --profile-sha256 "$PROFILE_SHA256" --runtime-image "$RUNTIME_IMAGE")
"$ADDON/protected-site" import "${COMMON[@]}" --media "$PACKAGE_DIR_ON_MEDIA_NODE"
"$ADDON/protected-site" deploy "${COMMON[@]}" \
  --license-file "$CLUSTER_LICENCE" --grant-file "$DATA_GRANT" \
  --recipient-private-key "$RECIPIENT_PRIVATE_KEY" --publisher-key "$PUBLISHER_PUBLIC_KEY" \
  --grant-issuer-key "$GRANT_ISSUER_PUBLIC_KEY"
```

Wait for the catalogue checks, then [verify the installation through the site HTTPS address](README.md#verify-the-site-and-operate-it). At renewal, obtain a fresh signed cluster file and its matching grant in the updated handoff. Apply the two together with the same deployment procedure and a maintenance window. For a rebuilt cluster, register the new UID and request replacement credentials. An offline file already delivered remains usable until its signed expiry on the cluster for which it was issued.
