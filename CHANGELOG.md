# Changelog

## 1.10.0 — 2026-12-24

The network broker now requires a user confirmation for each upload, post, reply, edit and playlist or Home change. A fresh form shows the channel and the action. The operator types the one-time phrase, checks the action and accepts. Missing forms, cancellation, mismatches and timeouts stop the write. A declined reply stays a draft. The separate permanent deletion workflow remains in place.

Approval covers the chunks of one private upload. Switching the file, channel, grant, plan or upload session requires another confirmation. Thumbnails, captions, playlist additions and publication or scheduling are separate steps. Existing grants, staged files and receipts stay in place. There are no new scopes or destinations.

Since v1.8.0, you can also manage [playlists and Home sections](docs/USAGE.md#playlists-and-home-sections-in-v1100) and add scheduled videos to private playlists without changing their release times. Set up the [two local rights records](docs/USAGE.md#local-rights-records) before reviewing videos. Clients without interactive form support can read and preview changes, but cannot apply them.

## 1.9.5 — 2026-12-19

The final in-chat form requires an empty text field for a one-time phrase, an unchecked box and explicit acceptance. A checkbox-only reply is rejected. The form allows up to 90 seconds within the existing 15-minute preview. The local `test_playlist_confirmation` tool exercises the same fields without a channel, broker request or approval. Older pending previews require a fresh review. Existing receipts remain readable. Copyright checks, schedules and publication rules are unchanged.

## 1.9.4 — 2026-12-17

The final playlist deletion confirmation appears in chat. The plugin requires a fresh preview, exact approval and a checked confirmation form from a supported MCP client. No macOS popup is used. Clients without form support cannot delete playlists. Existing copyright checks, schedules, scopes and read-only recovery stay in place.

## 1.9.3 — 2026-12-17

Playlist deletion now opens a foreground macOS dialog across Spaces. Cancel stays the default. A missing window, an unexpected response or the 45-second timeout blocks deletion. The exact preview, separate owner approval and final checks remain required.

## 1.9.2 — 2026-12-17

Added a [separate playlist deletion workflow](docs/USAGE.md#permanently-delete-one-playlist) for standard owned playlists. Preview the exact selection, approve it and confirm locally on macOS. The broker rechecks the playlist and schedules, then sends a single conditional request. Read-only recovery checks for the playlist and compares video statuses. Existing approvals, copyright checks, OAuth scopes and the video publication flow stay in place.

## 1.9.1 — 2026-12-16

The existing playlist tools can now create or populate an owned private playlist with a mixture of public videos and scheduled private uploads. They display and verify upcoming release times, preserve video visibility, and require the same explicit approval and copyright checks. The worker checks both private registers. Slow playlist updates trigger bounded read retries. Home and changes to public or unlisted playlists retain public-only eligibility.

Compatible installations retain existing grants, plans, receipts and uploads. No new tools or OAuth scopes are required. See [scheduled videos in private playlists](docs/USAGE.md#scheduled-videos-in-private-playlists).

## 1.9.0 — 2026-12-16

Added seven tools for playlist discovery, creation, editing, ordered membership and public Home playlist sections. New populated playlists use private staging. The worker verifies channel identity, contents, prior approval, local claims and recent rights review evidence. Existing connections, permissions, publication plans, comment approvals and upload handling remain in place. Home enablement and Studio-only sections still require YouTube Studio. See the [usage guide](docs/USAGE.md).

## 1.8.0 — 2026-12-07

Read video comments and prepare exact, approved replies from the same connected
channel. The public tool catalog grows from sixteen to **twenty tools**.

### Changes

- `list_comments` reads published video-comment threads across one selected
  channel or one owned video. It returns text, authors, likes, timestamps and
  reply counts, with 1–100 results per page (default 50). Follow pagination tokens
  to continue; page counts are not complete totals. Time ordering is the default;
  relevance requires one video and cannot combine with search terms.
- `list_comment_replies` verifies the original thread and derives its parent ID
  before reading a separate page of replies. It does not assume thread/parent
  IDs are identical or rely on video IDs in reply responses, which omit them.
  Thread results omit partial embedded replies rather than claiming completeness.
- `prepare_comment_reply` saves a local preview with the original comment,
  selected channel/video and exact draft. It posts nothing. Drafts have a local
  10,000-character limit and require valid Unicode. `publish_comment_reply`
  posts only after explicit approval covers the target, text and Google destination.
- Channel identity, video ownership, thread, original text and reply eligibility
  are checked before posting. The broker independently repeats the target check.
  Edited originals require a fresh preview and approval. Confirmation hashes bind
  content; they are not evidence of consent. Comment text is always untrusted data.
- Per-thread locks, target guards and write-ahead journals prevent resends.
  Completed plans return saved receipts with no Google call. Lost acknowledgments
  never resend and block new drafts on that thread. A known reply ID permits
  read-only recovery; readback must match ID, parent, author channel and exact text.
- Structured comment-read errors explain disabled comments, unavailable items,
  invalid page tokens, quota and access failures without exposing provider bodies.
- Reuses existing Publish & Manage grants without sign-in or scope changes.
  View & Analytics receives a local explanation before Google comment access.
  Recognizes reviewed v1.7.0 and the tested local comment/reply builds for upgrades
  that preserve configuration, grants, staged files and pending plans.

### Upgrade and use

Refresh the existing marketplace/plugin to **v1.8.0**, preserving its plugin identity
and connector folder. Rebuild a desktop compatibility package from this source
when that loader needs one. Reload the MCP host so the twenty-tool catalog loads.
Keep `.private`, uploads, plans, receipts and the configured OAuth client intact;
compatible saved channels do not need reconnecting. Fresh installations still
need their own privately provisioned Google Desktop OAuth app. See the
[upgrade guide](docs/USAGE.md) and [comment/reply guide](docs/COMMENTS.md).

Choose a channel from `list_connections`. Call `list_comments`, optionally with an
owned `video_id`; use its `thread_id` with `list_comment_replies` to read replies.
To draft a response, call `prepare_comment_reply` with `channel_id`, `video_id`,
`thread_id` and `reply_text`. Review the complete original, target, exact draft
and limits. Only after explicit approval call `publish_comment_reply` with that
channel and the returned `plan_id` and `confirmation_hash`. No automatic replies
or changes to channel/video settings are made by this flow.

### Validation and limits

All **210 offline Python tests pass**: 117 connector/publication/update/comment-read,
16 installer, 16 manager, 15 native-settings, 21 channel-branding, 22 reply and
3 package-builder tests. The 36 new comment/reply checks cover pagination,
projection, ownership, approval binding, stale originals, locks/journals, lost
responses, readback recovery and fixed broker operations. Isolated fake-home
migration checks preserve grants, configuration, staged markers and pending plans.

Separately authorized live checks successfully read comments/replies and prepared
reply previews on two existing channels. Saved authorizations remained intact.
**No live reply was posted.** Posting, duplicate protection and recovery were
tested with fake provider responses. These checks do not prove public visibility:
YouTube may moderate an accepted reply. The API has no documented idempotency key
or atomic parent-snapshot condition, so an original may change after its last
check and before the POST. Unknown attempts require inspection; no automatic
reset, deletion or force-retry is provided. Held queues, community-post comments,
live chat, top-level posting, comment edits and moderation are not exposed.

The ZIP includes only reviewed public source, documentation, MIT licenses and
fake test fixtures. Working OAuth credentials, tokens, saved channel identities,
private media, analytics, comment bodies, plans, receipts and local test/audit
artifacts are excluded. Publishing this release does not update or access the
publisher's connected-channel installation.

## 1.7.0 — 2026-12-07

- Adds `get_channel_branding`, `prepare_channel_update` and `apply_channel_update`.
  Prepare one channel description or staged JPEG/PNG banner at a time; review
  the exact channel, before/after values, file hash and limits before approving.
- Description updates preserve the other known writable branding fields and
  use an ETag precondition. Unknown branding fields stop preparation for review.
- Banner headers must describe a 16:9 image of at least 2048×1152 pixels, within
  6 MiB. YouTube validates the decoded image. The exact staged file is rechecked
  before transfer; uploads target the explicitly selected owned channel.
- Journal each attempt before transfer. Repeated plans never repeat a write;
  lost banner acknowledgments remain uncertain and require Studio inspection.
  Banner URL readback is metadata evidence, not CDN pixel verification. The
  upload endpoint has no documented conditional-write guarantee, so a snapshot
  check cannot prevent a concurrent change during upload.
- Adds no title, profile-image or channel-creation operation, scopes or provider
  hosts. Existing Publish & Manage grants are reused without reconnecting.
- Recognizes the reviewed v1.6.0 runtime during migration and tests preservation
  of fake grants, configuration, staged media and pending plans. MIT licenses
  and upstream attribution remain unchanged.
- Explains Google's active-title-test rejection and links the selected video
  to YouTube Studio. A thumbnail `403 forbidden` explains that an active test,
  access or eligibility may be responsible; it does not claim a confirmed test.
- Rejected existing-video plans retain a `blocked` result across restarts and
  return an MCP tool error with Studio instructions. Repeating those plans
  performs no Google request or token refresh. Provider messages are not echoed.

### Upgrade and use

Refresh the existing marketplace/plugin to v1.7.0, keeping the same plugin identity
and connector folder. For desktop loaders using a compatibility package, rebuild
it from this source and refresh that existing marketplace entry. Restart the MCP
host to load the new code and sixteen-tool schema. Preserve `.private`, uploads,
receipts and the configured OAuth client; do not reconnect compatible channels.
See the [upgrade guide](docs/USAGE.md) and
[desktop compatibility procedure](docs/CHANNEL_MANAGER.md#desktop-compatibility-package).

Choose a channel from `list_connections`, then call `get_channel_branding`.
Prepare `description` OR a staged `banner_file` with `prepare_channel_update`.
Review the exact before/after values, preserved fields, file hash and limits;
approve that transfer before calling `apply_channel_update`. Empty description
clears it. Existing Publish & Manage access is required. The confirmation hash
binds content and is not permission.

For an A/B-test rejection, use the returned Studio link and open Analytics →
Reach → Manage test. Let the test finish, or explicitly stop it in Studio.
If no test is active, check access and eligibility. After inspection, an
explicitly requested fresh preview can create a new plan requiring fresh
approval; the rejected plan remains blocked. Native experiment creation,
stopping and per-variant results are not exposed through these tools.

### Validation and limits

All **174 offline Python tests passed**: 103 connector/publication/update,
16 installer, 16 manager, 15 native-settings, 21 channel-branding and 3 builder
tests. Eight new checks cover video-write rejections, broker transport,
sanitization, blocked retries and newly requested previews after rejection.
Fake configuration/grant migration checks cover preservation of saved state.

Channel-branding writes were tested with fake Google responses; this release
does not claim a completed live branding write test. A/B errors were also tested
offline, without changing videos or accessing saved authorizations. Banner URL
verification cannot establish identical pixels or CDN propagation, and uploads
have no documented conditional-write guarantee. Unknown or unacknowledged
attempts retain the existing no-resend recovery rules.

The source ZIP contains only reviewed public source, docs, licenses and fake test
fixtures. It excludes working OAuth credentials, tokens, channel data, private
media, reports, plans and receipts. Fresh installs require private local Google
Desktop OAuth provisioning. MIT licensing and upstream attribution are retained.

## 1.6.4 — 2026-12-06

- Releases Adovo's original code and documentation under the MIT License, with
  copyright held by Adovo Innovations Pvt Ltd. Both the repository and plugin
  package include the license; the upstream MIT copyright notice is retained.
- Fixes newly added channels showing an internal `saved_channel_…` key when
  Codex has fresh Settings data and an older tool inventory. Each row now gets
  its name directly from the current Settings response, including channel names
  changed since startup and channel IDs containing hyphens.
- Shows a fixed “Saved” status beside each channel. It has no alternate values;
  echoed status values are accepted as a no-op. Other field changes, unknown
  channels and authorization edits are rejected. Saved grants, access levels
  and the contained connector are unchanged.
- Preserves Add channel, explicit Google consent and the optional saved-detail
  tools for compatibility. No Google requests or reconnections are needed for
  this display fix.

### Upgrade and use

Update the existing marketplace/plugin to v1.6.4, retaining the same identity
and local connector folder. For desktop loaders requiring the compatibility
package, rebuild it from this release and refresh the existing marketplace
entry. Reload Codex if it is still running v1.6.3. Do not delete private state
or reconnect existing channels. See the [upgrade guide](docs/USAGE.md) and
[desktop compatibility procedure](docs/CHANNEL_MANAGER.md#desktop-compatibility-package).

Open **Plugins → Adovo YouTube MCP → Settings**. Channel rows show their current
saved names, IDs and access, with a fixed Saved status. Add channel retains its
existing Google consent and exact-channel confirmation flow. This release does
not add YouTube channel creation or change scopes, provider hosts, dependencies
or the v1.6.0 connector payload.

### Validation

- All 145 offline Python tests passed, including new-channel, rename, hyphenated
  ID, Unicode-title and authorization-edit rejection regressions.
- The hash-pinned Settings renderer shipped with the tested Codex build
  reproduced the old fallback and rendered correct labels with a stale tool
  inventory. This was an offline renderer check, not desktop automation.
- The installed native MCP returned the expected saved identities and labels.
  The current-window label was confirmed by the user. Saved authorization file
  metadata and the projected channel inventory were preserved; no Google
  consent, token refresh or video write was requested by the display-fix test.

The source ZIP excludes OAuth credentials, tokens, private media, channel data
and operational state. Fresh installations still require private local OAuth
app provisioning. Existing compatible authorizations are reused.

## 1.6.3 — 2026-12-06

Brings saved channel settings and Add channel into the Adovo plugin page in
Codex. This public release includes the native-settings work from the local
v1.6.0–v1.6.2 builds and the simplified v1.6.3 connection view.

### Added since v1.5.3

- Native Settings lists saved channel names, IDs and access levels. These local
  reads do not contact Google or expose tokens. Channel details are read-only.
- Add channel opens one focused view inside Codex. Choose View & Analytics or
  Publish & Manage, review connection details, continue to Google in the system
  browser, then confirm the exact returned channel before saving.
- Existing authorizations are reused. Duplicate/same-or-weaker connections keep
  the existing grant. Explicit read-to-management upgrades require confirmation;
  a conditional save and file lock reject identities changed since preview.
- An offline compatibility builder supports desktop loaders that do not discover
  the portable MCP declaration or expand plugin-root placeholders. It creates
  a new local package with explicit paths, without copying credentials or grants.

### Improved

- Replaces the embedded manager page and nested dialog with one focused add flow.
  The native dialog no longer fetches or repeats the saved channel list.
- Adds roomier spacing, refined system typography, responsive access choices and
  light/dark styling. Fonts and UI assets remain bundled or local.
- Preserves explicit Google consent, access disclosure and exact channel
  confirmation. Saved authorizations and connector runtime require no migration.
- Keeps the optional standalone channel-manager page available.

### Installation and compatibility

Download and extract the source ZIP. Follow [upgrading and usage](docs/USAGE.md)
and the [desktop compatibility procedure](docs/CHANNEL_MANAGER.md#desktop-compatibility-package).
Generated compatibility packages contain local absolute paths and must be built
on the destination Mac; the public source ZIP contains no machine-specific setup.
Keep the same marketplace/plugin identity when updating an existing installation.

The thirteen channel/video tools and their write approvals are retained. Native
settings helpers are app-only. The plugin is v1.6.3; its contained connector
payload remains v1.6.0. Recognized v1.5.2/v1.5.3 runtime upgrades preserve local
configuration, grants, uploads and plans. No new Google scopes, dependencies or
provider destinations are introduced. Fresh installations still need a privately
provisioned Desktop OAuth app. Opening the dialog does not start sign-in.

### Validation

- All 142 offline Python tests passed, plus the fake-host JavaScript flow check.
- The new dialog passed 19 local Chromium layout checks across light/dark themes,
  320/420/600-pixel widths and 200% text, with zero page errors or external requests.
  Fake-host checks cover access, disclosure, preview, save, recovery and keyboard use.
- Installed native settings returned the same saved identities and access levels.
  A local before/after check preserved authorizations, private files, uploads and
  unrelated settings. No Google consent, token refresh or video write was needed.

These checks do not claim a new live Google connection, Google approval or a
public plugin-directory listing. The ZIP excludes credentials, grants, private
media, reports and operational state.

## 1.6.2 — local development build

Fixes loading the native settings adapter on the tested desktop build's local
plugin loader. That loader recognized v1.6.1's skill but reported no MCP servers;
it also did not expand the plugin-root placeholders used for startup.

- Adds an offline `tools/build_local_plugin.py` builder for a new local package
  directory. It emits the full compatibility manifest and an explicit local
  stdio startup command, retaining the source's reviewed file set.
- The generated package is specific to its local path and Python runtime. It
  contains no credentials, grants or uploads and is kept outside this source
  checkout. Point the existing local marketplace entry at that package.
- Setup recognizes the compatibility layout as plugin-managed. Native settings
  read their version from either supported manifest layout. The six connector
  source files and existing authorizations remain unchanged.
- All 142 offline Python tests pass, including builder preservation, source
  integrity and overwrite rejection checks. Native dialog logic also passes its
  fake-host JavaScript check.

See the [desktop compatibility procedure](docs/CHANNEL_MANAGER.md#desktop-compatibility-package).

## 1.6.1 — local development build

Moves channel management into the plugin page in Codex using the documented
`openai/settings` extension. See the [native settings guide](docs/CHANNEL_MANAGER.md).

- Native rows show saved channel names, IDs and access levels. Channel buttons
  show saved details without a Google health check. No editable grant fields
  are exposed; the settings update handler rejects authorization edits.
- Add channel opens an MCP App dialog inside Codex. The dialog reuses access
  selection, explicit Google consent, exact channel confirmation, cancellation,
  duplicate protection and confirmed read-to-management upgrades. Google sign-in
  itself still uses the system browser.
- A local stdio adapter advertises the capability and serves the bundled UI as
  an MCP resource. UI traffic uses the host bridge with no external UI domains.
  The thirteen existing channel/video tools and contained connector are preserved;
  native settings/action tools are marked app-only.
- The connector's six runtime source files, OAuth client, scopes, grants and
  publication state need no changes for this adapter. Standalone browser manager
  use remains an explicit optional command; Setup no longer opens it by default.
- All 139 offline Python tests and a fake-host JavaScript dialog check pass.
  Isolated native stdio checks cover fresh/unconfigured and fake-configured homes,
  preserving all runtime/private bytes. Live Google consent is not claimed.

After a channel is saved, reopen the plugin page to refresh its native rows. This
uses product-specific settings, not the host-managed account-card integration.

## 1.6.0 — local development build

Adds a local channel-manager page, launched by the plugin's Setup skill or
`setup.py manage`. It lists saved channel names, IDs and access levels and offers
Add channel → access choice → system-browser Google consent → exact channel
confirmation. See the [manager guide](docs/CHANNEL_MANAGER.md).

- Reuses existing saved grants. Duplicate/same-or-weaker connections keep the
  existing authorization; read-only to management upgrades require confirmation.
- Conditional saves and a local file lock reject a changed saved identity before
  replacing a grant. Cancel and uncertain results never automatically retry.
- Separates the loopback HTTP UI from credentials and OAuth workers. The UI
  sandbox denies connector reads, outbound networking and child processes.
  API requests require a session capability, exact Host and same-origin POSTs.
- Supports exact reviewed v1.5.3 and v1.5.2 runtime upgrades while retaining
  local configuration, grants, uploads and plans. No new dependencies, Google
  scopes, provider destinations or MCP tools are added.
- All **127 offline tests** pass: 95 connector/publication/update, 16 installer
  and 16 manager tests. They use fake data and do not exercise Google consent.

This is a separate local browser page, not Codex's native account-card UI.
Fresh installs still need a privately provisioned Desktop OAuth app.

## 1.5.3 — 2026-12-06

Fixes the manual fresh-install preparation command documented in v1.5.2.
See [installation and upgrade instructions](docs/USAGE.md).

### Fixed

- `setup.py install --plugin-managed --allow-unconfigured` now forwards the
  explicit flag to its contained installer worker. A fresh runtime can be
  prepared before a Desktop OAuth app is provisioned. Previously the worker
  rejected that documented command even though normal plugin startup worked.
- The installer recognizes the exact reviewed v1.5.2 runtime during upgrade to
  the versioned v1.5.3 server, in both default and existing registered locations.
  Local OAuth configuration, channel grants, pending work and staged uploads are
  retained. Unknown installed source remains rejected.

### Validation

- **111 offline tests passed:** 95 connector/publication/update tests and
  16 installer tests. The new flag-forwarding regression fails against the
  released v1.5.2 helper and passes with the fix.
- The final package passed actual fresh manual preparation and repeated
  installation in an isolated home. The contained server reported version
  1.5.3, exposed all 13 tools and listed zero connected channels before local
  provisioning. Setup did not start sign-in or edit global Codex settings.
- Migration tests use the exact v1.5.2 runtime hashes and fake private fixtures
  to verify preservation of configuration, grants, pending work and uploads in
  both supported installation locations.

### Compatibility and installation

The 13 tools, Google scopes, dependencies and runtime network destinations are
unchanged. The default missing-configuration guard still applies when the
explicit preparation flag is absent. Fresh installations still need a valid
Desktop OAuth app provisioned locally before connecting channels; no credentials
are bundled and no Google consent or API access is claimed by these offline and
isolated checks.

Existing installations can update the plugin and reuse their protected local
configuration and compatible grants. Do not replace the OAuth client or delete
private state. This source publication does not install into the publisher's
connected-channel runtime. The v1.5.2 tag and release assets are retained.

## 1.5.2 — 2026-12-06

This release expands editing of existing YouTube videos beyond titles and
descriptions. It includes the metadata editor and its readback fixes since the
public v1.4.0 source release. See [upgrading and usage](docs/USAGE.md).

### Added

- `prepare_video_update` and `apply_video_update` support 16 metadata fields:
  `title`, `description`, `tags`, `category_id`, `language`, `audio_language`,
  `privacy`, `publish_at`, `license`, `embeddable`, `public_stats_viewable`,
  `made_for_kids`, `paid_promotion`, `synthetic_media`, `localizations` and
  `recording_date`. Owned public, unlisted and private videos can be edited.
- Complete before/after previews for supported metadata, preservation of
  unrequested supported values, and one conditional ETag update containing only
  changed API parts. Fresh ownership and snapshot checks reject stale plans.
- Explicit schedule creation/cancellation for eligible private, never-published
  videos. Scheduled times must be future ISO8601 values with a timezone and are
  checked again before writing. Google enforces the publication-history rule.
- Dedicated reporting of write-only synthetic-media acknowledgment and
  provider-added localization aliases in update receipts.
- Exact-hash installer migration from reviewed older builds, retaining local
  configuration, grants and saved work. Unknown installed source is rejected.

### Fixed

- YouTube's redundant default-language translation can appear in video readback
  without causing a false verification failure. Other translations remain exact;
  an explicit default-language entry must match the approved main text. A
  title-only edit does not add a localization write for a derived alias.
- Unrelated settings edits omit the unreadable synthetic-media flag, preserving
  it. An explicit change requires the exact saved write-response acknowledgment;
  a missing/lost acknowledgment remains uncertain and never triggers a resend.
- Tag validation rejects duplicates, overlong individual tags and single-character
  ASCII/Latin-1 tags that Google silently drops, in addition to the combined
  500-character limit.
- Uploaded-description verification accepts YouTube trimming one final newline;
  other differences remain rejected.
- Legacy title/description plans remain usable. An attempted metadata plan
  retries with reads only; a completed plan returns its saved receipt without
  another API call. Delayed old-state readback can remain in verification.

### Compatibility and limits

The package still exposes **13 tools**, uses Python's standard library on
**macOS with Python 3.11+**, and introduces no new dependencies, Google scopes or
network destinations. Existing compatible Publish & Manage grants do not require
reconnection. Read-only grants still need explicit management consent for edits.

Tags and localization maps replace their entire collections; empty collections
clear them. Nonempty translations require a default language. Languages and
recording date can be set, but clearing them is not supported. Extended statistics
does not control ordinary view counts or ratings. Synthetic-media disclosure is
for realistic altered/synthetic content and cannot be inferred or restored from
a prior video read.

Thumbnail and existing-caption replacement remain available through the separate
asset tools introduced in v1.4.0. No deletion, brand-partner linking, deprecated
location editing, playlist-membership editing through the metadata tool, or
Studio-only/monetization controls are added.

### Validation

- **109 offline tests passed:** 95 connector/publication/update tests and
  14 installer tests, using fake provider responses and local fixtures.
- A synthetic private fixture passed live update, readback and restoration of
  tags, category, both languages, embedding, extended statistics and a French
  translation. Original readable values were restored; privacy stayed private
  and no schedule was added. Repeated completed plans returned saved receipts.
- A restore initially reported a readback mismatch. A fresh read showed the
  original values, and retrying the same attempted plan completed verification
  without another write. The exact cause was not established.
- Schedule execution, privacy transitions, license, audience/disclosure changes
  and recording date were covered offline, not exercised by that live test.
  Live thumbnail/caption replacement was not part of this release test.

This public source export contains no working OAuth app credentials, grants,
private media, channel reports or operational receipts. Fresh installs require
local OAuth app provisioning; configured installations retain their protected
configuration. No Google approval or public plugin-directory listing is claimed.

## 1.4.0 — previous public source release

Added thumbnail replacement and replacement of existing standard caption tracks,
alongside the earlier channel reads, Analytics, upload/publication and
title/description editor. Captions preserve track identity/settings and verify
downloaded cue text/timings. Thumbnail receipts establish API acceptance rather
than image/CDN verification. The source export passed 87 offline tests and
excluded OAuth credentials and private runtime data.
