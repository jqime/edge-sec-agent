# Security policy

If private reporting is enabled, report vulnerabilities through GitHub’s [private vulnerability reporting](https://github.com/jqime/edge-sec-agent/security/advisories/new). Include the affected commit or release, component, expected and actual behavior, and reproduction steps using synthetic data. Remove credentials, private addresses and real incident data from reports.

If the private form is unavailable, contact the repository maintainer privately. Avoid publishing vulnerability details in issues or pull requests.

Treat local Flask access as privileged. Any local caller can request a report and write a sample. Do not publish port 5000. Use a trusted operator-only host and authenticated proxy. Report bodies are capped at 64 KiB and CLI execution at 30 seconds.

Use [the migration procedure](docs/OPERATIONS.md#integridad-de-la-instalación) before running privileged jobs on existing hosts. Verify source and configuration independently. File ownership checks do not authenticate the upstream repository or undo prior tampering. Treat backups and vector databases as sensitive. Checksums detect corruption but provide no proof of origin.

The project monitors infrastructure you administer. Keep Gunicorn and Ollama on loopback and use the authenticated access described in the [operations guide](docs/OPERATIONS.md). Review security fixes on `stable` and deploy them under the recovery procedure before exposing a node to operators.
