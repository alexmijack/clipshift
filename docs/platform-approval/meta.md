# Meta for Developers: Instagram posting through the official API

## 0. First decision: appeal the restriction, or make a new app?

**Background.** On 2026-11-16 Meta's Account Integrity team restricted the owner's business account for
"automation that breaks the rules". At that time ClipShift drove Instagram through the API with a
self-made developer app and, separately, offered browser helpers. Since 1.2.50 every automatic call
to Meta is off, and since 1.2.103 the only automatic path left is the official Instagram API behind a
switch that stays off until Meta approves the app.

**Research (Dec 2026, Meta's own docs plus secondary sources):**

* A Meta app is owned by a developer account and, for Advanced Access, by a verified **Business
  portfolio**. Enforcement looks at the account and the assets connected to it, not only at one app.
  A new app under the same restricted developer account or portfolio inherits the risk and can be
  blocked at App Review or at Business Verification.
* Creating new accounts or apps **to get around** an enforcement action is itself against Meta's
  Platform Terms and Community Standards ("circumventing enforcement"). It can turn a temporary
  restriction into a permanent ban of the person, including their private Instagram / Facebook.
* A new app needs a full App Review anyway (screencasts, permission reasons, Business Verification).
  It does not skip any work compared to fixing the old standing.
* The appeal route depends on what was restricted: a business portfolio or ad account ->
  **Meta Business Suite > Account Quality** (business.facebook.com/accountquality) > the restricted
  asset > **Request review**; an Instagram profile -> Instagram app > Settings > **Account Status** >
  Request a review. Appeals have a time window (often stated as 180 days; verify the date shown on
  the Account Quality page).

**Recommendation: appeal first.** Do not create a new app or a new business portfolio while the
restriction stands.

1. Account Quality > restricted asset > Request review, with the appeal text below.
2. If the review restores the account: create the ClipShift app **under that portfolio** (sections 1-6).
3. If the review is refused: wait for the end of any stated restriction period, then appeal once more
   with the 1.2.103 changes (official API only, no browser automation clicks Post). Only if Meta
   confirms the restriction does not cover developer apps should a new app be made; never a new
   identity to avoid the decision.
4. Until then Instagram keeps working for users the safe way: Share opens Instagram's upload page
   filled in and the person presses Share.

**Appeal text (paste into "Request review", max ~1,000 characters):**

> Hello, our business account was restricted on 16 November 2026 for automation. ClipShift is a
> free, open-source desktop app that helps streamers post short clips of their own streams. We have
> since switched off every automatic post to Instagram, and the app makes no calls to Meta's APIs.
> Today it opens Instagram's normal upload page in the user's own browser; if the user added our
> browser helper, the video and caption are filled in. The app never presses Share: the person
> checks the post and shares it themselves. In the future we want to use only the official Instagram
> API after a normal App Review, with clear consent, a public privacy policy
> (https://utkualsir.github.io/sharkyclips-site/privacy.html) and posting only when the user presses
> Share. We are sorry for the earlier setup and ask you to review and lift the restriction so we can
> go through App Review the official way. Thank you.

## 1. Create the app (only after section 0 allows it)

https://developers.facebook.com/apps/ > **Create app**

| Field | Text |
|---|---|
| App name | ClipShift |
| App contact email | the owner's developer email (fill in by hand) |
| Use case | **Manage messaging & content on Instagram** ("Instagram API with Unified Login") |
| Business portfolio | the verified ClipShift / owner portfolio (needed: without it the tab **API setup with Unified login** doesn't appear) |

## 2. App settings > Basic

| Field | Text |
|---|---|
| Display name | ClipShift |
| App domains | utkualsir.github.io |
| Privacy Policy URL | https://utkualsir.github.io/sharkyclips-site/privacy.html |
| Terms of Service URL | https://utkualsir.github.io/sharkyclips-site/terms.html |
| User data deletion | "Data deletion instructions URL": https://utkualsir.github.io/sharkyclips-site/privacy.html#instagram |
| App icon | ClipShift logo, 1024 x 1024 |
| Category | Entertainment (or "Photo and video" if offered) |
| Platform | Website: https://utkualsir.github.io/sharkyclips-site/ |

## 3. Instagram > API setup with Unified login

New Meta apps can't set up "Instagram API with Instagram Login" any more. Since 1.2.114 ClipShift uses the
**Instagram API with Unified Login** (Facebook Login for Business): the person logs in with Instagram **or**
Facebook, picks a business portfolio and the Instagram professional account; no Facebook Page is needed.

Where: **Use cases > Manage messaging & content on Instagram > Customize > API setup with Unified login**.

| Field | Value |
|---|---|
| Meta app ID | 1174552165136738 |
| Configuration ID (`config_id`, not a secret) | 2405857586618657 |
| Access token in the configuration | **System-user access token (SUAT), never expires.** Right for an app whose users each connect their own account, see below |
| Assets in the configuration | Instagram account only (no ad account) |
| Permissions in the configuration | Used: `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`. Forced by Meta, not used: `instagram_manage_messages` |
| Redirect URL | `https://utkualsir.github.io/sharkyclips-site/connect/instagram.html` (the page forwards the code to the app on the user's own computer; see `README.md`) |

* **Why a system-user token and not a "User access token"** (checked in Meta's docs, 2026-12-19): the Unified Login
  gives every app a *Business Integration System User access token*; the App Dashboard calls it "System-user access
  token (SUAT)". It isn't a token of our own portfolio: each person who connects gets a separate one, tied to
  **their** business portfolio and limited to the Instagram account they picked. A "User access token" configuration
  belongs to the person's private Facebook account and is short-lived. Two things follow: everyone who connects needs a
  business portfolio that holds their Instagram account, and to test before approval the tester needs a role on the
  app and full control of that portfolio. Sources, under
  <https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/>:
  `authentication`, `get-started`, `business-onboarding`.
* **The permission list** was corrected on 2026-12-19: ads are out, `instagram_manage_insights` is in. Two real
  sign-ins later that day granted exactly these four plus `public_profile` (`GET /me/permissions`): no comments, no ads.
  The page still shows an optional, empty "Ad Accounts" field; leave it empty.
  `instagram_manage_messages` can't be taken out: Meta's guide names it, with `instagram_basic`, as required. ClipShift
  doesn't use it. What to tell the reviewer: section 4.
* **Facebook Pages (1.2.116).** The same sign-in can also serve a Facebook Page. To switch that on in the configuration:
  add the permissions `pages_show_list`, `pages_read_engagement`, `pages_manage_posts` and the asset **Facebook Pages**
  (the app needs the use case **Manage everything on your Page** for them). Without them nothing breaks: Facebook goes
  the helped way. Source: Meta, "Video API > Reels Publishing API" (Reels up to 90 s through
  `/{page-id}/video_reels`, 30 a day; longer clips go up as a video through `/{page-id}/videos`).
* **Before the approval (1.2.116).** Connect shows in every build that has the Meta keys, without a switch: Meta itself
  lets only people with a role on the app (owner, testers) through. Anybody else sees Meta's refusal; ClipShift then
  says "Waiting for Meta's approval" and shares with help (text copied, video shown, upload page open).
* Deauthorize callback URL and Data deletion request URL: leave empty if the form allows it (no
  server stores anything); otherwise use the privacy page URL above. No webhooks are needed.
* The keys for the CI secret are the **Meta app ID and Meta app secret** (App settings > Basic), not the Instagram
  app ID and secret.
* Add the owner's Instagram professional account as an **Instagram tester** (**Generate access tokens > Add
  account**) and accept the invitation in Instagram on the web (Settings > Website permissions > Apps and websites >
  Tester invites) for the test run (`real-consent.md`: posts made in development mode are real, public Reels).

What the app calls (all on `graph.facebook.com`, uploads on `rupload.facebook.com`):

1. `https://www.facebook.com/dialog/oauth?client_id=...&config_id=...&redirect_uri=...&response_type=code&state=<port>.<random>`
2. `GET /oauth/access_token` with the Meta app ID, the app secret, the redirect URL and the code
3. `GET /me/assigned_instagram_accounts`, then the account's username and picture
4. `POST /{ig-user-id}/media`, the upload, `POST /{ig-user-id}/media_publish`; `GET /{media-id}/insights?metric=views`
5. Disconnect: `DELETE /me/permissions`, then the token and the numbers are deleted on the computer. Proven with a
   real token on 2026-12-19: right after Disconnect Meta refuses it (error 190, "has not authorized application")

## 4. Permission reasons (App Review > "Tell us how you'll use this permission")

**instagram_basic**

> ClipShift is a desktop app that helps streamers share short clips of their own streams. We use
> instagram_basic to show the user which Instagram account they connected (username and
> profile picture, in Settings and on the share screen), so they always know where a clip will be
> posted, and to check that it is a professional account. We also read the link and the like count
> of the Reels posted with ClipShift, and, only when a post ended with an unclear error, the
> caption, time and link of the user's latest posts to make sure a clip is not posted twice. Nothing
> else is read.

**instagram_content_publish**

> When the user presses Share on a clip they made from their own stream recording, ClipShift posts
> that one clip as a Reel to the user's own Instagram professional account, with the caption the
> user sees and can edit on the share screen. We create a media container, upload the video, wait
> until it is processed and publish it, then show the user the link. If the user picked a later time
> on the share screen, the clip is posted at that time. We also read how many posts Instagram still
> allows that day. Nothing is shared until the user presses Share or turns on Autopilot themselves.
> Autopilot is off by default and shares to YouTube only, so nothing is ever posted to Instagram
> without the user pressing Share.

**instagram_manage_insights**

> After a clip is posted, ClipShift shows the user how many views that Reel got, next to the clip
> in the app, so they can see which moments their audience likes. We only read the views of Reels
> the user posted with ClipShift. The numbers stay on the user's computer and are deleted after 30
> days without a refresh and at once when the user disconnects.

Only when the Page permissions are in the configuration:

**pages_show_list**

> If the user also picks a Facebook Page in Meta's sign-in, pages_show_list finds that Page and
> shows its name and picture in Settings, so the user knows where a clip goes.

**pages_read_engagement**

> ClipShift reads the state and the link of the video it posted to the user's Page, and, only
> when a post ended with an unclear error, the Page's latest videos to make sure a clip is not
> posted twice. It reads no comments, messages or followers.

**pages_manage_posts**

> When the user presses Share, ClipShift uploads that clip with the text the user sees and
> publishes it as a Reel on the user's own Facebook Page.

**instagram_manage_messages: not used, not wanted, forced by Meta**

Meta's consent page shows this permission, so the reviewer will see it in the screencast. Say it openly, at the top of
the test instructions (and in this permission's own field, if the form insists on one):

> ClipShift does not use instagram_manage_messages and does not want it. Meta's Unified Login setup
> makes this permission a fixed part of every configuration, so we could not take it out. The app has
> no messaging feature: it never reads, sends or stores Instagram messages, calls no messaging
> endpoint and receives no webhooks. If this permission can be left out of our configuration, please
> remove it, or tell us how. We only ask for Advanced Access to instagram_basic,
> instagram_content_publish and instagram_manage_insights.

* **Ask for Advanced Access only to the three permissions above.** If the form adds messages by itself, remove the
  request there. Never describe a messaging feature and never make a messaging call just to pass the check.
* **Open risk, settle it with Meta before sending the form.** Two of Meta's rules collide here: a submission with a
  permission the app doesn't use "will not be approved" (App Review guide), but to connect people without a role on the
  app, every permission in the configuration needs Advanced Access (Unified Login guide, step 8). Ask Meta's developer
  support: "Our Unified Login configuration 2405857586618657 only publishes Reels. instagram_manage_messages can't be
  removed. Can we go live with Advanced Access to the other three permissions only?"
* If Meta says no: try a configuration under **Facebook Login for Business > Configurations** (system-user token,
  Instagram account, only the three permissions). It may lack the label **Instagram Login Compatible**; then people could log
  in with Facebook only. Not tried yet. A new ID goes into the secret as `"config_id"` or into
  `official.REELS_CONFIG`; nothing else in the code changes.

**Platform / test instructions for the reviewer:**

> ClipShift is a desktop app for Windows. 0) Install ClipShift from
> https://utkualsir.github.io/sharkyclips-site/download.html and start it. 1) Open Settings >
> Accounts and press Connect next to Instagram. Meta's login page opens in your browser: log in with
> the test Instagram professional account or with Facebook (no Facebook Page is needed), choose the
> business portfolio, choose the Instagram professional account and confirm. The browser then shows
> "Instagram is connected". Settings now shows the account's username and profile picture. 2) Import any
> video of your own that is a few minutes long (drop the file on the home screen) and wait until
> clips appear. The built-in sample project is for trying the editor only and cannot be shared. 3)
> Tick one clip and press Share; switch Instagram on; the share screen shows the account it posts
> to; check the caption and press Share. 4) The clip appears as a Reel on the test account; the app
> shows the link and later the views. 5) Settings > Accounts > Disconnect removes the access. The
> screencast shows the same steps.

Before sending the form: put the app's keys into the CI secret (`README.md`, "When a platform approves",
step 1) and release a version, with the switch still off. Without the keys in the installer there is no
Connect button.

## 5. Business Verification and access level

* Meta normally asks for **Business Verification** of the portfolio before giving **Advanced Access**
  to these permissions (needed so accounts other than testers can connect). Prepare: legal name,
  address, a document (tax / registration or a utility bill in the business name), a phone number,
  and the website. If no company exists, Meta allows verification as an individual developer in some
  regions; check the options shown on the verification page.
* Request **Advanced Access** for all three permissions in App Review together with the screencast.
* Switch the app to **Live** mode after approval.

## 6. After approval

Follow "When a platform approves" in `README.md` (secret `reels` entry + `SWITCH["reels"] = True` +
release). Keep posting volume modest at first (ClipShift already spaces Instagram posts, see
`web/igpace.py`), and never re-enable any browser automation that clicks Share.
