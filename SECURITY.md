# Security

Never put OAuth app credentials, access or refresh tokens, channel grants,
private media, Analytics exports or operational receipts in this repository,
issues, pull requests or releases. The bundled configuration example contains
placeholders only. Keep real configuration in the owner-only local runtime.

The main MCP process, installer and Google broker have separate containment
boundaries. The main has no outbound network access; the broker cannot read
credential files and accepts only fixed, validated Google operations. The OS
sandbox permits broker DNS/TCP443, while the reviewed code restricts hosts and
endpoints. Hash manifests detect changes against the supplied manifests; they
do not establish publisher authenticity or prove the absence of vulnerabilities.

Review executable entry points, local imports, subprocesses, allowed destinations
and staged assets before execution. Do not broaden containment to work around a
failure. Use an offline runner for local tests when your environment requires it.
See the [detailed boundaries](plugins/adovo-youtube-mcp/skills/youtube-connect/references/security.md).

Do not file exploitable details or credentials in a public issue. Contact Adovo
through the contact route on [adovo.ai](https://www.adovo.ai/) to arrange a private
report. Include the version, a minimal reproduction using synthetic data, and
which boundary was affected. This repository does not promise a response SLA.
