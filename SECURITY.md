# Security policy

If private reporting is enabled, report vulnerabilities through GitHub’s [private vulnerability reporting](https://github.com/jqime/edge-sec-agent/security/advisories/new). Include the affected commit or release, component, expected and actual behavior, and reproduction steps using synthetic data. Remove credentials, private addresses and real incident data from reports.

If the private form is unavailable, contact the repository maintainer privately. Avoid publishing vulnerability details in issues or pull requests.

The project monitors infrastructure you administer. Keep Gunicorn and Ollama on loopback and use the authenticated access described in the [operations guide](docs/OPERATIONS.md). Review security fixes on `stable` and deploy them under the recovery procedure before exposing a node to operators.
