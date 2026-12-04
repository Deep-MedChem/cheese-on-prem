# Site operator instructions for protected CHEESE on Kubernetes

Begin with [Install CHEESE on your Kubernetes cluster](README.md). Work from the customer's verified release media, the site configuration and the licence mode named in the handoff. Use the chosen guide for the entire session. Run one installation or update at a time.

- Confirm the context, namespace, release, site origin, expected libraries and approved digests before changing the cluster. Ask the site owner for a missing value or permission. Keep the exact failed step and a redacted error for support.
- Let the designated operator retrieve secrets into private files or Kubernetes Secrets. Keep keys, signed files, share links and query structures out of assistant prompts, shell history, screenshots and reports. The site recipient private key stays on-site.
- For protected libraries use `./cheese import` and `./cheese install` from the verified kit with the approved operator file. Preserve the active and previous configuration, image pins and data until the site accepts the update. Obtain the site owner's approval before a rollback that interrupts users or removal of persistent data.
- Run `./cheese activate` once, before the first install of a connected site. On an installed site the agent reuses the activation on its state claim; do not activate again. After `install` or `update`, allow the API time to load every protected library (about half an hour for eight) before treating a not-ready `status` as a failure.
- Verify every requested database/release pair at the site HTTPS origin and have a human run a browser search. Record the release, operation, result and unresolved site-specific questions. For support, export the local report and let the site owner review it before transfer.
