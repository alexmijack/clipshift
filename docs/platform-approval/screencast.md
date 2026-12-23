# Screen recording script (TikTok audit and Meta App Review)

Both reviews want a short video of the real app doing exactly what the permissions say, with the
platform's own consent screen. Record at 1920x1080, mouse visible, app language **English**, no music,
no third-party content: use `docs/demo/make_demo.py`'s synthetic stream as a normal import (clips of the
built-in sample project can't be shared). Keep each video 2-4 minutes. Speak or caption each step (captions are fine).

Setup before recording: a fresh Windows user or a fresh settings folder, ClipShift installed from
the website, the dev build with the platform switched on (`SHARKYCLIPS_OFFICIAL_API=tiktok` or
`=reels`, sandbox / tester keys in `official_apps.json`). Log out of TikTok / Instagram in the
browser first, so the login and consent screens are shown.

`record_real.py` does all of this (see `real-consent.md`); the tables below are its storyboard.

## TikTok (Login Kit + Content Posting API)

| # | Show | Caption |
|---|---|---|
| 1 | The ClipShift home screen, then the website's privacy policy and terms (scroll to "TikTok data") | "ClipShift is a free desktop app for streamers. Privacy policy and terms." |
| 2 | Settings > Accounts: TikTok "Not connected", press **Connect** | "The user connects TikTok once." |
| 3 | TikTok's own login and authorisation page with the three scopes, press **Authorize** | "TikTok's consent screen: user.info.basic, video.upload, video.publish." |
| 4 | Back in the app: TikTok "Connected" with the account's name and picture | "user.info.basic: the app shows which account is connected. The token is stored encrypted on this computer." |
| 5 | Open the sample project, pick a clip, press **Share**, keep TikTok on | "The user picks a clip and presses Share." |
| 6 | The TikTok panel on the share screen, above the Share button: picture, username and nickname, "Who can see this video" (empty, then chosen), comment / duet / stitch boxes (all off), commercial content disclosure (turn it on, show the labels, turn it off), the preview, the Music Usage Confirmation line | "TikTok's posting rules: creator info, privacy chosen by the user, interactions, disclosure, music confirmation, preview." |
| 7 | Confirm and Share; the status goes Processing -> Shared with the link | "video.publish: Direct Post with FILE_UPLOAD. video.upload / video.publish: the app checks the status." |
| 8 | Open the link in TikTok: the post on the account (in the sandbox it is "Only me") | "The clip is on the user's TikTok." |
| 9 | Settings > Accounts > TikTok > **Disconnect** | "Disconnect revokes the token and deletes the data on this computer." |

## Instagram (Instagram API with Unified Login)

| # | Show | Caption |
|---|---|---|
| 1 | The ClipShift home screen and the privacy policy's "Instagram data" section (also the data deletion instructions) | "Privacy policy and data deletion instructions." |
| 2 | Settings > Accounts: Instagram "Not connected", press **Connect** | "The user connects Instagram once." |
| 3 | Meta's login page (Instagram or Facebook), the business portfolio, the Instagram account, then the list of permissions: confirm | "instagram_basic, instagram_content_publish, instagram_manage_insights. Meta adds the messages permission by itself; ClipShift doesn't use it." |
| 4 | The short "Connecting Instagram to ClipShift" page, then the app: Instagram "Connected", username and picture | "instagram_basic: the app shows which account is connected." |
| 5 | Pick a clip, press **Share** with Instagram on; the account (username, picture) and the caption show, the caption is editable | "The share screen shows the account; the caption is shown first." |
| 6 | Status Uploading -> Processing -> Shared, with the Reel's link | "instagram_content_publish: container, upload, publish." |
| 7 | Open the link: the Reel on the account | "The Reel is live on the user's professional account." |
| 8 | Later: the views next to the clip | "instagram_manage_insights: views of Reels posted with ClipShift." |
| 9 | Settings > Accounts > Instagram > **Disconnect** | "Disconnect deletes the token and the numbers from this computer." |

## Google (YouTube)

| # | Show | Caption |
|---|---|---|
| 1 | The home screen and the privacy policy's "YouTube data" section | "Privacy policy: YouTube data (YouTube API Services)." |
| 2 | Settings > Accounts: YouTube "Not connected", press **Connect**, the app's note about Google's page | "Connecting is optional; the user presses Connect." |
| 3 | Google's account chooser and consent screen; the address bar shows the client ID | "One scope: youtube." |
| 4 | Back in the app: YouTube "Connected" with the channel's name and picture | "channels.list: the app shows the channel." |
| 5 | Pick a clip, press **Share**: title, text and channel; **More options** > a later time | "With a later time the clip is uploaded as private with that release time." |
| 6 | The upload, then "Goes out ..." | "videos.insert" |
| 7 | The planned clip, **Unschedule** | "The user can change or cancel it (videos.update, videos.delete). The app never touches videos it didn't upload." |
| 8 | Studio > **Channel style**, press the analyse button | "Only after the user starts it: titles, descriptions, tags and views of the user's own videos, read-only." |
| 9 | Settings > Accounts > YouTube > **Disconnect** | "Disconnect revokes the token and deletes the YouTube numbers and the Channel style data." |

## Do not show

* Any developer key, token, the settings folder contents, or the dev switch.
* Other people's content, real viewers' names or chat.
* Any browser helper filling in a page (that path is for users before approval and is not what the
  permission is for).

## The recorded videos (`videos/`, made by `record_demos.py`)

The three MP4s follow the tables above with the real app, the built-in synthetic sample stream and local
fake platform servers (the official TikTok / Instagram switch on, as after approval). Differences from the
tables, so nobody is surprised:

* The platform's login / consent pages are local **stand-ins** showing the real scopes, each with a visible
  "Demo recording" tag. For the reviewers, record them again with the platform's own consent screen
  (`record_real.py`, `real-consent.md`).
* "Open the link in TikTok / Instagram" (TikTok 8, Instagram 7) is not shown: the fake post has no real
  page. The video shows the app's "Shared" line with its **Open post** button instead.
* When the post waits for the app's next publishing round, that idle time is cut out and the caption says
  so.
