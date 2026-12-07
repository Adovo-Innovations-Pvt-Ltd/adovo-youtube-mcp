# Publication after connection

## Existing-video metadata edits in 1.5.2

YouTube may include a default-language localization equal to the main title/description in readback. That redundant alias is compared through the main fields; all non-default translations remain exact. An added alias is reported in receipt.server_added_localizations. An explicit default-language localization must match the approved main text, so a localization cannot silently change the main title/description. A title-only edit never gains an extra localization write solely to update this derived alias.

prepare_video_update accepts title, description, tags, category_id, language, audio_language, privacy, publish_at, license, embeddable, public_stats_viewable, made_for_kids, paid_promotion, synthetic_media, localizations and recording_date. Apply the exact approved plan with apply_video_update. Public, unlisted and private owned videos can have supported metadata edited; the private test fixture is not permission to change its visibility.

Tags replace the entire list; [] clears it. Localizations replace the entire language-to-title/description map; {} clears it. Nonempty localizations require a default language. Recording date and languages can be set, but clearing them is not implemented because omission preserves/reset behavior is field-specific. Scheduling requires a future ISO8601 time with timezone, currently private visibility and a never-published video; Google enforces publication history. An empty publish_at cancels an existing schedule. A previously published video cannot be scheduled again through this endpoint. No past-time publication shortcut is allowed. public_stats_viewable affects extended statistics, not ordinary views/ratings.

The preview shows complete supported before/after values and changed parts. Approval must cover the exact channel/video, values, disclosures, visibility/schedule and www.googleapis.com; OAuth refresh remains only at oauth2.googleapis.com. Unrequested supported metadata is preserved, complete writable values are carried inside each changed part, and only changed parts are sent in one conditional ETag PUT. Tags must satisfy the combined 500-character limit; the new editor rejects duplicate tags, tags over 100 characters and single-character ASCII/Latin-1 tags that Google silently drops.

Google does not return containsSyntheticMedia in videos.list. New metadata snapshots therefore treat its previous value as unknown and omit the field from unrelated status edits, which preserves it. An explicit synthetic_media change is verified only by an exact saved write-response acknowledgment, reported separately from readable verified_metadata. A lost/missing acknowledgment returns uncertain and the same plan never resends. The previous disclosure cannot be reconstructed for an automatic restoration test. Do not claim a later GET verifies it, and do not infer a disclosure from the content without the user's instruction.

Old title/description plans remain compatible. Attempted new plans only read on retry; completed plans return saved receipts. Readable fields are checked after the write, including unchanged supported parts. A future schedule that takes effect during read-only recovery can be recognized as the already approved public release. Deprecated location fields, brand-partner linking, playlist membership and other unsupported/studio-only settings are outside this metadata editor. Media, thumbnails and captions use their existing separate workflows.

## Studio A/B testing restrictions

An exact structured `UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE` rejection
means a title test blocks the metadata write. Thumbnail `403 forbidden` is
ambiguous: an active thumbnail test, permissions or eligibility may cause it.
Never tell the user that a test is confirmed from that thumbnail error alone.

Rejected existing-video plans return `phase=blocked` as an MCP tool error with
`reason_code`, `studio_url` and next steps. Direct the user to the selected
channel/video in Studio, then Analytics → Reach → Manage test. They can let a
test finish or explicitly stop it there. No test is stopped and no browser is
opened automatically. If no test is active, check access and eligibility;
ordinary inspection does not require reconnecting.

After Studio inspection, an explicitly requested preparation can create a new
plan from a known rejection. Obtain fresh approval before applying it. The old
blocked plan is not reset, and uncertain attempts must never be bypassed this way.
Blocked plans return the saved explanation on repeat, including after restart,
without any Google call or token refresh. Review Studio before another prepared
and approved edit; never reset state or force an old plan to resend. A rejection
is not a successful receipt and is separate from an uncertain, unacknowledged
attempt. Arbitrary provider messages are never relayed. This does not add a
public API for creating, stopping or reading native A/B experiments.

References: https://developers.google.com/youtube/data/reference/rest/v3/errors
and https://support.google.com/youtube/answer/16391400 .

## Existing-video thumbnails and captions

Version 1.4.0 adds get_video_captions, prepare_video_asset_update and apply_video_asset_update. Stage an owner-only JPEG/PNG thumbnail or UTF-8 timed SRT/VTT file in uploads. Prepare exactly one thumbnail_file OR an existing caption_id plus caption_file, with the explicit owned channel_id and video_id. Caption selection verifies the exact standard track belongs to the owned video; automatic tracks are rejected. The current caption must be serving. Preparation downloads its VTT contents for comparison; it uploads no media. Cue verification supports at most 8 MB of UTF-8 text, compares text and millisecond timings across SRT/VTT conversion, and does not compare presentation styling.

Review the returned target, file hash, preserved metadata/settings and verification limit. Obtain approval for the exact replacement and Google's www.googleapis.com destination, including caption reads and any oauth2.googleapis.com refresh as applicable, before applying. A hash binds content; it is not consent. Existing exact authorization is sufficient. Thumbnail updates preserve all video metadata/settings and require completed processing. Caption updates use a conditional PUT with the exact track ID and ETag and part=id, leaving track metadata/draft state untouched. No caption insertion, deletion, visibility edit or media re-upload occurs.

Retry the same attempted plan only. Caption processing/readback can return phase=verifying; retries only list/download and compare the same track. Completed plans return their receipt without API traffic. A fresh explicit preparation after completion permits a later replacement/restoration. Changed preview metadata, caption ETag, caption text or staged files stop an unattempted write.

Thumbnail success proves YouTube accepted the exact hashed file. The API offers no uploaded-image hash or pixel readback, and a stable thumbnail URL/hasCustomThumbnail flag cannot prove image identity or detect every concurrent image change. The connector does not fetch CDN images or expand its Google host allowlist. If the thumbnail write response is lost, phase=uncertain requests inspection in YouTube Studio and never resends. Restoration uses the exact local original file with separate explicit approval; it does not claim byte-identical server encoding or immediate CDN propagation.

Use the three native publication tools: prepare_publication, publish_publication and get_publication_status. Always select a returned channel_id. Stage only the approved media, custom cover, UTF-8 timed SRT/VTT captions and manifest in that connector's uploads directory (700), with owner-only regular files (600), flat filenames and no symlinks or remote URLs.

The manifest supports title, description/chapters/credits, tags, hashtags, category_id, language, audio_language, localizations, recording_date, privacy, publish_at, made_for_kids, paid_promotion, synthetic_media, notify_subscribers, license, embeddable, public_stats_viewable and existing same-channel playlists. Captions reference file/language/name. An untimed transcript needs timing before caption upload; the connector does not transcribe or generate artwork.

Prepare with the explicit channel and manifest filename. Show the returned complete plan, hashes, cover/caption choices, disclosures, subscriber preference, visibility and timezone-specific release time to the user. Obtain approval for that exact package going to Google's YouTube API before calling publish_publication. The confirmation hash is a content binding, not consent. Repeated bounded calls resume the same job; never start a duplicate to work around an uncertain result.

Initial upload stays private. Processing, cover, captions, playlist ownership and stored metadata are checked before applying the approved visibility/schedule. Scheduling uses private privacy plus a future ISO8601 publish_at with explicit timezone. Google executes the accepted release; the local host must remain available until upload/finalization complete. A private upload without publish_at stays private. Publishing requires the separate management grant and never follows automatically from channel connection.

## Title/description-only edits and legacy plans

Use prepare_video_update with the explicit channel_id, owned video_id, and title and/or description. An empty description explicitly clears it; an omitted field is preserved. Show the complete before/after review, preserved snippet fields and video settings. Obtain user approval for those exact values going to Google's YouTube API before apply_video_update. Existing authorization that already covers that exact edit is sufficient; do not ask twice.

Apply the returned plan_id and confirmation_hash only after approval. This updates only the snippet part: title and description change while tags, category and language fields are preserved. Visibility, schedule, media, thumbnail and caption tracks are not part of the write. Fresh ownership/metadata checks and an If-Match ETag prevent overwriting concurrent changes; re-prepare if the preview is stale. Verify the resulting title/description and preserved settings. Repeating a completed plan returns its saved receipt without another write; a lost response can resume the same plan after readback. Never create a new plan to work around an uncertain write.

YouTube can populate defaultAudioLanguage when it was previously absent. Readback accepts and reports that newly added field in receipt.server_added_fields only after an attempted approved write. Existing audio-language values and all strict preflight comparisons remain protected; no language value is deliberately added to an approved update payload.

After a write attempt, verification polls readback briefly. If YouTube still returns the before-state, apply_video_update returns phase=verifying; retry the same plan for more reads. It never repeats an attempted write. Unexpected metadata still stops verification. A saved completed receipt remains idempotent; preparing a fresh explicitly requested edit after a completed restore creates a fresh plan.


## Channel descriptions and banners (v1.7.0)

Use get_channel_branding for a selected saved channel, then prepare_channel_update
with description OR an owner-only staged banner_file. Preparing uploads nothing.
Review the exact channel, before/after, preserved fields, image hash and limits.
Apply only with explicit approval for that metadata/file to www.googleapis.com;
refresh uses oauth2.googleapis.com. Confirmation hashes bind content, not consent.
Existing Publish & Manage access is required; no reconnection is started.

Descriptions preserve other known writable branding fields and use ETags. Banner
headers must be JPEG/PNG, 16:9, at least 2048x1152 and at most 6 MiB. YouTube
validates decoded images. Banner uploads have no documented conditional-write
precondition; a snapshot cannot prevent a concurrent edit during upload. Banner
URL identity matching is not pixel, crop or CDN-propagation verification.

An attempted plan never repeats its write. Retry verifying plans for reads only.
Lost banner acknowledgments remain uncertain and require Studio inspection; do
not prepare another plan to force a resend. Restoration needs a new plan and
approval for exact original values/file; a prior exact update-and-restore
approval may cover it. Do not claim exact restoration from a cropped rendition.
The tools do not edit names, handles or profile images, or create channels.


## Approved comment replies (v1.8.0)

Select channel_id from the saved inventory and video_id/thread_id from an owned
video-comment read. prepare_comment_reply reads and verifies that target, the
original top-level comment and canReply, then saves an owner-only plan with the
exact reply_text. Show the complete original, author, channel/video names and
IDs, draft and verification limits. Preparing posts nothing. Empty/whitespace
text, invalid Unicode, forbidden controls and text over the local 10,000-character
limit are rejected before Google reads.

Posting requires explicit destination/data approval for that exact reply,
parent and selected channel: parent ID and reply text plus access token go only
to www.googleapis.com, with any normal refresh only at oauth2.googleapis.com.
Call publish_comment_reply with the exact prepared plan_id and confirmation_hash;
the hash is not user consent. The connector and fixed broker recheck the original
and target before the POST. No reconnection or additional scope is needed for
existing compatible Publish & Manage grants.

Per-thread locks serialize attempts. An owner-only target guard and attempted
state are saved before the request. A completed plan returns its receipt with
no Google access. Repeating preparation of the same text/thread reuses that
plan. A lost/invalid acknowledgment never resends and blocks new drafts on that
thread. If the reply ID was saved, retry only that same plan for reads; API
readback must match ID, parent, author channel and exact text. Otherwise inspect
Studio and report uncertainty; never create a replacement draft or remove state
to force a resend. Manual inspection does not automatically authorize another
write, and no automated reset, delete or force-retry is provided.

Receipts report API acceptance and matching readback; YouTube may moderate an
accepted reply. Public visibility is not verified. There is no documented API
idempotency key or atomic original-comment precondition, so a parent may change
after the last check and before posting. No top-level posts, automatic replies,
comment edits, deletion or moderation are exposed. Reference: official
https://developers.google.com/youtube/data/reference/rest/v3/comments/insert .
