# Your own compound libraries

Import your own enumerated compounds (up to 9,999,999 molecules per library) into CHEESE and
search them beside the installed libraries: substructure (SMILES, SMARTS, drawn queries),
Morgan similarity, property filters and sampling. Shape/ESP scoring and predicted (ADMET)
properties are not available for your own libraries.

The file is stored, built and searched on your cluster. Nothing is sent to DeepMedChem, and
the API needs no restart to add, update, disable or delete a library.

Custom libraries are available on Kubernetes installs (this chart) only; the Docker Compose
install does not offer them yet.

## 1. Turn it on

In your site values:

```yaml
platform:
  customLibraries:
    enabled: true
    # existingClaim: my-custom-libraries   # optional: its own volume instead of the data claim
    # signingKeySecret: cheese-custom-key  # optional: see "Signing key" below
```

Keep your site's `platform.resources`: the build needs headroom inside that limit (see
Sizing), not a smaller limit. Deploy with these values the way your site is installed
(`helm upgrade` for a chart install, `./cheese update` for a protected cluster install).
**Protected cluster installs** need a protected add-on revision that accepts custom libraries
(ask DeepMedChem; earlier add-ons refuse the setting), and `existingClaim`: a PVC of its own, writable from the API
node, on storage that applies the pod's `fsGroup`; the protected data claim stays read-only, and
`signingKeySecret` is not accepted (the key is kept in that volume). The libraries are kept in the `custom-libraries/` folder of
the data claim, mounted writable in the API pod (the delivered releases stay read-only), or
on `existingClaim`. One API pod owns them: the chart requires `platform.replicas: 1` and
`platform.strategy: Recreate` (the defaults) while custom libraries are enabled.

**Sizing.** Disk: about 0.9 GB per million molecules plus the imported file, and room for a
second version while an update builds. Memory: an import is built inside the API pod, one at
a time, within the pod's memory limit: about 1.5 GiB for a million molecules (measured), more
for larger files; searching an imported library adds little. If the pod runs out of memory
during a build, the build is marked failed after the restart (it is not started again by
itself): split the file, or raise the limit, and import again. Time: about 10 minutes per million molecules with the default two build
processes (`customLibraries.buildWorkers`), measured on a laptop.

## 2. Prepare the file

| Format | What CHEESE reads |
|---|---|
| CSV, TSV or SMILES (`.csv`, `.tsv`, `.txt`, `.smi`) | A header row names the SMILES column (`smiles`, `canonical_smiles`, `smi`, …) and may name an ID column (`id`, `name`, `compound_id`, …). Without a header: the first column is the SMILES, the second the ID. |
| SDF (`.sdf`, `.sd`) | Each record's title line is its ID. |

Any of them may be gzipped (`.gz`). Rows without an ID get `row-<n>`. Identical structures
are merged and keep every ID. An import fails, with the reason, when the file has no
molecules, more than 9,999,999 molecules, or more than 5 % unreadable rows; a successful
import lists its first rejected rows.

## 3. Import, check, search

From the kit, with a port-forward (or your site's HTTPS address instead of
`http://127.0.0.1:8000`):

```bash
kubectl -n cheese port-forward svc/cheese-platform 8000:8000 &
SITE=http://127.0.0.1:8000

scripts/custom-library $SITE import compounds.sdf.gz --name "Internal 2026-12"   # waits until built
scripts/custom-library $SITE list
scripts/custom-library $SITE show "Internal 2026-12"                             # counts, rejected rows
```

The library is now in the catalog (`GET /api/v2/catalog`, `"custom_library": true`) and is
searched with its `database_id` (`custom-…`) like any other library. The first search after an
import, a restart or an idle period answers `503 not_ready` for a few seconds while the library
opens; repeat it.

**Update.** Import a new file under the same name. The previous version keeps answering until
the new one is built; if the new file fails, the previous version stays. Importing the same
file again changes nothing.

**Disable, enable, delete.**

```bash
scripts/custom-library $SITE disable "Internal 2026-12"   # kept, but not in the catalog or searchable
scripts/custom-library $SITE enable  "Internal 2026-12"
scripts/custom-library $SITE delete  "Internal 2026-12"   # removes the files and every version
```

The same operations are in the API reference under **Custom libraries**
(`/api/v2/custom-libraries`).

**From the web page.** Under the database list, **Custom libraries** imports a file, shows its
build and rejected rows, and hides or deletes a library. The upload goes through your site
ingress to the UI pod, which streams it to the API. With this chart's own UI ingress
(`platformUi.ingress`) nothing is needed: while custom libraries are enabled it accepts uploads up
to `customLibraries.uploadBodySize` (default `4g`) instead of its usual 16 MB and streams them, unless
you set `proxy-body-size` yourself. An NGINX ingress you created yourself refuses request bodies
above 1 MiB by default: on it set, for example,

```yaml
nginx.ingress.kubernetes.io/proxy-body-size: "4g"         # the largest file you will import
nginx.ingress.kubernetes.io/proxy-request-buffering: "off"
nginx.ingress.kubernetes.io/proxy-read-timeout: "600"
```

or import large files with the port-forward above.

`verify` and `status` check the delivered libraries only; they list your own libraries
without checking them.

## Signing key

Each build is signed with your site's own key and checked when it is opened, so a library
changed on disk outside CHEESE is refused. Without `signingKeySecret` the API creates the key
once in `custom-libraries/site-signing-key` (readable only by the service user). To manage it
yourself, create the Secret before enabling the feature:

```bash
kubectl -n cheese create secret generic cheese-custom-key \
  --from-literal=CUSTOM_LIBRARY_SIGNING_KEY_B64="$(head -c 32 /dev/urandom | base64)"
```

Changing the key makes the libraries built with the old one unreadable: import them again.
DeepMedChem's data key is never used for your libraries.
