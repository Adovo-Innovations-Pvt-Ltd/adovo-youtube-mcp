# Adovo YouTube MCP

Manage connected YouTube channels from a local MCP host: read channel and video
data, query Analytics, prepare private uploads, and apply reviewed video edits.

Version **1.5.3** provides thirteen tools. The runtime uses Python's standard
library and requires **macOS with Python 3.11 or later**. It does not download
dependencies or start Google sign-in during installation.

| Capability | Tools |
| --- | --- |
| Connected channels and video data | `list_connections`, `get_channel`, `list_videos`, `get_video_details` |
| Performance reports | `get_analytics` |
| Uploads and publication progress | `prepare_publication`, `publish_publication`, `get_publication_status` |
| Existing video metadata, tags, translations and supported settings | `prepare_video_update`, `apply_video_update` |
| Existing caption tracks and asset replacements | `get_video_captions`, `prepare_video_asset_update`, `apply_video_asset_update` |

Publication and edits require an exact prepared plan and explicit approval for
the selected channel, assets, metadata and Google destination. Connecting a
channel does not authorize uploads. There is no delete tool.

See the [v1.5.3 release notes](CHANGELOG.md#153--2026-12-06) and the
[upgrade and usage guide](docs/USAGE.md) for installation updates, examples,
supported fields and verification limits.

v1.5.3 fixes manual preparation with `install --allow-unconfigured` before an
OAuth app has been provisioned. It also recognizes the exact reviewed v1.5.2
runtime during upgrade and preserves local configuration, grants and saved work.

## Install from this source checkout

Clone or download this repository, then run these commands in its root using an
existing Codex CLI with plugin support:

```sh
codex plugin marketplace add .
codex plugin add adovo-youtube-mcp@adovo-youtube
```

The plugin starts its contained local stdio MCP. Ask it to check local setup.
Google sign-in starts only after an explicit request to connect a channel.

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

3. Ask to connect the intended channel. Choose View & Analytics or Publish &
   Manage, complete consent in Google's system-browser flow, then confirm the
   exact returned channel. Multiple channels can be connected in the same chat.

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

The suite verifies the exported file manifests and runs **111 offline tests**
(95 connector/publication/update tests and 16 installer tests).
Tests use fake files, identities, grants and provider responses; they do not
exercise Google or start sign-in. Use your required offline execution wrapper
when your environment has one.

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

Adovo's code has not been assigned a new open-source license by this publication.
See [NOTICE](NOTICE) and [third-party notices](THIRD_PARTY_NOTICES.md). The existing
upstream MIT license is preserved with the connector.
