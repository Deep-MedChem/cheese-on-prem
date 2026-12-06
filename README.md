<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/cheesesearch-logo-dark.svg">
    <img src="assets/cheesesearch-logo.svg" alt="CheeseSearch" width="480">
  </picture>
</p>

<h1 align="center">CHEESE platform — on-premises</h1>

CHEESE (**CH**emical **E**mbeddings **S**earch **E**ngine) run entirely inside
your own infrastructure. Ultra-large chemical space search over billions of
molecules, with no data leaving your network: molecules you search are never
sent anywhere, and the databases you download are yours to keep offline.

This repository contains everything needed to deploy it. Pick the install type
that matches your infrastructure — each is self-contained and has its own guide.

---

## Choose your install

**Received a protected Kubernetes delivery?** Start with [Install CHEESE on your Kubernetes cluster](k8s/docs/cluster-install/README.md). Use the kit’s Kubernetes `./cheese` CLI and request a cluster-bound licence. Your handoff identifies the offline or licensing-HTTPS mode and release. The prerequisites below describe other delivery options.

| | Install | Guide | Use it when |
|---|---|---|---|
| <kbd>🐳 compose</kbd> | **Docker Compose on a single host** | **[docs/compose-install.md](docs/compose-install.md)** | The standard install. You have a VM or physical server and want the whole platform running with one command. Start here unless you specifically need Kubernetes. |
| **Offline Kubernetes** | **Private registry and offline licence** | **[Disconnected installation](k8s/docs/airgap.md)** | Import private OCI images into Artifactory, seed selected libraries on a PVC and run entirely inside your network. |
| <kbd>☸️ k8s</kbd> | **CHEESE V2 on Kubernetes (Helm chart)** | **[k8s/README.md](k8s/README.md)** | You already run a Kubernetes cluster and want the V2 search platform deployed into it with your existing storage, ingress and secret management. |
| <kbd>📦 v2 offline</kbd> | **CHEESE V2 from an offline bundle** | **[docs/v2-offline.md](docs/v2-offline.md)** | Air-gapped host: the V2 search stack, signed releases and the CLI arrive as one verified bundle; `cheese v2 start/status/stop/update`. No network or credentials needed. |

The Kubernetes chart and the offline bundle run the same V2 images and the same
signed library releases; the Docker Compose install runs CHEESE Classic.

CHEESE V2 hardware, disk and network sizing, for a single host or a cluster:
**[docs/v2-system-requirements.md](docs/v2-system-requirements.md)**.

---

## What you need for the Classic Docker Compose installation

### <kbd>🔑 credentials</kbd> One AWS access key

DeepMedChem issues you a single AWS access key (an ID starting with `AKIA` and a
secret). That one key does everything: it pulls the container images **and**
downloads the indexed databases. There is no separate database password.

The key carries no permissions of its own — its only right is to assume a
read-only role. So the worst case if it leaks is that someone can download the
images and databases you are already licensed for.

### <kbd>📄 licence</kbd> A licence file

The product images verify a licence file at startup. After your first image pull
you generate a key, send it to us, and we return the licence file. The Compose
guide walks through this.

### <kbd>🌐 network</kbd> Outbound HTTPS to AWS

The installer needs outbound HTTPS to AWS in `us-east-1` — Elastic Container
Registry for the images, S3 for the databases. **No inbound access is required**,
and nothing phones home during normal operation.

### <kbd>💾 disk</kbd> Room for the databases

The databases are the bulk of the footprint, and they are large. A CHEESE licence
entitles you to **all** of them, so the only question is which ones you have room
for. Run `cheese configure-dbs` to see the full list with exact sizes before
committing to a download.

| | Size |
|---|---|
| The whole catalogue (15 databases) | **≈ 5.4 TB** |
| Largest single database (`enamine_new`) | ≈ 1.2 TB |
| Smallest single database (`enamine_amino_acids`) | ≈ 625 MB |
| A typical useful starting set (e.g. ZINC15 + MCULE in-stock + MolPort) | ≈ 135 GB |
| Bundled test database | a few MB, ships with this repo |

Downloads are resumable and incremental, so a large database can be fetched over
several sessions. Plan for the sum of what you select plus roughly 10% headroom.

### <kbd>🖥️ compute</kbd> Hardware

Search is CPU- and memory-bound; a GPU is optional and only accelerates the
embedding/indexing of your own custom databases. Sizing depends heavily on which
databases you load and how many concurrent users you expect — contact us and we
will size it with you.

---

## Repository layout

```
install-cheese.sh        Installs the `cheese` CLI (Docker Compose install)
docker-compose.yml       The stack; docker-compose.supabase.yml adds accounts
scripts/                 The `cheese` command and its subcommands
config/                  Config templates + the database catalogue
install/                 Dependency installers and the environment loader
docs/                    Documentation, including the Compose install guide
tests/                   The bundled test database
k8s/                     Kubernetes install: the CHEESE Helm chart, plus
                         local-dev tooling for testing it on kind
v2/                      CHEESE V2 offline bundle: producer, compose template,
                         installer entry point (tests in tests/v2/)
assets/                  Images used by the documentation
deprecated/              Retired components, kept for reference only
```

The Docker Compose install lives at the repository root; the Kubernetes install
is self-contained under `k8s/`.

Reference documentation lives in [docs/](docs/) — including
[database-configuration.md](docs/database-configuration.md), which
explains how databases are delivered and how the engine discovers them. That one
is worth reading whichever install type you use, since the database layout and
the engine's config maps are the same in both.

---

## Support

Reach out to the DeepMedChem team for your access key, your licence file, and
help sizing a deployment. If something is broken, `cheese doctor` (Compose)
collects the diagnostics we will ask for.
