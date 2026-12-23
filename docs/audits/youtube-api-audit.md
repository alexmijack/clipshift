# YouTube API Services audit and quota extension (ClipShift)

Where: the **YouTube API Services - Audit and Quota Extension Form**
(https://support.google.com/youtube/contact/yt_api_form). Updated for ClipShift 1.2.105;
nothing has been submitted. Google changes the form now and then; map these answers to the
current fields. Submit **after** the OAuth verification (or together with it): the reviewer
looks at the same consent screen and site.

**Why:** all users of the built-in sign-in share the project's daily upload quota. (Uploads of unaudited
projects are no longer forced to private since 2 November 2026, see `backend/sharkyclips/youtube.py`.)

## Form answers

| Question | Answer |
|---|---|
| Organization / developer | `<your full name>`, individual developer, open-source project |
| Contact email | `<your email>` |
| API client / product name | ClipShift |
| Google Cloud project number | `<number: Cloud Console → Dashboard → Project info>` |
| Project ID | `sharkyclips` |
| Website | https://utkualsir.github.io/sharkyclips-site/ |
| Source code | https://github.com/utkualsir/sharkyclips (public, MIT) |
| Privacy policy | https://utkualsir.github.io/sharkyclips-site/privacy.html |
| Terms of use | https://utkualsir.github.io/sharkyclips-site/terms.html |
| Platform | Installed desktop app (Windows, macOS); local web UI on 127.0.0.1; optional phone page on the same Wi-Fi (PIN protected) |
| Monetization | None. Free, no ads, no paid tier |
| Users | Streamers and video creators uploading their own clips to their own channel |
| Expected users | `<number>` active users in the next 6 months (be honest; a modest start is fine) |

**Describe how your API client uses the YouTube API Services**

> ClipShift turns the user's own stream recordings into short vertical clips on the user's
> computer. With the YouTube API the user uploads those clips (and, if they want, the full recording) to
> their own channel, schedules them (private + publishAt), changes or cancels scheduled clips, adds them to
> a playlist, and sees their views and likes. If the user starts "Channel style", the app also reads the
> titles, descriptions, tags, view counts, length, category, publish date and visibility of all videos on
> the user's own channel (read-only, refreshed weekly) to suggest titles in the user's own style. Nothing is
> shared until the user presses Share or turns on Autopilot themselves (off by default). The app never
> changes videos it didn't upload and never reads other channels, comments or subscribers.

**APIs and methods**

- YouTube Data API v3: `videos.insert` (resumable), `videos.update`, `videos.delete` (only own
  scheduled clips), `videos.list` (own video IDs, up to 50 per call; for Channel style
  all videos of the own channel), `playlistItems.list` (own uploads list, for Channel style), `thumbnails.set`, `channels.list` (`mine=true`), `playlists.list` / `playlists.insert`
  (`mine=true`), `playlistItems.insert`, optional `liveBroadcasts.list` (`mine=true`) +
  `liveChatMessages.list` (own live stream, read-only, off by default).

**Authentication**

> OAuth 2.0 authorization code flow with PKCE and a loopback redirect, one scope: `youtube`. Tokens are stored encrypted on the user's computer only.

**Is API data shown to anyone other than the authenticated user?**

> No. It is shown only in the user's own local app.

**Do you store API data? For how long? How is it deleted?**

> Only on the user's computer: video IDs of the user's own ClipShift uploads, the latest views / likes /
> privacy of those videos, and, if the user started Channel style, the details of their own channel's videos
> listed above and the analysis made from them. While YouTube is connected and the app runs, the numbers are
> refreshed every few hours and Channel style once a week. Anything not refreshed for 30 days is deleted
> automatically (`backend/sharkyclips/ytdata.py`). Disconnect revokes the token and deletes all of it at
> once; if Google ends the sign-in and the user doesn't reconnect, it is deleted after 7 days. The developer
> stores nothing.

**Do you aggregate data across users / combine with other data?**

> No. There is no central server; each installation only sees its own user's data. Locally the
> app combines the user's own clip numbers with its own analysis of the user's own clips (to
> calibrate the clip score). Nothing is shared or sold, nothing is used for advertising.

**Quota requested**

> `<number>` video uploads per day. Each clip is one `videos.insert`; a thumbnail, a playlist entry and a
> later change are one write each; statistics are one read per 50 videos. The app counts locally, says so when
> the day's uploads are used up, waits for the daily reset, and lets heavy uploaders use their own Google
> project (Settings > Advanced). We'll ask for more with real usage numbers.

**Branding / ToS display**

> The word "YouTube" appears as plain text only; no YouTube logo, no embedded player. Next to
> the Connect button the app links the YouTube Terms of Service, the Google Privacy Policy and
> the ClipShift privacy policy, and says that ClipShift uses YouTube API Services.

**Screencast / documentation:** the same unlisted demo video as for the OAuth verification
([google.md](../platform-approval/google.md)).

## Policy points a reviewer checks (and where ClipShift stands)

| Policy | Status |
|---|---|
| Refresh or delete stored API data within 30 days | Done in 1.2.38 (`ytdata.purge`, daily) |
| Delete authorized data when access is revoked | Done (Disconnect; revoked sign-in after 7 days; since 1.2.105 also everything Channel style made) |
| Link YouTube ToS + Google Privacy Policy before sign-in | Done (Settings → YouTube, publish dialog) |
| Privacy policy names the data, scopes, storage, deletion | Done (site, section 4, updated 11 Dec 2026 with Channel style) |
| Don't misrepresent uploads as YouTube's | Done (no logos, plain text) |
| Synthetic / AI voice disclosure on uploads | Done since 1.2.19 (`containsSyntheticMedia` + description line when a dub voice is used) |
| Users can disconnect in the app | Done (Settings → Accounts / YouTube) |
