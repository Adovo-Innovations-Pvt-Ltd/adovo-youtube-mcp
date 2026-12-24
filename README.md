# Adovo YouTube MCP

Manage connected YouTube channels from a local MCP host: read channel and video
data, query Analytics, prepare private uploads, and apply reviewed video and channel edits.
Open source under the [MIT License](LICENSE).

Version **1.10.0** requires the operator to approve each upload, post, reply and other YouTube change through an interactive form. The broker blocks writes without a matching response. It uses a separate form for [permanent playlist deletion](docs/USAGE.md#permanently-delete-one-playlist) after a separate preview and explicit approval. Deletion stays blocked in clients without MCP form support. You can still add [scheduled uploads to private playlists](docs/USAGE.md#scheduled-videos-in-private-playlists) alongside released videos. The connector checks each release time and leaves it unchanged.
The plugin offers **30 channel tools** and **one offline form test**. For a deletion, the owner must type the one-time phrase displayed in the form, check the box and accept. A checkbox-only reply cannot authorize deletion.
It retains reviewed channel branding, Studio A/B-test error handling, native
Settings and the focused Add channel dialog. The runtime uses Python's standard
library and requires **macOS with Python 3.11 or later**. It fetches no dependencies
and does not start Google sign-in during installation. See the [comment/reply guide](docs/COMMENTS.md)
for pagination, access, approval and recovery limits.

| Capability | Tools |
| --- | --- |
| Connected channels and video data | `list_connections`, `get_channel`, `list_videos`, `get_video_details` |
| Channel description and banner | `get_channel_branding`, `prepare_channel_update`, `apply_channel_update` |
| Playlists | `list_playlists`, `list_playlist_items`, `prepare_playlist_update`, `apply_playlist_update` |
| Local confirmation test | `test_playlist_confirmation` (no arguments or YouTube access) |
| Permanent playlist deletion | `prepare_playlist_deletion`, `apply_playlist_deletion`, `get_playlist_deletion_status` |
| Channel Home | `list_home_sections`, `prepare_home_layout`, `apply_home_layout` |
| Performance reports | `get_analytics` |
| Video comments and approved replies | `list_comments`, `list_comment_replies`, `prepare_comment_reply`, `publish_comment_reply` |
| Uploads and publication progress | `prepare_publication`, `publish_publication`, `get_publication_status` |
| Existing video metadata, tags, translations and supported settings | `prepare_video_update`, `apply_video_update` |
| Existing caption tracks and asset replacements | `get_video_captions`, `prepare_video_asset_update`, `apply_video_asset_update` |

Publication and edits require an exact prepared plan and explicit approval for
the selected channel, assets, metadata and Google destination. Connecting a
channel does not authorize uploads or comment replies. Deleting a whole playlist requires its own explicit approval. The connector cannot delete videos.

See the [v1.10.0 release notes](CHANGELOG.md#1100--2026-12-24) and the
[upgrade and usage guide](docs/USAGE.md) for installation updates, examples,
supported fields and verification limits.

Open **Plugins → Adovo YouTube MCP → Settings** in Codex. Saved channel names,
IDs and access levels appear as native rows on the plugin page. **Add channel**
opens a dialog inside Codex for access choice and channel confirmation. Google
account/channel selection opens in the system browser only after Continue with
Google. Existing authorizations are reused. See the [channel manager guide](docs/CHANNEL_MANAGER.md).
The installer accepts the reviewed v1.5.2 and v1.5.3 runtimes while preserving
local configuration, grants and saved work.

## Install from this source checkout

Clone or download this repository, then run these commands in its root using an
existing Codex CLI with plugin support:

```sh
codex plugin marketplace add .
codex plugin add adovo-youtube-mcp@adovo-youtube
```

For desktop builds whose portable loader shows Skills but no bundled MCP server,
use the [local compatibility-package procedure](docs/CHANNEL_MANAGER.md#desktop-compatibility-package).
It builds native-compatible metadata and explicit local startup paths. Keep that
generated package outside the source checkout; its paths are specific to the Mac
where it was built. The builder copies no OAuth credentials or saved channel data.

The plugin starts its local stdio settings adapter around the contained connector.
Setup checks the installation; the channel controls live in the plugin page.
Opening settings or its Add channel dialog does not start Google sign-in;
**Continue with Google** does.

**OAuth app credentials are intentionally excluded from this repository.** An
existing configured installation can reuse its protected configuration and grants.
For a fresh installation, a maintainer must provision a Google Desktop OAuth app
locally before channel connection:

1. Prepare the local runtime without sign-in:

   ```sh
   python3 -I -B plugins/adovo-youtube-mcp/skills/youtube-connect/scripts/setup.py install --plugin-managed --allow-unconfigured
   ```

2. Use the connector path printed by setup. Save the Google Desktop OAuth JSON
   privately as `.private/client_secret.json` there, owned by your user with
   permissions `600`; `.private` must have permissions `700`. The default
   connector directory is `~/Library/Application Support/Adovo YouTube MCP`.
   See the [placeholder format](plugins/adovo-youtube-mcp/skills/youtube-connect/assets/google-desktop-client.example.json).
   Do not overwrite an already configured installation's client or grants.

3. Open the plugin page's Settings section, then choose **Add channel**. Choose View &
   Analytics or Publish & Manage, continue to Google's system-browser flow,
   then return to the manager and confirm the exact channel. Repeat to add more.
   Chat-guided connection remains available.

Do not paste OAuth credentials or tokens into chat or commit them to Git. An
example JSON is not a working client. OAuth app provisioning and Google scope
verification must be handled by the operator; this source release does not claim
Google approval or a plugin-directory listing.

See the [installation guide](plugins/adovo-youtube-mcp/INSTALL.md) and
[publication and update workflow](plugins/adovo-youtube-mcp/skills/youtube-connect/references/publication.md).

## Data boundaries

Saved grants, uploads and receipts live outside this repository in the connector's
private runtime directory. Tokens are local owner-only plaintext files; file
permissions are not encryption. The contained main process has no outbound
network access. Its separate broker validates fixed Google operations and uses
verified TLS. Runtime setup uses a clean environment and a deny-network sandbox;
it fails closed when the required macOS containment is unavailable.

Google destinations are `accounts.google.com` for browser consent,
`oauth2.googleapis.com` for token exchange/refresh, `www.googleapis.com` for
YouTube reads/writes, and `youtubeanalytics.googleapis.com` for Analytics.
Individual transfers still need the user's authorization. See
[SECURITY.md](SECURITY.md) for review and reporting guidance.

## Verification and limits

Run the fake-only checks with an existing Python 3.11+ runtime:

```sh
python3 -I -B tools/verify.py
```

The suite verifies the exported file manifests and runs **245 offline tests**
(117 connector/publication/update/comment, 16 installer, 16 manager, 15 native-settings,
21 channel-branding, 22 comment-reply, 35 collection and 3 package-builder tests).
Tests use fake files, identities, grants and provider responses; they do not
exercise Google or start sign-in. Use your required offline execution wrapper
when your environment has one.

An additional development check uses an existing Node runtime, without downloads:

```sh
node plugins/adovo-youtube-mcp/skills/youtube-connect/tests/native_ui.cjs
```

It exercises the MCP Apps bridge and dialog logic with a fake host and DOM. It
does not assert browser layout or live Google consent. The v1.7.0 connector adds
fixed channel-branding operations. The installer recognizes the reviewed v1.6.0
payload used by plugin versions v1.6.0–v1.6.4 and preserves existing authorizations.

Metadata updates preserve unrequested supported fields, write only changed API
parts, and use ownership, snapshot and ETag checks. Supported edits now include
tags, category, languages, privacy/schedule, license, embedding, extended
statistics, audience/disclosures, translations and recording date, alongside
title/description. Caption file replacement keeps the existing standard track ID and
settings, then verifies downloaded cue text and millisecond timings; presentation
styling is not compared. Thumbnail receipts confirm API acceptance of the exact
hashed file, without pixel or CDN-propagation verification. An attempted update
plan does not resend a write; uncertain results require inspection or read-only
recovery of that same plan.

The v1.5.3 installer passed isolated fresh-install, repeated-install and migration
checks using fake local configuration/grants. Real Google consent was not part
of those checks. Earlier v1.5.2 testing on a synthetic private video also
passed a metadata update-and-restore test for tags, category, both languages,
embedding, extended statistics and a translation; visibility stayed private.
Scheduling, visibility transitions and disclosure edits were tested offline.
Synthetic-media disclosure has write-response acknowledgment only; a later
video read cannot verify it. See the release notes for full coverage and limits.
Thumbnail/caption live
replacement testing is a separately authorized operation and is not represented
as completed by this source publication.

## Attribution and licensing

Adovo's original code and accompanying documentation are licensed under the
[MIT License](LICENSE), copyright 2026 Adovo Innovations Pvt Ltd. The plugin
package includes the same license. See [NOTICE](NOTICE) and
[third-party notices](THIRD_PARTY_NOTICES.md). The existing upstream MIT license
and copyright notice are preserved unchanged with the connector.
