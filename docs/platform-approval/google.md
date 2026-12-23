# Google OAuth verification: ClipShift and the YouTube scope

Where: Google Cloud Console > the ClipShift project > **Google Auth Platform** (OAuth consent screen)
> **Branding** / **Data access** / **Verification center**. The demo video is
`videos/sharkyclips-google-demo.mp4` (see "Demo video" below).

## App facts (Branding)

| Field | Text |
|---|---|
| App name | ClipShift |
| User support email | FILL_BY_HAND (the owner's support address) |
| App logo | the ClipShift logo, 120 x 120 PNG (from `installer/make_icons.py`) |
| Application home page | https://utkualsir.github.io/sharkyclips-site/ |
| Privacy policy link | https://utkualsir.github.io/sharkyclips-site/privacy.html |
| Terms of service link | https://utkualsir.github.io/sharkyclips-site/terms.html |
| Authorized domain | utkualsir.github.io |
| OAuth client type | Desktop app (loopback redirect `http://127.0.0.1:<port>/`, PKCE) |

The privacy policy's section **"4. YouTube data"** (`privacy.html#youtube`) says what is read, why, where it is
stored (only on the user's computer) and how to remove access. The home page links to it.

## Scope asked for

Only one: `https://www.googleapis.com/auth/youtube` (sensitive scope, "Manage your YouTube account").
ClipShift asks for nothing else (no YouTube Analytics scope since 1.2.81, no Gmail, Drive or contacts).

## Scope justification (the "How will the scopes be used?" field)

> ClipShift is a free, open-source desktop app for streamers (Windows, macOS, Linux). The user
> imports their own stream recording; the app finds the best moments on the user's computer and
> makes short vertical clips. Connecting YouTube is optional. When the user presses Share on a clip,
> ClipShift uploads that clip to the user's own YouTube channel with the title, description and
> tags the user sees and can edit there: public right away, or private until the release time the
> user picked.
>
> We need the youtube scope because the features around those uploads need more than youtube.upload:
> (1) scheduled publishing: the clip is uploaded as private with a release time, and the user can
> later change that time or the title (videos.update) or cancel it (videos.delete); (2) adding the
> clip to a playlist the user picks (playlists.list, playlistItems.insert) and setting its thumbnail
> (thumbnails.set); (3) showing which channel is connected (channels.list: name and picture) and how
> the uploaded clips are doing (videos.list: views, likes and privacy status); (4) "Channel style",
> only after the user starts it: reading the titles, descriptions, tags, view counts, length,
> category, publish date and visibility of the videos on the user's own channel, including videos
> that were not uploaded with ClipShift (channels.list, playlistItems.list, videos.list,
> read-only, refreshed weekly), so the titles the app suggests sound like the creator; (5) only if
> the user turns it on: reading the chat of the user's own live stream (liveBroadcasts.list,
> liveChatMessages.list, read-only), so the streamer and their moderators can type "!clip" to mark a
> moment. The user can also upload the full recording next to its clips, after a confirm screen.
> youtube.upload cannot change or delete a video, add it to a playlist or read its numbers, and
> youtube.readonly cannot upload, so youtube is the narrowest single scope that covers these
> features.
>
> ClipShift does not read video comments, subscribers, watch history or other people's channels,
> and it only changes videos that were uploaded with it. Nothing is shared until the user presses
> Share or turns on Autopilot themselves; Autopilot is off by default and, once on, uploads new
> clips to the user's own YouTube channel. The app deletes a video only when the user cancels a
> scheduled clip or ticks "also delete the posts" while deleting a clip. All data stays on the
> user's computer: the token is stored encrypted there, the app talks straight to googleapis.com,
> and there is no ClipShift server. Disconnect in Settings > Accounts revokes the token and
> deletes the numbers and the Channel style data at once; data that was not refreshed for 30 days is
> deleted too. The user can also remove the app in their Google Account at any time.

Short version (if a field is limited to about 1,000 characters):

> ClipShift is a free desktop app that turns a streamer's own recordings into short clips and
> uploads them to the user's own YouTube channel. Nothing is shared until the user presses Share or
> turns on Autopilot themselves (off by default). Besides uploading (videos.insert), the user can
> schedule a clip and change or cancel it (videos.update, videos.delete), add it to a playlist, set
> its thumbnail, see the connected channel (channels.list) and the views of clips uploaded with
> ClipShift (videos.list). Optional, started by the user, read-only: titles, descriptions, tags
> and views of their own channel's videos, so suggested titles match their style; and their own live
> chat for "!clip" markers. youtube.upload can't do the edits or reads, and youtube.readonly can't
> upload. Data stays on the user's computer and is deleted on Disconnect; there is no ClipShift
> server.

## API calls, by feature (for the reviewer's questions)

| Feature (user action) | YouTube Data API calls |
|---|---|
| Connect (show which channel) | `channels.list` (mine): name, id, picture |
| Share a clip now | `videos.insert` (resumable), `thumbnails.set`, optional `playlistItems.insert` |
| Share later (scheduled) | `videos.insert` with `status.publishAt`; later `videos.update` (new time / title) |
| Cancel a scheduled clip, or delete a clip with "also delete the posts" ticked | `videos.delete` of those videos, only on the user's click |
| Upload the full recording (after the confirm screen) | `videos.insert` (private + `publishAt`), `thumbnails.set`; later `videos.update` links it from its clips |
| Autopilot, or "Publish automatically" for one of the user's channels (both off until the user turns them on) | the same calls as "Share a clip now", for new clips |
| See results of the clips | `videos.list` (statistics, status, snippet) of the video ids uploaded with ClipShift, read only |
| Channel style (titles that sound like the creator) | `channels.list` (mine) -> uploads playlist -> `playlistItems.list` -> `videos.list` (snippet, contentDetails, statistics, status) of the user's own channel, read only; only after the user starts it, then weekly; deleted after 30 days without a refresh and on Disconnect, with everything made from it |
| Pick a playlist | `playlists.list` (mine), `playlists.insert` only when the user types a new name |
| "!clip" from live chat (off by default) | `liveBroadcasts.list` (mine, active), `liveChatMessages.list` (read only) |
| Disconnect | token revoke at `oauth2.googleapis.com/revoke`, the local token is deleted |

## Limited use statement

> ClipShift' use and transfer of information received from Google APIs adheres to the Google API
> Services User Data Policy, including the Limited Use requirements. Data is used only to provide the
> features the user sees in the app, is stored only on the user's own computer, is never sold, never
> used for ads, never transferred to anyone, and never read by people (there is no ClipShift server).

## Demo video (the "YouTube video link" field)

Google wants an **unlisted YouTube link**, not a file. Upload `videos/sharkyclips-google-demo.mp4` to the
ClipShift YouTube channel as **Unlisted** and paste the link. The video shows, in English:

1. the app and its privacy policy ("YouTube data"),
2. Settings > Accounts > YouTube **Connect**, the note the app shows before Google's page,
3. Google's account chooser and **consent screen** with the one scope, and the app name,
4. back in the app: YouTube **Connected**,
5. a clip, **Share** with YouTube on, the upload finishing,
6. the uploaded clips list,
7. **Disconnect** (token revoked).

How it was made: `record_demos.py` (this folder) runs the real app on a throwaway settings folder with
the built-in synthetic sample stream, against a local fake Google server. Google's own screens are local
stand-ins showing the real scope and carry a "Demo recording" tag.

**Send the version with Google's real consent screen:** `record_real.py google` (see `real-consent.md`)
records the same video with the real sign-in, with the browser's address bar visible (Google wants to read
the client ID there). The stand-in video is only a fallback for showing the flow.

## Where the policy says it

The privacy policy (`privacy.html#youtube`, table and "Channel style in detail") lists what Channel style reads,
also from videos that were not uploaded with ClipShift, why, where it is kept and when it is deleted
(1.2.105, in 12 languages). `test_approval_texts.py` fails when the scopes in the policy, in these texts and in
the app are not the same.

## After approval

* `google_client.json` / the installer's built-in client: set `"verification": "verified"` (the app then
  stops warning about Google's screen and the 100-user limit; `youtube.shared_info`).
* README FAQ: drop the warning-screen / 100-people sentences in all 12 languages.
