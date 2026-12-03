# Install with a connected cluster licence

Complete the [site preparation and media checks](README.md) first. Allow the licensing agent outbound HTTPS only to the licensing origin approved in your handoff, plus the required internal DNS and Kubernetes API routes. The search API uses the internal Kubernetes API to confirm cluster identity. Keep usage forwarding disabled. The application's images and data arrive through your internal mirror and staging process.

1. Use a fresh site namespace and release. Prepare the data PVC and a **separate ReadWriteMany licensing-state PVC**. Its licensing directory must be writable by the single agent (UID 2112, GID 0) and its lease readable by the API (UID 10001). Create the named Kubernetes Secret from the customer activation key in 1Password using the key name `licenseKey`. Keep the value out of values files, transcripts and shell arguments.
2. From the verified handoff, enter the site-specific licensing origin and approved addresses, agent digest, state claim and existing Secret name in the connected policy. Compare the internal API addresses and ports with the target cluster. Use the supplied connected site values and add-on.
3. Activate from the unpacked kit using the approved variables and private paths below. The first stage starts the licensing agent and exports its signed lease. The search API starts after the data grant arrives. Before activation, the first handoff must already include the compatible kit, add-on, approved profile, runtime and agent image references, and connected site values.

```bash
umask 077
COMMON=(--context "$CONTEXT" --namespace "$NAMESPACE" --claim "$DATA_CLAIM"
        --kit "$PWD" --values "$SITE_VALUES" --profile "$PROFILE"
        --profile-sha256 "$PROFILE_SHA256" --runtime-image "$RUNTIME_IMAGE"
        --connected-policy "$CONNECTED_POLICY")
"$ADDON/protected-site" activate "${COMMON[@]}" --license-output "$INITIAL_LEASE"
```

4. Send the signed initial lease privately to the designated grant issuer. Confirm the activation ID and cluster UID. Retrieve the signed data grant for that activation, site, recipient and roster from the refreshed handoff. The recipient private key stays at the site.
5. [Import the selected stock catalogues and model](README.md#import-the-stock-catalogues-and-model) onto the data claim using the site's import-only values. Stage encrypted packages in their own media directory. Keep the agent and its state PVC in place while importing and deploying. If you resume in a fresh shell after the grant arrives, reopen the site worksheet, return to the kit directory and recreate the `COMMON` array from step 3.

```bash
"$ADDON/protected-site" import "${COMMON[@]}" --media "$PACKAGE_DIR_ON_MEDIA_NODE"
"$ADDON/protected-site" deploy "${COMMON[@]}" --grant-file "$DATA_GRANT" \
  --recipient-private-key "$RECIPIENT_PRIVATE_KEY" --publisher-key "$PUBLISHER_PUBLIC_KEY" \
  --grant-issuer-key "$GRANT_ISSUER_PUBLIC_KEY"
```

[Verify the installation through the site HTTPS address](README.md#verify-the-site-and-operate-it). Check that the agent is Ready and its signed lease has a valid expiry. Normal renewals reuse the activation and the API reads the renewed lease in place. The data grant has its own expiry. During a licensing-service outage, restore connectivity before the current lease or grant expires. A rebuilt cluster or new activation needs a new grant.
