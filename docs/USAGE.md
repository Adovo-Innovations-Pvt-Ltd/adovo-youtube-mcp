# Upgrade and use v1.6.4

The source and bundled plugin are open source under the [MIT License](../LICENSE).
Third-party notices remain included with the connector.

Use macOS, an existing Python 3.11+ runtime, and a local MCP/plugin host. This
package fetches no dependencies. See the [release notes](../CHANGELOG.md) for
changes and the [README](../README.md#install-from-this-source-checkout) for
fresh-install OAuth provisioning.

v1.6.4 fixes newly added channel names displaying an internal Settings key when
Codex has an older tool inventory. Rows now carry their current names and a
fixed Saved status directly in the Settings response. It retains
[native channel settings](CHANNEL_MANAGER.md), the desktop compatibility builder,
and the existing connector and tools. Open Plugins → Adovo YouTube MCP → Settings
to see saved channels and use Add channel inside Codex.
Existing compatible authorizations are reused without reconnection.

## Upgrade an existing installation

Finish any active write/verification operation before changing the running
package. Keep local configuration, `.private`, `uploads` and receipts intact;
they live outside the repository. Do not replace a configured OAuth client.

For a marketplace registered from a local clone, run in that clone:

```sh
git pull --ff-only origin main
python3 -I -B tools/verify.py
codex plugin marketplace upgrade adovo-youtube
```

For a Git-backed marketplace, refresh it with
`codex plugin marketplace upgrade adovo-youtube`. Use
`codex plugin marketplace list` to check the registered source/name. A separately
managed local distribution may use another name; refresh that source instead
of installing a duplicate plugin. Select Adovo YouTube MCP in the desktop
Plugins Directory and update/install the refreshed entry, then restart the host
and start a new chat so the new tool schema loads. These marketplace commands
and the local-plugin reload workflow follow the
[official OpenAI documentation](https://developers.openai.com/plugins/build/plugins).

For an existing Codex CLI build that exposes `plugin add`, the equivalent
installation command after refreshing the source is:

```sh
codex plugin add adovo-youtube-mcp@adovo-youtube
```

The bundled installer upgrades recognized source files in place and preserves
the OAuth configuration, channel grants and saved plans. It refuses unknown
installed source. Do not delete private state to force an upgrade; review the
reported source mismatch first. Existing compatible Publish & Manage connections
need no new Google consent. A running old process must be restarted to use new
code; adding another channel does not require a restart.

After installing, ask: **“Check local setup and list my connected YouTube
channels.”** Local connections use `list_connections` without contacting Google.
Confirm the installed plugin manifest shows `1.6.4`; the
`prepare_video_update` schema includes `tags` and the fields below. Online checks
require authorization for the selected channel and Google destination.

In Settings, verify that a recently added channel displays its saved name rather
than `saved_channel_…`. The Saved status has no alternate values and cannot edit
or remove a channel authorization. Reopen the plugin page after adding a channel;
reload Codex after upgrading if an older plugin process is still running.

## Fresh install

Clone/download the repository and review it, then register its marketplace:

```sh
codex plugin marketplace add .
```

Install Adovo YouTube MCP from that marketplace in the desktop Plugins Directory,
or use `codex plugin add adovo-youtube-mcp@adovo-youtube` on a CLI supporting that
command. Follow the [local provisioning steps](../README.md#install-from-this-source-checkout).
Manual preparation before provisioning now works with:

```sh
python3 -I -B plugins/adovo-youtube-mcp/skills/youtube-connect/scripts/setup.py install --plugin-managed --allow-unconfigured
```

This creates the local runtime with zero connections and no sign-in. Save your
own valid OAuth app configuration privately before requesting channel connection.
The example client JSON is a placeholder, not working credentials. Installation
does not start Google sign-in. Ask to connect a channel when ready, select View &
Analytics or Publish & Manage, and confirm the exact returned channel. Each
channel needs its own authorization.

## Edit an existing video

Ask, for example:

> On my selected connected channel, prepare a tag and description update for
> the video I choose. Show the complete before/after plan before applying it.

Use `list_connections` to select a returned `channel_id`, then `list_videos`
or `get_video_details` to select an owned video. Publishing/editing requires
Publish & Manage access. A connection alone does not authorize a write.

For clients invoking MCP tools directly, call `prepare_video_update` with flat
arguments such as these. Replace the identifiers with actual returned IDs:

```json
{
  "channel_id": "YOUR_CHANNEL_ID",
  "video_id": "YOUR_VIDEO_ID",
  "description": "Updated description and credits.",
  "tags": ["education", "tutorial"],
  "language": "en",
  "audio_language": "en-US"
}
```

Review the returned complete before/after values, target and preserved settings.
Authorize the exact changes to `www.googleapis.com`, including any required
OAuth refresh at `oauth2.googleapis.com`. Then call `apply_video_update` with
that `channel_id` and the exact returned `plan_id` and `confirmation_hash`.
The hash binds content; it does not establish permission.

| Field | Behavior |
| --- | --- |
| `title`, `description` | Replace supplied text. Empty description clears it; omitted fields are preserved. |
| `tags` | Replace the full array; `[]` clears it. Respect the combined 500-character limit, no duplicates, at most 100 characters per tag, and no single-character ASCII/Latin-1 tags. |
| `category_id` | YouTube category ID as a string, not a category name. |
| `language`, `audio_language` | Set metadata/audio language codes, for example `en` or `en-US`. Clearing is not supported. |
| `privacy` | `private`, `unlisted` or `public`; requires approval for that visibility change. |
| `publish_at` | Future ISO8601 datetime with explicit timezone for an eligible private, never-published video; `""` cancels a schedule. Previously published videos cannot be rescheduled here. |
| `license` | `youtube` or `creativeCommon`. |
| `embeddable`, `public_stats_viewable` | Boolean embedding/extended-statistics settings. The latter does not hide ordinary views or ratings. |
| `made_for_kids`, `paid_promotion` | Boolean audience/paid-promotion declarations; use the owner's explicit choice. |
| `synthetic_media` | Boolean realistic altered/synthetic-media disclosure. Prior value is unreadable; verification uses the saved write-response acknowledgment only. |
| `localizations` | Replace the entire language-to-`{title, description}` map. `{}` clears non-default translations. Nonempty maps require a default language. |
| `recording_date` | Set an ISO8601 datetime with explicit timezone. Clearing is not supported. |

The preview validates values before writing. A default-language localization must
match the approved main title/description. Google may return this redundant alias
again after clearing non-default translations; it is reported separately.

For `phase=verifying`, retry **the same plan** for read-only verification.
Completed plans return saved receipts. An attempted plan never sends a second
write. For a mismatch, inspect fresh details and the receipt. For `uncertain`,
inspect YouTube Studio before further action; do not prepare another plan to
force a resend. Missing synthetic-media acknowledgment cannot be recovered by a
later video GET. Restoration is a new, explicitly reviewed edit after completion;
the old synthetic-media flag cannot be reconstructed automatically.

## Replace a thumbnail or existing caption

Stage the exact approved file under the connector's `uploads` directory: directory
permissions `700`, files `600`, flat names, regular files, no symlinks or URLs.
Use JPEG/PNG for a thumbnail and timed UTF-8 SRT/VTT for captions.

Call `prepare_video_asset_update` with `channel_id`, `video_id` and either
`thumbnail_file`, or an existing `caption_id` plus `caption_file`. Use
`get_video_captions` to choose a standard track; automatic tracks cannot be
replaced. The track must already be serving. Prepare one replacement per plan.
Review its hash, target, preserved settings and verification limit, then approve
the exact file transfer before `apply_video_asset_update` with the returned
plan ID/hash. Reuse that same plan for verification retries.

Thumbnail receipts prove API acceptance of the hashed file, not pixel identity
or immediate CDN propagation. Caption replacement preserves track ID/settings
and checks downloaded cue text and millisecond timings, not styling. No caption
insertion/deletion or video re-upload occurs. Keep an original local asset if
you want a separately approved restoration.

## Reads, Analytics and new uploads

Ask for a channel summary, up to 50 videos, video details, or date-range Analytics.
`get_analytics` supports `overview`, `top_videos`, `video_daily`, `retention` and
`traffic_sources`; the last three require one owned `video_id`. Supply explicit
channel and date range; reports use YouTube's reporting timezone. Channel totals
and a limited top-video report need not reconcile, and should be compared rather
than represented as identical populations.

For a new upload, stage the approved media and manifest, call
`prepare_publication`, review the exact package, and approve it before
`publish_publication`. Repeated bounded calls advance the same job; use
`get_publication_status` for progress. Initial upload remains private until the
approved assets/settings and processing checks finish. See the
[full publication reference](../plugins/adovo-youtube-mcp/skills/youtube-connect/references/publication.md)
for manifest fields and schedule requirements.

Supported Google destinations remain `accounts.google.com` for consent,
`oauth2.googleapis.com` for OAuth, `www.googleapis.com` for YouTube and
`youtubeanalytics.googleapis.com` for Analytics. Per-action approval and the
operator's confidentiality policy still apply. See [SECURITY.md](../SECURITY.md).
