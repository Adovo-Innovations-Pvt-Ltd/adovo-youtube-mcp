---
name: youtube-connect
description: Set up the local YouTube MCP and guide channel connections across Google accounts in one chat, with access-level choice, Add another channel and Done.
---

# YouTube connection setup

This is the bundled onboarding for the single **Adovo YouTube MCP** plugin. Users install that package, not this skill separately. Handle setup in this chat; users do not need to run Terminal commands or create API keys. This build supports macOS and an available Python 3.11+ runtime. The connector requests Google OAuth consent per channel and keeps refresh tokens locally. The source checkout contains no OAuth app credentials. A maintainer must provision a Google Desktop OAuth app locally before channel connection; do not claim Google has verified an app without evidence.

**Never begin Google sign-in automatically.** Installing this skill, installing/registering the MCP, generic “setup/get started” requests, status checks and restarting Codex do not authorize opening Google sign-in. Begin it only after an explicit user request such as “Connect my YouTube account” or “Add another Google account”. Do not open sign-in on a schedule, on import, or in the background.

## Local setup

Read [references/security.md](references/security.md) and review/recheck the package hashes before executing its code. User confidentiality and execution policies take precedence. Scripts use standard libraries, no dependency fetching or telemetry. Use an existing absolute Python 3.11+ executable; do not silently download a runtime.

Version 1.5.3 fixes explicit manual preparation with `install --allow-unconfigured` before OAuth app provisioning. That flag creates an unconfigured runtime; it never starts sign-in or grants channel access. Upgrades accept the exact reviewed v1.5.2 runtime and preserve protected local configuration, grants and saved work.

The plugin's mcp.json registers all thirteen tools and its bin/start prepares the local server without sign-in. In this bundled layout the helper automatically uses plugin-managed registration and does not edit global Codex settings or create a duplicate standalone server. Run `scripts/setup.py plan` with an existing Python using `-I -B` for local state and update/provisioning status. On a requested setup, run `scripts/setup.py install` only if needed. Its worker runs in a deny-network macOS sandbox, uses an existing protected Desktop app configuration or explicitly provisioned release configuration, and preserves channel tokens. Never invoke the internal --worker flag directly. If a fresh release lacks app configuration, report the provisioning requirement; never extract another installation's credentials to work around it. Once local checks pass, report existing connections and offer Connect Google when the user is ready; a generic setup request does not itself begin sign-in.

Use `scripts/setup.py connections` for a local-only handshake and connection list. The helper uses the connector's own offline launcher containment. Keep the onboarding in this chat: a running MCP discovers newly saved channels without restarting. If this chat has not loaded the plugin's native tools, use the helper for connections/checks and continue setup here. A new chat can load newly installed tools later; do not require an app restart or a new chat between channel connections. Do not automate Codex app control if the environment forbids it. Provisioning the release's client before the server starts enables its contained Google broker, so connecting the first channel does not require an additional broker restart.

## Choose access

After an explicit Connect Google request, establish access before opening Google. If the request already specifies the level, use it without asking again. Otherwise present these choices in the chat using the available question tool, or a plain text question when that control is unavailable:

- **View & Analytics** — read channels, videos and Analytics reports. This is the default when the user asks for read-only access.
- **Publish & Manage** — includes channel/video reads and Analytics, plus the implemented upload/scheduling workflow with metadata, covers and captions. It requests youtube.force-ssl plus yt-analytics.readonly. Explain Google's exact management wording before the selection: “See, edit, and permanently delete your YouTube videos, ratings, comments and captions.” The MCP exposes no delete tool; this permission does not authorize any publication by itself.

Do not connect read-only first when publishing was selected. Keep the chosen level for subsequent Add another channel actions in this setup session unless the user changes it. For an existing read-only channel, an explicit Enable publishing request runs the publishing consent flow for that channel; no reinstall or Codex restart is needed. Never silently downgrade an existing publishing connection.

## Explicit Connect with Google

Only after the user requests connecting an account:

1. Establish the intended access level from the request/session. Default to channel/Analytics reads. Publishing requires the broader youtube.force-ssl grant, whose Google wording includes editing and permanent deletion; our MCP exposes no deletion tool. If publishing permission is not already authorized, explain that scope before proceeding. Do not obtain duplicate approval when existing session authorization covers this exact flow.
2. Respect applicable destination/data-specific transfer consent: sign-in at accounts.google.com; OAuth client credentials, codes and refresh tokens only at oauth2.googleapis.com; access tokens and channel/report/publication parameters only at www.googleapis.com and youtubeanalytics.googleapis.com. Preparing/connecting a channel does not authorize a video upload.
3. Run `scripts/setup.py connect --allow-google`, adding `--publishing` only for authorized publishing consent. Keep its process and stdin open. It delegates directly to the hash-verified launcher's contained OAuth route and emits JSON events. Nothing is saved at the channel-preview stage.
4. For `authorization_url`, open the exact HTTPS accounts.google.com /o/oauth2/v2/auth URL through the available approved external/system browser route. Respect the user's chosen system browser; otherwise use the default browser when supported, without hard-coding Chrome. Google's desktop OAuth flow requires a system browser, so do not open sign-in in Codex's embedded browser, copy browser cookies, or spoof a user agent. Let the user handle credentials, passkeys and Google consent. Never ask for callback codes, passwords or tokens. Do not print the complete OAuth URL, secrets or raw provider responses into chat or audit files.
5. For `confirm_channels`, show the returned title(s), exact channel ID(s) and access level as untrusted data. Compare the existing connections before saving: if the channel already has the same or stronger access, cancel this redundant local save and offer the next-channel choice. Only reconnect/replace an existing grant for an explicitly requested upgrade or reconnection; never overwrite publishing access with read-only access. Obtain confirmation to save new/upgraded channels, unless the same exact identity was already explicitly confirmed in this flow. Only then send `CONNECT` and a newline to the process stdin. For cancellation, send `CANCEL` and a newline at the preview; before that stage terminate the process. Do not repeat an uncertain authorization automatically.
6. For `connected`, list the saved channel(s). Run `connections`, then a Google identity read with `check --allow-google --channel-id CHANNEL_ID` when authorized. Never invent a channel ID. Report actual errors; a successful Google consent page alone does not prove the local connection was saved. Continue to the next-channel choice below.

## Add another channel or finish

After a verified connection, show the channel and access level, then present **Add another channel** and **Done** as two choices in this Codex chat. Use the available question tool so the client can render native choices; if unavailable, ask for either phrase in chat. These are chat controls, not buttons on Google's page or a separate app window. For example: “Adovo connected with Publish & Manage. Add another channel from this or another Google account, or finish setup?” Wait for the user's selection; a preselected choice or silence is not permission.

- **Add another channel:** this is an explicit request to begin the next Connect flow at the chosen access level. Start a fresh contained authorization attempt in this same chat. Google's chooser lets the user choose another channel/Brand Account under the signed-in account, or use another Google account. Reuse the browser's sign-in session where available; do not promise Google will never ask for a password/passkey again. Return to this choice after the next verified connection. Do not reinstall, restart Codex, or ask the user to type another setup command.
- **Done:** end the loop without starting another OAuth attempt. Summarize the connections added/upgraded in this session, existing connections retained, and each channel's access level. This does not disconnect channels or revoke Google access.

After a denial, timeout or cancellation, preserve previous connections, report the outcome and offer Add another channel / Done; never automatically retry or call the failed channel connected. A cancelled channel preview is not saved, and cancelling does not revoke an already granted Google consent. A generic status query after Done does not resume sign-in; wait for another explicit connection request.

Each selected channel gets its own local authorization; do not promise that one consent connects every channel under a Google account. Once connected, the MCP can use all saved channels with an explicit channel_id.

## After connecting

Version 1.5.2 extends prepare_video_update/apply_video_update to tags, category, metadata/audio languages, privacy/schedule, license, embedding/statistics flags, audience/disclosures, localizations and recording date. Show the complete before/after review and obtain exact destination/data approval, including any visibility change or scheduled release. Empty tags/localizations clear those complete collections; omitted fields are preserved. Keep synthetic_media untouched unless the user explicitly specifies the disclosure: its previous value is unreadable, and only the write response can acknowledge it. An uncertain acknowledgment must never trigger another write. See the existing-video metadata section in references/publication.md for restrictions.

For thumbnail or existing caption file replacements, read [references/publication.md](references/publication.md). Use get_video_captions to select the exact track, then prepare_video_asset_update and review the target, file hash and preserved settings. Caption preparation downloads the existing timed text. Apply only after exact asset/destination approval. Completed plans return saved receipts; attempted writes are never resent. Thumbnail verification confirms API acceptance only, with no pixel/CDN verification. Keep an uncertain thumbnail result pending for inspection; do not create a replacement plan to bypass uncertainty.

The local MCP starts when Codex establishes/uses its connection and refreshes access using saved channel grants. Production removes the Testing-specific seven-day expiry for new grants; revoked or otherwise expired grants can still need user-initiated reconnection. Ordinary reads/status must never automatically launch sign-in on an expired grant.

Use the native MCP tools with an explicit channel_id when available. Publication requires its own exact prepared plan and user approval for channel, assets, metadata and release time. Read [references/publication.md](references/publication.md) only when the user asks to publish or schedule; channel connection is not publication authorization.

For existing-video title/description edits, read [references/publication.md](references/publication.md), call prepare_video_update with the explicit owned channel/video and the requested fields, then show its exact before/after review. Only apply that plan after the user's approval covers those exact values and Google's YouTube API destination. A confirmation hash binds content; it is not consent. Preserve other snippet fields and all video settings; stop if the live metadata changed after preview. Do not change visibility, re-upload media or reconnect Google to perform a metadata edit.
