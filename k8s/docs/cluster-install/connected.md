# Install with a connected cluster licence

Complete the [site preparation and media checks](README.md) first. Allow the licensing agent outbound HTTPS only to the licensing origin approved in your handoff, plus the required internal DNS and Kubernetes API routes. The search API uses the internal Kubernetes API to confirm cluster identity. Keep usage forwarding disabled. The application's images and data arrive through your internal mirror and staging process.

1. Use a fresh site namespace and release. Prepare the data PVC and a **separate ReadWriteMany licensing-state PVC**. Its licensing directory must be writable by the single agent (UID 2112, GID 0) and its lease readable by the API (UID 10001). Create the named Kubernetes Secret from the customer activation key in 1Password using the key name `licenseKey`. Keep the value out of values files, transcripts and shell arguments.
2. From the verified handoff, enter the site-specific licensing origin and approved addresses, agent digest, state claim and existing Secret name in the connected policy. Compare the internal API addresses and ports with the target cluster. Use the supplied connected site values and add-on.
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
5. [Import the selected stock catalogues and model](README.md#import-the-stock-catalogues-and-model) onto the data claim. Stage the encrypted packages in their own media directory, then run:

```bash
./cheese import --site "$SITE" --media "$PACKAGE_DIR_ON_MEDIA_NODE"
./cheese install --site "$SITE"
```

[Verify the site](README.md#verify-the-site-and-operate-it). Routine lease renewal reuses the activation and the API reads the renewed lease in place. The data grant has its own expiry. In its last 14 days the agent fetches a replacement at a daily renewal. The running API does not read the agent's file: it uses the copy that `install` verified and stored in the cluster. Once the agent log shows a new `protected data grant written`, run `./cheese update --site "$SITE"` in a maintenance window before the old grant expires; the API restarts with the new copy. If you do not, the stored copy goes stale and the API stops when it expires. When the agent has to activate again, it fetches a grant for the new activation at once; the stored copy is bound to the old one, so run `./cheese update --site "$SITE"` then too. A rebuilt cluster is a new installation: start again at step 1.

If DeepMedChem issues your grant by hand instead, set `grant` in `operator.yaml` to that file. It is verified the same way and takes precedence. `./cheese activate --site "$SITE" --output "$INITIAL_LEASE"` also exports the signed lease for that procedure.
