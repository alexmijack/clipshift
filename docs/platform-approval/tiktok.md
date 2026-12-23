# TikTok for Developers: ClipShift app and Content Posting API audit

Portal: https://developers.tiktok.com/apps/ (log in with the ClipShift owner account; organisation
"ClipShift" if the portal asks for one).

## 1. Create the app

| Field | Text |
|---|---|
| App name | ClipShift |
| App icon | the ClipShift logo, 1024 x 1024 PNG (from `installer/make_icons.py`) |
| Category | Video & Photo (else: Entertainment) |
| Platform | Desktop (Windows, macOS, Linux) |
| Website URL | https://utkualsir.github.io/sharkyclips-site/ |
| Terms of Service URL | https://utkualsir.github.io/sharkyclips-site/terms.html |
| Privacy Policy URL | https://utkualsir.github.io/sharkyclips-site/privacy.html |

**Description (max 120 characters):**

> Free desktop app that turns your own stream recordings into short clips and posts them to your TikTok.

**Longer description (if a field asks for more):**

> ClipShift is a free, open-source desktop app for streamers. It finds the best moments in the
> user's own stream recording on their own computer, cuts them into vertical short clips with
> captions, and lets the user share a clip to TikTok, YouTube Shorts and Instagram Reels from one
> share screen. Everything runs locally; there is no ClipShift server. TikTok is used only to post
> the clips the user chooses to share and to show which account a clip goes to.

## 2. Products

Add **Login Kit** and **Content Posting API**.

### Login Kit

| Field | Text |
|---|---|
| Platform | Desktop |
| Redirect URI | `http://127.0.0.1:*/api/platforms/tiktok/callback` |

(TikTok's desktop rules: loopback host, a port, wildcard port allowed, `http` allowed, PKCE
required. ClipShift runs its local server on a free port from 8000 upwards, so the wildcard form
is needed. If the portal refuses the path, register `http://127.0.0.1:*/` and tell the developer:
the callback route then has to move to `/`.)

### Content Posting API

* Turn on **Direct Post**.
* Upload method: **FILE_UPLOAD** (the clip is a local file on the user's computer; no URL ownership
  verification needed).

## 3. Scopes and why (copy into the "reason" box of each)

| Scope | Reason |
|---|---|
| `user.info.basic` | To show the user which TikTok account is connected (name and profile picture in Settings) and which account a clip will be posted to (shown on the share screen before posting), as TikTok's posting guidelines require. |
| `video.upload` | TikTok adds video.upload automatically together with the Content Posting API; it can't be removed in the developer portal. ClipShift makes no draft or inbox uploads and doesn't send drafts to the user's TikTok inbox. Sharing uses video.publish: every clip goes out as a Direct Post, only after the user presses Share. The app uses no feature of its own for video.upload; TikTok's status check (/v2/post/publish/status/fetch/), which the app calls after Share to show that the clip is live or why it failed, accepts either of the two permissions. |
| `video.publish` | To read the creator's posting options (creator_info) and to post the short clip the user chose to share directly to their own TikTok account, with the privacy level, interaction and disclosure settings the user picks on the share screen. Nothing is shared until the user presses Share or turns on Autopilot themselves. Autopilot is off by default and shares to YouTube only, so nothing is ever posted to TikTok without the user pressing Share. |

**Not asked for:** `video.list` (taken out on 12 December 2026, ClipShift 1.2.106). The app shows no views or likes
of TikTok posts.

**`video.upload` stays** (checked by the owner in the portal on 12 December 2026): TikTok adds it automatically with
the Content Posting API and the portal offers no way to take it out. `platforms.TIKTOK_SCOPES`, the policy and these
texts name it for that reason, and say openly that ClipShift makes no draft / inbox uploads and shares with
`video.publish` (Direct Post). TikTok's consent screen in the demo video shows all three scopes.

## 4. Sandbox test (before the audit)

1. In the app's **Sandbox**, add the owner's TikTok account as a target user.
2. Put the sandbox keys into `%USERPROFILE%\.sharkyclips\official_apps.json`
   (`{"tiktok": {"client_key": "...", "client_secret": "..."}}`) and start the app with
   `SHARKYCLIPS_OFFICIAL_API=tiktok` (dev only; never a user step).
3. Settings > Accounts > TikTok > **Connect** -> TikTok's page -> **Authorize**.
4. Set the test account to **private** (TikTok's rule for apps before the audit) and share one clip with
   "Only me": other choices are refused until the audit is done.
5. Record this run for the audit: `record_real.py` (see `real-consent.md`).

## 5. Audit form (Content Posting API > "Apply for audit" / "Submit for review")

**Describe your app and how it uses the Content Posting API:**

> ClipShift is a free desktop app for streamers (Windows, macOS, Linux). The user imports their
> own stream recording; the app finds highlights on the user's computer and makes vertical clips.
> When the user opens the share screen for a clip with TikTok switched on, ClipShift reads
> creator_info and shows TikTok's posting questions on that screen, above the Share button: the
> creator's username, nickname and profile picture, "Who can view this video" with no preselected
> value (only the options creator_info returns), checkboxes for comments, duet and stitch (all off
> at first, and disabled when the creator turned them off in TikTok), the commercial content
> disclosure (off at first; "Your brand" / "Branded content" with the matching labels), a preview of
> the clip, the editable caption, and TikTok's Music Usage Confirmation (plus the Branded Content
> Policy for branded content), which the user has to tick. Nothing is sent to TikTok before the user
> presses Share. The app's optional Autopilot is off by default and shares to YouTube only, never to
> TikTok. After Share there are 10 seconds to undo. The clip is uploaded with Direct Post
> (FILE_UPLOAD, chunked). The app says that TikTok can take a few minutes to process the video,
> checks the status with /v2/post/publish/status/fetch/ and shows when the post is live or why it
> failed. The app adds no watermark or promotional text of its own. The user can disconnect at any
> time, which revokes the token and deletes it and the profile picture from the computer. The app reads no
> views, likes or lists of videos from TikTok.

**Expected daily posts / users:** start with "under 1,000 users, about 1-5 posts per user per day".

**Content:** Only content the user created (clips from their own stream recordings). The app does not copy or re-upload other people's TikTok posts, and nothing is posted to TikTok without the user pressing Share.

**Demo video:** see `screencast.md` (TikTok part). Upload as MP4, under the portal's size limit.

## 6. What the audit checks (all built; tick them in the recording)

Checked against TikTok's Content Sharing Guidelines (last updated 30 November 2026) on 11 December 2026.

| TikTok guideline | Where in ClipShift |
|---|---|
| Fresh creator info; show the creator's nickname before posting | share screen, TikTok panel: picture, @username and nickname (`creator_info` is read every time the share screen opens; the picture is our addition, the rule asks for the nickname) |
| Stop when the creator can't post right now | TikTok's message is shown and Share is blocked until TikTok works again or the user switches TikTok off |
| Respect `max_video_post_duration_sec` | too-long clips are left out for TikTok with the reason |
| Title editable | the caption is shown on the share screen and can be edited under "More options" |
| Privacy level chosen by the user, no default, only returned options | TikTok panel, privacy list (problem `privacy_missing` blocks Share) |
| Comment / Duet / Stitch: none checked by default, greyed out when the creator turned them off | TikTok panel (`TIKTOK_DEFAULTS`) |
| Commercial content disclosure, off by default, "Your brand" / "Branded content" and labels | TikTok panel (`disclose`, `brand_organic`, `brand_content`); Share is blocked while it is on with nothing chosen |
| Branded content can't be private | "Only me" is disabled for branded content, with TikTok's sentence |
| Music Usage Confirmation (and Branded Content Policy when branded), before the button | linked consent line with a tick box right above Share |
| Preview of the content | the big clip preview on the share screen |
| Nothing is sent before consent | Share is blocked until the box is ticked; then 10 seconds to undo |
| Tell the user the post may take a few minutes and show the result | note under the result, clip status (Processing -> Shared, link) |
| No watermarks / promotional branding added to user content | ClipShift adds none (the user's own brand kit is optional and off) |

## 7. After approval

Follow "When a platform approves" in `README.md` (secret + `SWITCH["tiktok"] = True` + release).
