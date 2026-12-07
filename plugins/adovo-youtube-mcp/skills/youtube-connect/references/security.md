# Execution and data boundaries

Version 1.6.1 adds a stdio settings adapter around the unchanged contained connector. It advertises openai/settings, exposes native read-only channel rows and serves the bundled Add channel dialog as an MCP App resource. Native UI requests use only the host postMessage bridge with empty external resource/connect domains; no tokens or Google authorization URLs reach the dialog. The supervisor handles fixed operations and delegates reads and OAuth to the existing contained helpers. Settings updates reject grant edits. Google consent still requires explicit Continue with Google and exact channel confirmation before saving. App-only UI tools do not authorize a model to start consent. The standalone loopback manager below remains an explicit optional route.

In the final Adovo YouTube MCP plugin, bin/start and the bundled helper use plugin-managed registration. The host reads mcp.json; setup writes no global Codex settings. Setup reads the existing youtube_local registration and reuses its reviewed connector folder when present, preserving grants in place. Fresh installations use the user's Application Support folder. Both paths persist across plugin updates.

Review the actual package and SHA256SUMS before use; a matching bundled manifest detects changes against that manifest, not publisher authenticity. Preserve this package and review records. Do not self-update or install dependencies.

The setup helper reads its bundled connector/client configuration and parses ~/.codex/config.toml to select the existing youtube_local registration. Plugin-managed installation writes only the connector folder, missing owner-only client configuration and source-only rollback files; its sandbox permits reading the exact config file but no config writes. The separate standalone registration path can update the youtube_local table with an owner-only backup and checks unrelated settings for semantic preservation. Both refuse symlinked/foreign-owned paths, unknown existing launchers and a different OAuth client. Install runs in its own clean-environment, deny-network macOS sandbox because a home-scoped multi-directory install cannot use a project-only offline wrapper. Network is never enabled for installation.

Connections/status use the source-verified connector's --offline launcher. Explicit connect/check use its separate contained Google broker. The MCP process has no direct outbound networking; OAuth permits a loopback callback listener. The broker denies private-file reads and validates fixed Google hosts, endpoints, methods and parameters before verified TLS. The OS sandbox permits broker DNS/TCP443; hostname restrictions are enforced by reviewed code, not by the OS. Never add a broad network fallback to work around an error. Nested sandbox-exec can be rejected by macOS; invoke the reviewed launcher's own containment, not an unrestricted server process.

Version 1.6.0 adds a local loopback channel-manager page to the Setup skill. Its HTTP child can read only the reviewed scripts/assets and system/runtime libraries; an explicit denial covers the connector directory. It cannot fork or make outbound connections. A random session capability, exact Host and same-origin POST checks protect fixed API routes; no CORS or request logging is enabled. The supervisor receives only fixed operations and delegates to contained offline reads or OAuth helpers. The UI receives channel names, IDs and saved access levels, never access/refresh tokens or full Google authorization URLs. There are no external assets, telemetry or new provider hosts. Close manager stops its session; idle sessions expire after one hour. Opening the manager does not start Google sign-in.

Continue with Google in the manager, or an explicit chat Connect request, starts one contained OAuth attempt. Both routes choose access before consent and confirm the exact returned channel before local saving. Conditional manager saves check the prior saved identity under an owner-only lock; duplicate/same-or-weaker consent keeps the existing grant. View & Analytics requests youtube.readonly and yt-analytics.readonly. Publish & Manage requests youtube.force-ssl and yt-analytics.readonly. Google's broader grant includes deletion rights, but no delete tool is exposed. Chat-guided Add another channel / Done remains available; silence never authorizes another attempt. Existing stronger grants must not be overwritten by read-only consent. Google authorization uses a system browser as required by https://developers.google.com/identity/protocols/oauth2/native-app .

This public source distribution excludes Google OAuth app credentials. A maintainer provisions Desktop app configuration only in local private storage, outside version control. The example configuration is a placeholder, not a working client. A separately provisioned local distribution resource must be a regular file owned by the installing user; the installed configuration and every channel token remain owner-only under .private. Never include grants, receipts, media, account data or operational state in a repository or release.

Refresh/access tokens and publication state remain in owner-only local plaintext files. Never echo or send them to the AI provider or unrelated services. The selected channel identities and tool results used in chat follow the operator's AI-client policies. Audits record hashes, selected identifiers and outcomes without credentials, OAuth codes, full authorization URLs or confidential payloads. Source review and sandboxing reduce risk; they do not guarantee vulnerability-free software.


Version 1.7.0 extends the reviewed broker with fixed owned-channel branding reads,
description PUTs and banner media uploads. Selected channel identity is checked
with mine=true. Description writes preserve known writable fields and use ETags;
unknown fields stop preparation. Banner files are local, owner-only, hash-bound
and rechecked by the broker. No generic URL download or profile-image route is
added. Writes require exact reviewed plans; journals are persisted before any
transfer and attempted plans never resend. Banner uploads lack a documented
conditional-write guarantee, and URL readback does not verify CDN pixels.
The OAuth configuration, scopes and grant format are unchanged.

Video-write error handling reads only bounded structured reason identifiers from
error responses on the existing fixed endpoints. Only two local rejection codes
cross the broker boundary; arbitrary provider messages, links and metadata do
not. Studio links are built locally from the validated video ID and are not
opened automatically. Blocked-plan journals contain the fixed local reason code,
not provider bodies or credentials. No new host, scope or grant writer is added.
