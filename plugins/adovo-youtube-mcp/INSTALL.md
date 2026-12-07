# Adovo YouTube MCP

Install this one desktop plugin package. Version 1.8.0 adds video-comment reads and previewed, approved replies, with twenty tools. It retains reviewed branding, Studio A/B-test handling, native Settings and the focused Add channel dialog. It supports macOS with an existing Python 3.11+ runtime and fetches no dependencies. Writes retain their exact preview-and-approval requirements. Desktop builds that do not load the portable MCP declaration use the source repository's tools/build_local_plugin.py to create the compatibility package with explicit local startup paths; the generated package remains local to that Mac.

Open **Plugins → Adovo YouTube MCP → Settings** in Codex. Native rows show saved channel names, IDs and access levels without contacting Google. **Add channel** opens a dialog inside Codex. Choose **View & Analytics** or **Publish & Manage**, review the data destinations, then select **Continue with Google**. Choose the Google identity/channel and complete consent in the system browser. Return to the Codex dialog to confirm the exact channel before saving. Google's broader management permission includes permanent deletion; the MCP exposes no delete tool. Credentials and passkeys stay on Google's page.

Use **Add channel** again for another channel or account. Duplicate/same-or-weaker connections keep the existing grant; read-only to management upgrades require explicit confirmation and a save-time identity check. Cancel stops the pending attempt. Close the dialog to return to the plugin page. Reopen that page after saving to refresh its channel rows. These are native product-specific settings rather than host-managed account cards. Chat-guided connection is still available when requested. A running MCP discovers new channels without restarting.

Each selected channel has its own local authorization. Later MCP starts reuse saved authorization and never reopen sign-in automatically. Read-only access is the default; publishing needs separate Google management consent and each upload/schedule needs its own approved publication package.

The plugin host registers the MCP through mcp.json and its setup action through plugin.json's onboardingSkill. The startup entry reuses a reviewed existing youtube_local connector when registered; fresh installations use ~/Library/Application Support/Adovo YouTube MCP. Its deny-network installer upgrades source files in place and leaves saved grants in their existing folder. Plugin-managed setup reads the existing registration but does not edit global Codex settings. Local tokens survive plugin updates/uninstallation unless separately removed; removing local files does not revoke Google access or delete YouTube videos.

This source distribution excludes OAuth app credentials and channel data. Existing configured installations reuse their protected local configuration and grants. For a fresh installation, a maintainer must provision a Google Desktop OAuth JSON privately as described in the root README before connecting a channel. Startup can expose tools without credentials, but Google connection and API operations require that local configuration. Never commit the provisioned JSON or runtime state. This repository is a source distribution; it does not claim approval by Google or listing in a plugin directory.

The v1.5.3 manual preparation fix forwards an explicitly supplied --allow-unconfigured to the contained installer worker. Preparation creates a runtime without sign-in; local OAuth provisioning remains necessary before channel connection. The exact reviewed v1.5.2 runtime is accepted for in-place upgrade, preserving configuration, grants, pending plans and uploads. Fresh install and repeat-install checks use isolated homes and fake data; this publication does not update the publisher's connected-channel installation.

Validation for 1.8.0: all 210 offline Python tests pass. Fake-only checks cover the new channel-branding operations, A/B errors, native Settings, setup/migration and public-package construction. No live branding write or Google consent is claimed by these checks. No customer grants, media or publication state are packaged. Tokens remain owner-only local plaintext outside the source package. See the root docs/USAGE.md and docs/CHANNEL_MANAGER.md guides for setup and verification limits.

Public documentation: https://developers.openai.com/plugins/build/plugins and https://developers.openai.com/plugins/deploy/desktop-only . The package contains no lifecycle hooks or automatic sign-in actions.

The four comment tools are list_comments,
list_comment_replies, prepare_comment_reply and publish_comment_reply. Read
comments and review exact reply drafts before approving a post. They reuse
existing Publish & Manage access and verify the channel, video and parent.
No sign-in, moderation, community-post or live-chat support is added. These tools are included in the v1.8.0 source ZIP. See root docs/COMMENTS.md for paging and limits.
Verification: 210 offline tests, including 14 comment-reader and
22 comment-reply tests. No live reply write is claimed.
