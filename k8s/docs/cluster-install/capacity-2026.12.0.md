# CHEESE 2026.12.0 Kubernetes capacity and database sizes

The 14 standard V2 databases occupy **58.65 GiB** as delivered, including the shared model, SDK and release files. The seven optional Legacy collections would add **4.743 TB** if you chose all of them. The default Legacy selection is empty. Connected and offline cluster licensing use the same database media.

## Plan the cluster

| Resource | Eight synthon libraries + Mcule Amino Acids In Stock (rehearsed) | All 14 standard databases |
| --- | --- | --- |
| Search worker | One Linux/amd64 worker with 16 vCPU and 128 GiB RAM. The API requests 2 CPUs and 99 GiB RAM. Peak API memory measured in the rehearsal was 77 GiB. | Measured on the same worker size in a full install of this release: the API renders the same 2 CPUs and 99 GiB, and its highest sampled memory was 74.2 GiB at ready and during single-user searches run one after another on each library. Concurrent searches across all 14 have not been measured. Measure peak memory under your expected search load before relying on the remaining headroom. |
| Data volume (PVC) | 100 GiB ReadWriteOnce on SSD block storage. | Allow about 58.65 GiB per full copy as a planning figure. Two full copies take about 117.3 GiB and three take about 176.0 GiB before filesystem and import overhead. Count the distinct active, incoming and retained rollback files. Unchanged packages can be reused. |
| Staging disk | The workstation receives the kit, images and media. The import worker needs space for each file staged there. | About 61.6 GiB for one copy of all database media plus the five compressed connected-mode image layouts. Add space for archives and temporary copies wherever they coexist. |
| Registry and node disk | The recommended setup allows 5 GiB in Artifactory or another OCI registry and 50 GiB free on the worker for images and logs. | The five connected layouts total about 2.97 GiB, including shared layers (2.85 GiB unique). Offline uses four layouts. Allow separate space for retained image versions, unpacked layers and any media staged on the worker. |
| Licensing state | Connected mode also needs a separate writable ReadWriteMany PVC. The guide uses 1 GiB. | Same requirement. Offline mode uses the signed cluster licence and grant. |

The rehearsed selection took 26–38 minutes to become ready after an API restart, and all 14 took 38 minutes. The guide gives per-pod requests, CPU measurements under concurrent searches, and requirements for a second worker during maintenance. [Recommended setup and rehearsal measurements](README.md#prepare-the-site)

## Standard database media

The sizes below are on-disk release files in GiB (2³⁰ bytes). The search API shares CPU and RAM across enabled libraries. Use these sizes for storage calculations and the rehearsal measurements above for worker planning.

| Protected synthon library | Encrypted package (GiB) |
| --- | ---: |
| ChemInfinita 2026-02 | 0.86 |
| D2B SpaceM1 | 0.11 |
| Enamine REAL v5a | 2.78 |
| Freedom Space 5 | 7.29 |
| Onepot CORE 2.0 Lite | 16.91 |
| Synple eXplore | 6.97 |
| Synple | 4.22 |
| VAST 2026 H2 | 0.37 |
| **Eight packages** | **39.49** |

| Enumerated in-stock catalogue | Records | Files (GiB) |
| --- | ---: | ---: |
| Chemspace Screening | 7,549,528 | 6.57 |
| Enamine Amino Acids Sample | 373,672 | 0.32 |
| Mcule Amino Acids In Stock | 50,217 | 0.05 |
| Mcule In Stock | 7,084,549 | 7.05 |
| Mcule Unnatural Amino Acids In Stock | 24,349 | 0.02 |
| MolPort In-Stock | 5,906,777 | 5.11 |
| Shared model, SDK and release files | | 0.04 |
| **Six catalogues plus shared files** | | **19.16** |

Totals use the original byte counts before rounding. The protected installer imports the selected catalogues onto the data PVC. [V2 catalogue](https://cheese-on-prem.deepmedchem.com/api/v2/catalog)

## Optional Legacy index downloads

If your handoff includes Legacy download access, the site operator or assisting agent should ask which named collections you want and confirm the available storage **before transferring any**. You can proceed with the standard installation while deciding. Legacy indexes have a separate download location and storage budget.

| Legacy collection | Download (decimal GB) |
| --- | ---: |
| Chemspace 5B Beyond RO5 | 841.7 |
| Chemspace 5B RO5 | 832.5 |
| Enamine REAL | 1,341.5 |
| Mcule Full | 67.2 |
| Synple 4B | 699.8 |
| XtalPi VAST | 827.6 |
| ZINC15 | 132.8 |
| **All seven** | **4,743.0** |

Plan for S3 or inexpensive persistent disk for these large enumerated collections. The supplied exporter writes one selected collection to a filesystem and can resume. Allow space for filesystem overhead and receipts. All seven together span 3,115,465 objects. Searching the indexes requires a compatible Legacy engine and site integration. CPU, RAM and throughput for Legacy searches still need qualification on the intended deployment. [Legacy catalogue](https://cheese-on-prem.deepmedchem.com/api/legacy/catalog)
