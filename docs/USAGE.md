# Upgrade and use v1.8.0

The source and bundled plugin are open source under the [MIT License](../LICENSE).
Third-party notices remain included with the connector.

Use macOS, an existing Python 3.11+ runtime, and a local MCP/plugin host. This
package fetches no dependencies. See the [release notes](../CHANGELOG.md) for
changes and the [README](../README.md#install-from-this-source-checkout) for
fresh-install OAuth provisioning.

v1.8.0 adds `list_comments`, `list_comment_replies`, `prepare_comment_reply` and
`publish_comment_reply`, for 20 tools total. Read published video comments across
one selected channel or an owned video, follow pages of replies, then draft an
exact response for review and explicit approval. See [comments and approved replies](COMMENTS.md).

Channel branding, video edits, Studio A/B-test error handling,
[native channel settings](CHANNEL_MANAGER.md) and the desktop compatibility builder
remain available. Open Plugins → Adovo YouTube MCP → Settings to see saved channels
and use Add channel inside Codex. Compatible authorizations are reused without
reconnection; this release adds no OAuth scope or provider host.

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
Confirm the installed plugin manifest shows `1.8.0`; the 20-tool list includes the four comment/reply tools,
`get_channel_branding`, `prepare_channel_update` and `apply_channel_update`.
`prepare_video_update` includes `tags` and the fields below. Online checks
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

## Update a channel description or banner

Select an exact channel from `list_connections`. Use `get_channel_branding` to
read its current branding, then prepare **one** operation with
`prepare_channel_update`: supply `description` OR a staged `banner_file`, alongside
the exact `channel_id`. An empty description clears it.

Banners must be at most 6 MiB with 16:9 dimensions of at least 2048×1152;
2560×1440 is recommended. The local check validates image headers and YouTube
validates the decoded image. Stage a regular owner-only JPEG/PNG file (mode 600)
under the mode-700 uploads directory. Paths, URLs and symlinks are rejected.

Review the channel, description before/after, preserved branding values, banner
SHA-256 and verification limits. Only after approving that exact metadata/file
transfer to `www.googleapis.com`, call `apply_channel_update` with the returned
`channel_id`, `plan_id` and `confirmation_hash`. Any needed token refresh uses
`oauth2.googleapis.com`. The hash binds content, not permission. Existing Publish
& Manage access is required; the tools never start reconnection.

Description writes preserve unrequested supported fields and use a snapshot and
ETag check. Banner uploads have no documented conditional-write precondition:
the snapshot check cannot guard against a change during upload. Banner readback
compares Google image-identity URLs, ignoring size transformations and host
aliases; it does not verify pixels, cropping or CDN propagation.

For `verifying`, retry the same plan for reads only. A lost banner acknowledgment
returns `uncertain`; inspect YouTube Studio before any new replacement plan.
Attempted plans never resend writes. Restoration needs a fresh plan and approval
for the exact original values/file. Keep the original banner file; a cropped CDN
rendition is not an exact backup. Name, handle, profile image and channel creation
are not supported.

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

### A/B test and thumbnail permission errors

If Google returns `UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE`, the MCP
explains that the metadata update was rejected because a title test is active.
A thumbnail `403 forbidden` has several possible causes: an active thumbnail
test, channel access or video eligibility. The MCP does not infer a confirmed
test from that ambiguous response.

These rejected existing-video plans return an MCP error containing `phase=blocked`,
a fixed `reason_code`, `studio_url`, and instructions. Open the selected channel
and video in Studio, then **Analytics → Reach → Manage test**. Let a test finish,
or explicitly stop it there. If no test is active, check access and eligibility.
Review the video before preparing and approving another update. A blocked plan
never resends a write, including after a restart; repeating it returns the saved
explanation without a Google request or token refresh. After inspecting Studio,
an explicitly requested preparation creates a new plan, requiring fresh approval;
the old blocked plan is not reset. Never do this to force an uncertain attempt
to resend. Reconnecting is not
required just to inspect a test. The MCP does not open Studio or stop tests
automatically, and does not create or read native A/B experiments.

Only recognized structured Google error reasons are classified; error messages,
unknown errors and malformed response bodies are not echoed. Uncertain attempts
without a rejection response retain their existing read-only recovery behavior.
See Google's [API error reference](https://developers.google.com/youtube/data/reference/rest/v3/errors)
and [Studio A/B testing guide](https://support.google.com/youtube/answer/16391400).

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
