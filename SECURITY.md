# Security policy

## Supported versions

During the `0.1.0a1` alpha only the latest released version receives fixes.
There is no back-port branch.

## Reporting a vulnerability

Report suspected vulnerabilities **privately** through **GitHub Private
Vulnerability Reporting** (Security → Report a vulnerability on the project
repository — private by default; the owner enables it at publication).
Until the repository is public, use the existing private collaboration
channel. Never paste secrets, tokens or personal data into an issue.

Include: affected version, impact, environment, and a minimal redacted
reproduction. We aim to acknowledge reports within 7 days.

## Threat model

Trust boundaries, in order of exposure:

1. **Publisher content is untrusted.** XLSX workbooks, XML feeds and JSON
   responses are parsed with hardened paths only: defusedxml (no XXE),
   workbook size caps (24 MB), structured parsers instead of `eval`/`pickle`,
   schema contracts before use.
2. **Transport.** HTTPS only; redirects restricted to same-host over HTTPS
   with no userinfo; no credentials or query-bearing URLs are followed across
   hosts; response size caps and timeouts apply; caching is opt-in TTL with
   selective invalidation.
3. **MCP server.** Runs locally on stdio and exposes SDK/catalog/warehouse
   reads plus (opt-in) snapshot/archive operations to the host client.
   **Model: trusted clients only** — the MCP host can already read local
   files; tools add query/selection convenience, not privilege escalation.
   Snapshot/archive tools are opt-in. Tool responses are capped (1 MB of
   serialized JSON) and inputs are validated (SQL-injection-style strings are
   rejected before reaching sqlite parameter binding).
4. **Local warehouse (sqlite).** Version digests (sha256, format v2, values +
   dtypes + stable metadata) provide **tamper-evidence for local storage —
   not proof of publisher authenticity**: there is no publisher signature
   infrastructure. Legacy v1 archives load with an explicit `v1-legacy`
   marker; `qazdata upgrade` re-signs after re-verification.
5. **Atlas / exports.** Generated HTML/CSV stays local; publisher-derived
   data is not redistributed (see DATA_LICENSES.md).

## Out of scope / limitations

- No authentication is added to publisher calls (none exists); SSRF surface
  is limited to the connector URL set — connector URLs are fixed in code.
- The SDK does not process personal data by design; do not feed it personal
  records.
- Dependency risk is tracked via `uv.lock` + `uv audit` (check again before release); keep lock checks in CI.

## Hardening checklist for reporters

When reporting, note whether the issue crosses a trust boundary above
(publisher → parser, MCP client → local data, archive → digest). Pure
robustness bugs (crash on malformed workbook) are still welcome — file them
as normal issues if they carry no security impact.
