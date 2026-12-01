# From a test cluster to production <kbd>👤 partner</kbd> <kbd>☸️ kubernetes</kbd>

You have CHEESE working on a throwaway cluster. This is what changes when you
move it somewhere real. Work top to bottom.

---

## <kbd>1</kbd> Storage

- [ ] **A real StorageClass.** `deployment.target: aws` defaults to `gp3` (RWO), or
      `efs-sc` with `deployment.storage.accessMode: ReadWriteMany`. Elsewhere set
      `deployment.storage.className`, or bring your own PVC (`data.existingClaim`).
- [ ] **Size** = current release + previous release (rollback), +10%.
- [ ] **RWO or RWX.** With RWO every pod that mounts the volume (API, sync, agent)
      runs on one node. RWX lets them spread.
- [ ] The chart keeps its PVC on `helm uninstall`. Back it up, or accept
      re-downloading.

## <kbd>2</kbd> Memory and nodes

- [ ] A node with the memory from the release notes for your libraries; set
      `platform.resources` (request = limit). The default 32Gi (full set)
      needs a node with ≥ 48 GiB RAM: allocatable is less than RAM
      ([sizing](../../docs/v2-system-requirements.md)).
- [ ] `RollingUpdate` (no downtime on upgrades) needs memory for two API pods on
      one node. Otherwise keep `Recreate` and plan upgrades for a quiet hour.
- [ ] Optional: `platform.cache.type: pvc` shortens restarts (indexes kept).

## <kbd>3</kbd> Image pulls: the 12-hour trap

- [ ] Refresh `cheese-ecr-pull` on a schedule (a CronJob), or mirror the images
      into your registry (`onprem.registry`). EKS too: your node role cannot
      pull from DeepMedChem's registry.
- [ ] Nodes (not your laptop) reach `us-east-1` over HTTPS.

## <kbd>4</kbd> Licence: a new one

- [ ] **The test cluster's licence does not move**: the fingerprint is the cluster's
      `kube-system` UID. Issue a key for production and revoke the test one.
- [ ] Do not set `licensingAgent.fingerprintOverride`.
- [ ] Confirm `verify-license` in the platform pod reports the licence key
      ([licensing-agent.md](licensing-agent.md#check-the-licence)).

## <kbd>5</kbd> Secrets

- [ ] `licensingAgent.secret.existingSecret` and `releaseSync.secret.existingSecret`
      point at Secrets from your secret manager; no keys in values files.

## <kbd>6</kbd> Network

- [ ] Your network plugin enforces NetworkPolicy (EKS: VPC CNI with network
      policy enabled). Check: the API pod cannot reach `1.1.1.1:443`.
- [ ] `networkPolicy.ingressFrom` matches your ingress controller (namespace
      selector, or the VPC CIDR for an ALB in IP mode).
- [ ] Egress from the licence agent and the sync Job: narrow
      `networkPolicy.licensingAgent.egressTo` / `networkPolicy.releaseSync.egressTo`
      to your proxy or endpoint ranges if you can.

## <kbd>7</kbd> Ingress, TLS, authentication

- [ ] Real hostname and TLS on `platformUi.ingress`.
- [ ] The UI is account-free: put your SSO in front (ingress authentication
      annotations, or an ALB with OIDC).
- [ ] `platform.ingress` (the raw API for the SDK) stays off unless it is behind
      your authentication.
- [ ] Long searches: the ingress read timeout is 600 s by default (nginx
      annotation); set your controller's equivalent.

## <kbd>8</kbd> Before you call it done

- [ ] `kubectl -n cheese get pods`: all ready, restarts stable.
- [ ] `/health/ready` lists every library you enabled with `load_state: loaded`.
- [ ] A search in the UI returns hits for each library.
- [ ] One `helm upgrade` to the same version with `--timeout 2h` succeeds (the
      sync hook reports `present` for every folder).

## <kbd>9</kbd> Keep it running

- [ ] Alert on the licence agent not ready for more than a day, not on a blip:
      the licence has ~29 days of margin.
- [ ] Watch the pull-Secret refresher if you built one.
- [ ] Remove release folders older than the previous release now and then.

---

## Leave behind from the test cluster

| Leave behind | Because |
|---|---|
| `values-quickstart.yaml` | node-local images, hostPath volume, `localtest.me` hostname, an inline `release:` block |
| `deployment.storage.createLocalPV: true` | renders a hostPath PV |
| `licensingAgent.fingerprintOverride` | test-loop only |
| the test licence key | bound to the test cluster |
