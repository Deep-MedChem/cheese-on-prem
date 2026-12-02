# Local diagnostics and usage counts

From the unpacked Kubernetes kit (or the repository’s `k8s/scripts` directory), run the following command on a workstation with Python 3 and read access to Pods and Pod logs in the CHEESE namespace. Select the same context and release used for the installation.

```bash
./support-bundle --context "$KUBE_CONTEXT" --namespace cheese \
  --release cheese --since 24h --output cheese-support.json
python3 -m json.tool cheese-support.json
```

The report shows each component's pinned image digest, readiness, restart count and recognized termination or waiting reasons. It summarizes backend warnings and errors and counts requests by recognized API route and HTTP status. Search retries count as separate requests. Unknown routes and warning/error types are grouped in fixed categories. Query structures, free text, headers, identities, request IDs, registry hostnames and Secret values are excluded. The command reads from the site cluster through kubectl and writes a new private JSON file on the workstation. The site's operator decides whether to send that file through the agreed support channel after reviewing it locally.

Counts cover logs still available for the current pods and their most recent previous backend containers, up to 20,000 lines each. Inspect `log_coverage` for inaccessible or capped logs. The report measures observed request volume. Counts can change with retries, rotation, pod replacement and local retention. Keep any longer history under the site's existing retention policy. Keep raw logs, traces and command output on-site. The site may review the report without enabling HTTPS licensing or automatic statistics reporting.
