# Channel settings inside Codex

Open **Plugins → Adovo YouTube MCP → Settings** in Codex. Native rows list saved
channel names, IDs and access levels. Click a channel's button for saved details.
These reads do not contact Google. A saved grant can still be expired or revoked;
this list is not a live health check.

Version 1.6.3 uses the documented `openai/settings` extension over the local stdio
MCP. Add channel opens a single MCP App view for access choice and confirmation;
the saved channel list stays on the plugin page. The adapter
reuses local grants; it does not migrate them to Codex's separate host-managed
account store. See OpenAI's [extension guide](https://developers.openai.com/plugins/build/extensions).
After an update, close and reopen the plugin page. If the host still uses older
metadata, reload Codex and confirm that the installed plugin is v1.6.3. This
adapter requires no reconnection of existing compatible authorizations.

## Add a channel

1. Select **Add channel** and choose **View & Analytics** or **Publish & Manage**.
   Read-only access is selected by default. Management access includes Google's
   broader edit/delete permission; connecting does not authorize a publication.
2. Review **Connection & privacy details**, then select **Continue with Google**.
   Google opens in the system browser. Choose the Google account and YouTube
   channel or Brand Account and complete consent there.
3. Close Google's callback tab and return to the channel dialog in Codex.
   Review the exact name, channel ID and access, then select **Save channel**.
   For a read-only channel selected for management, the action is **Upgrade access**.
4. Repeat **Add channel** for another channel/account. Close the dialog to return
   to the plugin page. Reopen the plugin page to refresh its native rows. A running
   connector discovers saved channels without restarting.

Only one connection can be pending at a time. **Cancel** stops that pending
attempt and keeps existing local grants. Selecting an already connected channel
with the same or weaker access cancels the redundant save. An explicit access
upgrade checks the saved identity again at save time. If the result is uncertain,
refresh the list and inspect it before starting another attempt; the manager
does not repeat a save. Cancelling local setup does not revoke consent at Google.

Existing compatible authorizations need no reconnection. This version does not
provide removal, revocation or forced reconnection controls. Reopen the plugin
page to see changes saved through another setup session. The optional standalone
manager also provides **Refresh list**.

## Installation and direct use

Use macOS and an existing Python 3.11+ runtime. There are no new dependencies.
Fresh installations still need a valid Desktop OAuth app provisioned privately;
the source package contains no working credentials. Without it the native dialog
explains that provisioning is needed and disables Continue with Google. See the
[fresh-install instructions](../README.md#install-from-this-source-checkout).

After reviewing the source, use plan/install from the repository root if needed:

```sh
python3 -I -B plugins/adovo-youtube-mcp/skills/youtube-connect/scripts/setup.py plan
python3 -I -B plugins/adovo-youtube-mcp/skills/youtube-connect/scripts/setup.py install --plugin-managed --allow-unconfigured
```

Install only when the plan reports missing or older recognized source. The
installer accepts exact reviewed v1.5.2/v1.5.3 runtimes and preserves the OAuth
client, grants, uploads and plans. Do not erase private state to fix an unknown
source mismatch. Use the execution containment required by your environment;
the helper's installer, local reads and OAuth workers already use native macOS
sandboxes and fail closed if those cannot start.

## Desktop compatibility package

The tested desktop build 26.1023.50603 (bundled CLI 0.165.0-alpha.1.2) recognizes
the portable package's skill but does not discover its bundled local MCP. Its
compatibility loader accepts a full `.codex-plugin/plugin.json` manifest and
explicit startup paths. Build that local form from the reviewed source:

```sh
python3 -I -B tools/build_local_plugin.py --output ../adovo-youtube-native-local
```

The output must be a new directory, with an existing parent. Keep it at that
path: the generated MCP configuration references its setup helper and the current
Python executable by absolute path. In the existing local marketplace catalog,
change this plugin's `source.path` to that new package directory, relative to the
marketplace root. Keep the same plugin name and marketplace name, then refresh
or reinstall the entry and reload the host if needed. Do not install a duplicate
marketplace/plugin to refresh it.

This builder writes only the new package. It does not install a runtime, change
Codex configuration, read grants or start Google consent. The generated package
contains local paths and is intended for that Mac; distribute the credential-free
source and build a new package locally on another Mac.

## Local data and session boundaries

Native settings expose no editable authorization properties. Their read tool
returns native channel rows and an Add channel action. In v1.6.4 each row gets
its name directly from that response, so newly added or renamed channels do not
depend on a cached tool title. The Saved status has only one allowed value;
echoing it performs no write, and other changes are rejected. Saved access is
not a live Google health check. The dialog communicates
only with the MCP Apps host bridge, with no external UI domains, HTTP requests
or browser session storage. Opening it starts no Google consent. A local stdio
supervisor validates fixed UI operations and delegates to existing contained
helpers; it does not perform Google HTTP calls or read token values itself.

Version 1.7.0 adds reviewed branding operations to the contained connector.
The Settings and connection flow retain their existing boundaries. Channel names, IDs and saved
access levels are displayed locally; access and refresh tokens never reach the
dialog. There are no remote assets, analytics or downloads. Tokens remain
owner-only local plaintext in the existing connector; permissions do not encrypt them.

Only an explicit **Continue with Google** opens `accounts.google.com`. OAuth
credentials/codes/tokens go to `oauth2.googleapis.com`; channel identity requests
and access tokens go to `www.googleapis.com`. Uploads, edits and Analytics remain
separate operations with their existing authorization requirements.

## Optional standalone browser manager

Explicit `setup.py manage --plugin-managed` still opens the earlier loopback
manager in a system-browser tab. Setup no longer opens that page by default.
Its separate HTTP worker cannot read the connector, fork or make outbound
connections. A session capability, exact Host and same-origin POST checks protect
its API. Close manager stops it; idle sessions expire after one hour. Closing
only its browser tab does not immediately stop its supervisor.

## Verification scope

Native settings and its MCP App were checked through actual stdio startup in
isolated homes. The shipped desktop app-server preserved the settings capability
and app-only tools. Its inspected discovery/binding/layout code accepted the
resulting fake metadata. The JavaScript bridge and dialog flow passed a fake-host
DOM check. The user confirmed native settings and the dialog on the plugin page
with v1.6.2. The simplified v1.6.3 view was also rendered with a fake MCP host in
local Chromium at 320, 420 and 600 pixels, in light/dark themes and with 200% text.
Those checks use no real Google consent or live channel changes.
