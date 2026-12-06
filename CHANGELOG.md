# Changelog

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
