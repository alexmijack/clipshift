# Google verification (YouTube uploads)

> **Türkçe özet:** Amaç, ClipShift'in Google OAuth uygulamasını doğrulatıp 100 kullanıcı sınırını
> kaldırmak. Hazır olanlar: `utkualsir.github.io` alan adı için Search Console doğrulama dosyası
> yayında (https://utkualsir.github.io/google182e06ea924d62bd.html), site ve gizlilik politikası
> Google/YouTube kurallarına göre güncellendi, 120x120 logo `docs/logo-120.png`. Senin yapacakların:
> (1) Search Console'da `https://utkualsir.github.io/` için "HTML dosyası" yöntemiyle **Doğrula**'ya
> bas, (2) aşağıdaki "Branding" alanlarını Google Cloud Console'a kopyala, (3) tek kapsamı (scope)
> ekleyip gerekçe metnini yapıştır, (4) demo videosunu senaryoya göre kaydedip YouTube'a
> **liste dışı** yükle ve bağlantısını forma ekle, (5) **Doğrulamaya gönder**. Uygulama 1.2.81'den beri tek kapsam
> istiyor: `youtube` (sadece yükleme değil; gizlilik politikası buna göre doğru yazıldı).
> `yt-analytics.readonly` kanca (hook) testiyle birlikte kaldırıldı. Kapsam "hassas", "kısıtlı" değil, bu yüzden ücretli güvenlik denetimi
> (CASA) gerekmez.

Everything below is ready to paste into **Google Cloud Console → Google Auth Platform**. Nothing
has been submitted yet. ClipShift' own form texts (Google, TikTok, Instagram) are in
[docs/platform-approval/](platform-approval/README.md).

## 1. Domain proof (Search Console)

- Property: **URL prefix** `https://utkualsir.github.io/` (domain properties need DNS, which
  GitHub Pages does not give you).
- Method: **HTML file**. The file is live:
  https://utkualsir.github.io/google182e06ea924d62bd.html (returns
  `google-site-verification: google182e06ea924d62bd.html`, HTTP 200).
- It is served by the public repo
  [utkualsir/utkualsir.github.io](https://github.com/utkualsir/utkualsir.github.io) (your GitHub
  Pages user site). Its `index.html` redirects to the ClipShift site. **Do not delete that file
  or repo**: Google re-checks it from time to time.
- `github.io` is on the Public Suffix List, so `utkualsir.github.io` counts as your own domain and
  can be an authorized domain. The ClipShift site at `/sharkyclips-site/` is under that domain.

## 2. Branding (OAuth consent screen)

| Field | Value |
|---|---|
| App name | `ClipShift` (exactly as the app and the site show it) |
| User support email | Pick your own Google account's address from the dropdown (or a Google Group you own). Google only offers addresses you control. Users see it on the consent screen. |
| App logo | `docs/logo-120.png` (120x120 PNG, made by `python installer/make_icons.py --google`). Optional: a logo adds a brand check and can make the review slower. |
| Application home page | `https://utkualsir.github.io/sharkyclips-site/` |
| Application privacy policy link | `https://utkualsir.github.io/sharkyclips-site/privacy.html` |
| Application terms of service link | `https://utkualsir.github.io/sharkyclips-site/terms.html` |
| Authorized domains | `utkualsir.github.io` |
| Developer contact information | Your own email address (Google uses it to send review messages; it is not shown to users). |

What the site already covers (checked 11 Dec 2026):

- The homepage describes ClipShift, has a "How ClipShift uses YouTube" section with its
  scope, and links to the privacy policy and the terms (top menu, footer and the YouTube section).
- The privacy policy explains what Google/YouTube data is used and why (a table for the scope),
  that it is stored **locally on the user's computer only** (encrypted token, no server), how long
  it is kept, how to revoke access (Disconnect in the app, plus links to
  https://myaccount.google.com/permissions and
  https://security.google.com/settings/security/permissions), and links to the
  [YouTube Terms of Service](https://www.youtube.com/t/terms), the
  [Google Privacy Policy](https://policies.google.com/privacy) and the Google API Services User
  Data Policy (Limited Use).
- All three pages load without a login (HTTP 200).

## 3. Scopes (Data access)

The app requests exactly one scope (`SCOPES` in `backend/sharkyclips/youtube.py`). Add exactly this,
nothing else (1.2.81 dropped `yt-analytics.readonly` together with the hook test that used it):

| Scope | Type | Shown to the user as |
|---|---|---|
| `https://www.googleapis.com/auth/youtube` | Sensitive | Manage your YouTube account |

The scope is not restricted, so no CASA security assessment is needed.

### Justification: `https://www.googleapis.com/auth/youtube`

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

### How the sign-in works (if the reviewer asks)

- OAuth 2.0 authorization code flow with **PKCE (S256)**, `access_type=offline`,
  `prompt=select_account consent`, client type **Desktop app**.
- Redirect: a one-time loopback listener on `http://127.0.0.1:<random port>/`, closed right after
  Google redirects back (or after 10 minutes / Cancel).
- The token is stored encrypted on the user's computer only (Windows DPAPI / macOS Keychain).
  **Disconnect** revokes it at `https://oauth2.googleapis.com/revoke` and deletes it, together with
  every number the app read from YouTube and everything Channel style made from your channel.

## 4. Demo video (2-3 minutes, English UI, English captions)

Record the screen at 1080p with the app in English. Upload to YouTube as **Unlisted** and paste the
link into the form. Burn in the captions below (or upload them as an English subtitle track). Use
a test channel. Before recording, disconnect YouTube in the app and remove ClipShift from
https://myaccount.google.com/permissions so the full consent screen appears.

| Time | What to show | Caption |
|---|---|---|
| 0:00-0:15 | ClipShift home screen, then a project with finished clips. | "This is ClipShift, a free desktop app that turns stream recordings into short clips. It runs on the user's own computer." |
| 0:15-0:30 | The privacy policy on the website, section "YouTube data", then Settings > Accounts. | "YouTube is optional. The privacy policy says what is read, why and when it is deleted." |
| 0:30-0:40 | Click **Connect YouTube** (in the dialog, **Connect with Google**). The system browser opens. | "The user clicks Connect YouTube. Google's sign-in opens in the browser." |
| 0:40-0:55 | **Zoom into the browser URL bar** and hold for 3 seconds so `client_id=...apps.googleusercontent.com` can be read. | "The URL shows the OAuth client ID of the project under review." |
| 0:55-1:20 | Pick the account. Show the consent screen: the app name **ClipShift** at the top and the one permission ("Manage your YouTube account"), then click **Continue / Allow**. | "The consent screen shows the app name ClipShift and the one permission it asks for: Manage your YouTube account." |
| 1:20-1:30 | The browser tab says it is connected. Back in the app, the channel name and picture appear. | "Connected. The app shows which channel it will upload to." |
| 1:30-2:00 | Pick a clip, press **Share** with YouTube on, show the title and the account, open **More options**, pick a later time and press **Schedule**. | "The user shares one clip to their own channel. With a later time it is uploaded as private with that release time." |
| 2:00-2:20 | The planned clip, then **Unschedule**. | "The user can change or cancel a planned clip. The app only changes or deletes videos it uploaded itself." |
| 2:20-2:40 | Studio > **Channel style** > analyse. | "Only after the user starts it: titles, descriptions, tags and view counts of their own channel's videos, read-only, kept on this computer." |
| 2:40-2:55 | Settings > Accounts > YouTube > **Disconnect** > confirm. Then open https://myaccount.google.com/permissions and show ClipShift is gone. | "Disconnect revokes the token and deletes the YouTube numbers and the Channel style data. Access can also be removed on the Google account page." |
| 2:55-3:00 | Homepage with the privacy policy link. | "All data stays on the user's computer. Privacy policy: utkualsir.github.io/sharkyclips-site/privacy.html" |

## 5. After approval

- Set `verification` to `verified` in the shipped `google_client.json` (kept out of the repo, see
  `docs/SECURITY_AUDIT.md`) and release an app update, so Settings stops showing the 100-user note.
- OAuth verification removes the 100-user cap and the "Google hasn't verified this app" screen. More daily
  uploads need the separate
  [YouTube API Services audit / quota form](https://support.google.com/youtube/contact/yt_api_form);
  the answers are in [docs/audits/](audits/README.md).

## Decision log (26 Nov 2026, unattended session)

- **Created the public repo `utkualsir/utkualsir.github.io`** as asked (GitHub Pages user site,
  branch `main`, root). It holds only the Search Console file, a redirect `index.html` and
  `.nojekyll`. Commits use the GitHub no-reply address. The main `sharkyclips` repo's visibility
  was not touched.
- **Privacy policy says what the code really does, not "upload only".** The app requests
  `youtube` (until 1.2.81 also `yt-analytics.readonly`), and also schedules, edits, cancels, reads stats of its
  own uploads and (opt-in) reads the user's own live chat. Writing "upload only" would not match
  the scopes, and Google rejects policies that don't match. So the new summary box says uploading
  is the main use and lists the rest. Existing policy text was kept.
- **Privacy policy additions:** an "In short" box (data used, stored locally, how to revoke, YouTube
  Terms and Google Privacy Policy links), the Google security settings link
  (security.google.com/settings/security/permissions, named by the YouTube API Developer
  Policies) next to the account permissions link, and a "Last updated" date.
- **Fixed one wrong sentence:** the policy said the site's fonts come from Google Fonts; since
  1.2.65 they are served from the site itself.
- **Homepage:** the YouTube section now also links to the YouTube Terms of Service, the Google
  Privacy Policy and the terms of use.
- **Logo:** regenerated with `installer/make_icons.py --google`; only `docs/logo-120.png`
  changed.
- **Support email:** not written into this file because the repo is public. Pick it from the
  dropdown in the console.
- **Another session's work was left alone:** a 1.2.66 session had uncommitted app changes and its
  own "under construction" flag in this working tree. This session committed only its own docs
  files and did not touch that flag. No app code changed, so no version bump.
