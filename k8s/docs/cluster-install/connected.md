# Install with a connected cluster licence

Complete the [site preparation and media checks](README.md) first. Allow the licensing agent outbound HTTPS only to the licensing origin approved in your handoff, plus the required internal DNS and Kubernetes API routes. The search API uses the internal Kubernetes API to confirm cluster identity. Keep usage forwarding disabled. The application's images and data arrive through your internal mirror and staging process.

1. Use a fresh site namespace and release. Prepare the data PVC and a **separate ReadWriteMany licensing-state PVC**. Its licensing directory must be writable by the single agent (UID 2112, GID 0) and its lease readable by the API (UID 10001). Create the named Kubernetes Secret from the customer activation key in 1Password using the key name `licenseKey`. Keep the value out of values files, transcripts and shell arguments.
2. From the verified handoff, enter the site-specific licensing origin and approved addresses, agent digest, state claim and existing Secret name in the connected policy. Compare the internal API addresses and ports with the target cluster. Use the supplied connected site values and add-on.
3. In the operator file set `connected_policy` to the approved JSON policy and omit `cluster_licence`. Your first handoff must include the key, compatible kit and add-on, site values, approved profile and image references. From the verified kit, start the agent and save its signed lease to a new private file. The agent contacts the licensing service itself.

```bash
umask 077
./cheese activate --site "$SITE" --output "$INITIAL_LEASE"
```

4. Send this first signed lease privately to the designated grant issuer. DeepMedChem verifies the activation, cluster UID, recipient and roster and returns the signed data grant through the updated handoff. Set `grant` in `operator.yaml` to that file. Keep the agent and state PVC in place. If you resume in a fresh shell, set `SITE` to the saved operator file and reopen the same verified kit.
5. [Import the selected stock catalogues and model](README.md#import-the-stock-catalogues-and-model) onto the data claim. Stage the encrypted packages in their own media directory, then run:

```bash
./cheese import --site "$SITE" --media "$PACKAGE_DIR_ON_MEDIA_NODE"
./cheese install --site "$SITE"
```

[Verify the site](README.md#verify-the-site-and-operate-it). Routine lease renewal reuses the activation and the API reads the renewed lease in place. The data grant has its own expiry. When the issuer replaces the grant, point the site file to the replacement and use `./cheese update --site "$SITE"`. A rebuilt cluster or new activation needs its own grant.
