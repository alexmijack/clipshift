# Recording the videos with the real consent screens

The videos in `videos/` show tagged stand-ins in place of the platforms' consent pages. Reviewers want the real
page. `record_real.py` records the same storyboard with the real one; the result goes to `videos/real/`.

> **Türkçe özet:** Uygulama kayıtlarını (TikTok, Meta) ve formları Claude in Chrome ile yapmak daha kolay. Video
> kaydını ise bu betik yapar: Claude in Chrome düzgün video kaydedemez. Senden yalnızca iki şey istenir: test
> hesabına giriş yapmak (kayda girmez) ve izin sayfasında **Authorize / Allow** düğmesine basmak.

## Who does what

| Step | Who |
|---|---|
| Make the platform app, sandbox / tester settings, fill in the forms | Claude in Chrome, with the texts of this folder |
| Copy the app keys into the settings folder (never into a chat or the repo) | the owner |
| `record_real.py check`, `login`, `record`, `go` | Claude Code |
| Type the password / the code, press **Authorize / Allow** | the owner only |
| The rest of the video: connect, share, result, disconnect, cutting | `record_real.py` |

## 1. Before the recording

Use a **test account** for all three, with English as its language. Not the account of the ClipShift you use every
day: the video ends with **Disconnect**, and Google then ends every ClipShift sign-in of that account (you would
have to press Connect again in your own app).

**Google** (can be recorded now: the app and its client exist)
* Google Cloud Console > Google Auth Platform > Audience: in "Testing", add the test account under *Test users*; in
  "In production" nothing is needed. Google shows "Google hasn't verified this app" first: that is expected before
  the verification, *Advanced > Go to ClipShift* goes on.
* The test account needs a YouTube channel. The client is read from `google_client.json` in the settings folder.

**TikTok** (needs the developer app first: `tiktok.md`, steps 1-4)
* Add the test account as a *target user* of the Sandbox and set that account to **private** (TikTok's rule before
  the audit). Put the sandbox keys into `official_apps.json` in the settings folder.

**Instagram** (only after Meta has answered the appeal: `meta.md`, step 0; don't make a new app to get around it)
* App in *Development* mode, the test account (professional) added as *Instagram tester*, invitation accepted in
  Instagram. Put the **Meta** app ID and Meta app secret (App settings > Basic) into the same `official_apps.json`.

`official_apps.json`:
`{"tiktok": {"client_key": "...", "client_secret": "..."}, "reels": {"app_id": "...", "app_secret": "..."}}`

## 2. Recording (about 10 minutes each)

```
.venv/Scripts/python docs/platform-approval/record_real.py check google
.venv/Scripts/python docs/platform-approval/record_real.py login google     # the owner signs in, closes the window
.venv/Scripts/python docs/platform-approval/record_real.py record google
.venv/Scripts/python docs/platform-approval/record_real.py go               # when the consent page is on the screen
.venv/Scripts/python docs/platform-approval/record_real.py clean            # at the very end: removes the sign-ins
```

1. `login`: a separate browser window opens. The owner signs in and closes it. Nothing is filmed.
2. `record`: the app's scenes run by themselves. Then the platform's page opens in that separate window and the
   script waits. If it asks for a password again, the owner types it now: still nothing is filmed.
3. When the consent page shows, the owner says so and **doesn't press Allow yet**. `go` starts filming that one
   window (other windows never get into the picture).
4. The owner reads the page for a few seconds and presses **Authorize / Allow**. Filming stops by itself, the window
   closes, and the rest of the video is made.

The consent page has to be answered within 10 minutes after it opened; otherwise start `record` again.

## 3. What really gets posted

| Platform | On the test account | Afterwards |
|---|---|---|
| Google | one **private** video with a release time on the next day | the video itself shows how it is cancelled: it is deleted |
| TikTok | one post with "Only me" | delete it in TikTok if you like |
| Instagram | one **public** Reel, also in Development mode | delete it in Instagram |

The test sign-in is disconnected at the end, also after an error, and the throwaway folder with the token is deleted.

## 4. What can't be shown before the approval

* Before TikTok's audit every post is "Only me": the video shows the post on the test account, not a public one.
* A fresh Reel has 0 views. `instagram_manage_insights` is shown with that number.

## When only the owner's own account works (Google's 100-user cap)

`record google --own-account --keep-connected --file sharkyclips-google-demo-real.mp4`: the owner signs in with `login`
first, the film starts by itself at the account chooser (no `go`), and the video shows the Disconnect button without
pressing it, so the SharkyClips the owner uses every day stays signed in. Such a video shows the owner's email address:
it stays on the owner's computer (`.gitignore`) and is only handed in at Google. Cut it before that: an uncut take can
show other apps of the account.

To get the full permission page instead of "already has some access", the owner first removes SharkyClips under Google
Account > Third-party apps, and connects the everyday app again afterwards.

## Trying it without any platform

`record_real.py record tiktok --dry-run --out <folder>` runs everything, also the filming, against the local
stand-ins.
