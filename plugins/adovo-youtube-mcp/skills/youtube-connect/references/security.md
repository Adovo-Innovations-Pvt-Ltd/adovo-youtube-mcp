# Execution and data boundaries

## Write approvals in 1.10.0

The broker sends the exact action over private pipes to the settings adapter, which matches the active tool, channel, plan ID and preview hash. The operator must type the phrase, check the action and accept. Responses are bound to a fresh request and nonce. No OAuth token or resumable URL is displayed. Approval requires a trusted MCP host that presents the form to its user. This protocol cannot attest who operates a modified or automated host.

The broker keeps a one-use permit in memory for 15 seconds, scoped to the exact operation, bearer and arguments. The only continuation is a single file in its matching resumable upload session for up to one hour, linked to the channel, plan, hash and grant. New sessions need new approval. All other writes require a fresh form. Deletion retains its separate broker check. Reads, previews, status checks and the offline form test confer no permissions.

Version 1.6.1 adds a stdio settings adapter around the unchanged contained connector. It advertises openai/settings, exposes native read-only channel rows and serves the bundled Add channel dialog as an MCP App resource. Native UI requests use only the host postMessage bridge with empty external resource/connect domains; no tokens or Google authorization URLs reach the dialog. The supervisor handles fixed operations and delegates reads and OAuth to the existing contained helpers. Settings updates reject grant edits. Google consent still requires explicit Continue with Google and exact channel confirmation before saving. App-only UI tools do not authorize a model to start consent. The standalone loopback manager below remains an explicit optional route.

In the final Adovo YouTube MCP plugin, bin/start and the bundled helper use plugin-managed registration. The host reads mcp.json; setup writes no global Codex settings. Setup reads the existing youtube_local registration and reuses its reviewed connector folder when present, preserving grants in place. Fresh installations use the user's Application Support folder. Both paths persist across plugin updates.

Review the actual package and SHA256SUMS before use; a matching bundled manifest detects changes against that manifest, not publisher authenticity. Preserve this package and review records. Do not self-update or install dependencies.

The setup helper reads its bundled connector/client configuration and parses ~/.codex/config.toml to select the existing youtube_local registration. Plugin-managed installation writes only the connector folder, missing owner-only client configuration and source-only rollback files; its sandbox permits reading the exact config file but no config writes. The separate standalone registration path can update the youtube_local table with an owner-only backup and checks unrelated settings for semantic preservation. Both refuse symlinked/foreign-owned paths, unknown existing launchers and a different OAuth client. Install runs in its own clean-environment, deny-network macOS sandbox because a home-scoped multi-directory install cannot use a project-only offline wrapper. Network is never enabled for installation.

Connections/status use the source-verified connector's --offline launcher. Explicit connect/check use its separate contained Google broker. The MCP process has no direct outbound networking; OAuth permits a loopback callback listener. The broker denies private-file reads and validates fixed Google hosts, endpoints, methods and parameters before verified TLS. The OS sandbox permits broker DNS/TCP443; hostname restrictions are enforced by reviewed code, not by the OS. Never add a broad network fallback to work around an error. Nested sandbox-exec can be rejected by macOS; invoke the reviewed launcher's own containment, not an unrestricted server process.

Version 1.6.0 adds a local loopback channel-manager page to the Setup skill. Its HTTP child can read only the reviewed scripts/assets and system/runtime libraries; an explicit denial covers the connector directory. It cannot fork or make outbound connections. A random session capability, exact Host and same-origin POST checks protect fixed API routes; no CORS or request logging is enabled. The supervisor receives only fixed operations and delegates to contained offline reads or OAuth helpers. The UI receives channel names, IDs and saved access levels, never access/refresh tokens or full Google authorization URLs. There are no external assets, telemetry or new provider hosts. Close manager stops its session; idle sessions expire after one hour. Opening the manager does not start Google sign-in.

Continue with Google in the manager, or an explicit chat Connect request, starts one contained OAuth attempt. Both routes choose access before consent and confirm the exact returned channel before local saving. Conditional manager saves check the prior saved identity under an owner-only lock; duplicate/same-or-weaker consent keeps the existing grant. View & Analytics requests youtube.readonly and yt-analytics.readonly. Publish & Manage requests youtube.force-ssl and yt-analytics.readonly. Google's broader grant includes deletion rights. Removing one playlist item or a Home row follows the regular approval flow. Whole-playlist deletion requires a separate preview and in-chat confirmation. Chat-guided Add another channel / Done remains available; silence never authorizes another attempt. Existing stronger grants must not be overwritten by read-only consent. Google authorization uses a system browser as required by https://developers.google.com/identity/protocols/oauth2/native-app .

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


The v1.8.0 comment-reader adds only GET /youtube/v3/commentThreads and
GET /youtube/v3/comments on the existing Google API host. The broker validates
fixed snippet/plainText queries, exactly one target, bounded page sizes/tokens,
published-thread filtering and supported ordering/search combinations. It accepts
no comment writes, API keys, arbitrary fields or URLs. The connector verifies
token channel identity, video ownership and reply-parent/video association before
returning selected fields. Existing youtube.force-ssl grants are reused; no
scope, OAuth flow or grant replacement is added. Read-only grants fail before
Google access. Comment text and author names remain untrusted data. No image
links are fetched and comment responses are not written to local state. Normal
authorized access-token refresh uses the existing constrained route.

Comment error handling considers bounded structured reason identifiers only.
Fixed local explanations cover comments disabled, missing items, invalid page
tokens, quota and access failures; provider error messages are never echoed.
A generic access denial is not treated as proof of disabled comments. Offline
checks use fake grants and responses inside a deny-network sandbox; this is not
a live Google integration test or a guarantee of vulnerability-free software.


The v1.8.0 approved-reply flow adds one fixed POST /youtube/v3/comments and
one fixed GET for a saved reply ID through the publication broker. It accepts
only selected channel/video/thread/parent IDs, bounded reply text and a reviewed
context hash; no arbitrary body, endpoint, URL or extra field is accepted. The
broker independently checks token identity, owned video, thread, parent text and
canReply immediately before posting. No host, OAuth scope, consent flow,
credential reader or grant replacement is added.

The exact draft and original snapshot are stored in owner-only local plan files.
Both a per-thread guard and attempted-state journal precede the POST. Completed
plans use local receipts. Unconfirmed attempts cannot resend and block new drafts
on that thread; a known reply ID supports reads only. Readback checks parent,
author channel, ID and exact text. Google moderation/public visibility and edits
between final check and write cannot be guaranteed. Offline tests use fake
comments/grants and deny networking; no live reply write is part of this change.

## Collection isolation in 1.10.0

The confined worker has read-only access to two fixed owner-only files under ~/Library/Application Support/Adovo YouTube MCP Rights/, the original permanent record and the current exclusions register. It checks both files before video membership changes. The broker and authorization helper have no new read permission. Missing, insecure, malformed or empty registers block video review. The worker matches video IDs, titles and available source filenames and embedded clip IDs. Private source names and register contents are excluded from outgoing changes. Source fingerprints and reviewed plans are local. Direct Studio, channel history and copy checks remain mandatory. The API cannot establish clearance.

The broker accepts fixed operation names with exact keys for playlists, playlistItems and channelSections. Video and identity requests are read-only. Removals require a matching parent, item or curated section and current ETag. Plan receipts are owner-only. Unknown outcomes hold the target for verification. The only whole-playlist deletion route accepts one owned standard PL identifier with an exact preview and an owner-confirmed in-chat form. No video deletion is supported.

The broker requests a one-time in-chat confirmation through two inherited pipes that the tool worker cannot access. The host adapter verifies the calling tool, owner channel and playlist against the challenge. It sends an MCP form with a blank text field and an unchecked box. The owner must type the exact one-use phrase shown in that form. No default text or generic acceptance can substitute for this response. The form shows sanitized labels, IDs, privacy, item and Home reference counts, impact and destination. It excludes credentials, private registers and video details. The complete ordered preview and explicit approval are still required. The client must be trusted to show the form to the owner. A client that fabricates user input is outside this trust boundary.

A fresh form ID and a separate one-use broker challenge bind the response. The broker requires the matching phrase and single-use challenge. The adapter accepts only the exact text along with an explicit true checkbox and acceptance. The 90-second form deadline never extends the original preview. A timeout requests dismissal of the stale form and late responses are ignored. The separate test tool uses a TEST phrase, has no arguments and cannot send a broker response. No grants, plans or approvals are created by a test. Declines, missing client capabilities, disconnected clients, direct workers, invalid replies and timeouts block deletion. The broker checks the exact snapshot and expiry again before a single conditional DELETE. Uncertain attempts are verified through reads only. No GUI framework, new network destination or new OAuth scope is required.

A private insertion requires an owned, private playlist at the point of use. For a scheduled video the worker binds the exact release time to the approved plan. The broker independently checks the video ID, channel, processing, restrictions, private status and future release time, then confirms playlist ownership and privacy. The outbound playlistItems.insert request contains no video settings. The worker verifies the schedule again after the write. An ambiguous result permits read-back only. Existing public-only plans cannot authorize a scheduled addition.
