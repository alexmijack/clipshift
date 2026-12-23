# ClipShift Tasks

## Current Status (as of 2026-12-18)

### ✅ Completed
- **Rebrand SharkyClips → ClipShift** (7932 replacements across 446 files via `rebrand_smart.py`)
- **Desktop launcher** `C:\Users\HP\Desktop\ClipShift.bat` with `--browser` flag
- **TikTok warm-up command** `python cli.py tiktok-warmup --minutes N [--headless]`
- **TikTok warm-up configurable parameters**: like/comment/save/follow ratios, randomness, watch/scroll/pause ranges
- **Daily render limit enforcement**: Free tier 1 video/day, Pro/owner unlimited (tracked in `daily_renders.json`)
- **Fixed SharkyClipsError → ClipShiftError import** in cli.py
- **Fixed TypeScript errors** in frontend (BrandState.active → active_ids[0])
- **Frontend build successful** (npm run build)
- **Server restarted** on port 8000 to pick up new Python code (version 1.2.113)
- **Installer branding updated**: icons, launcher, .iss file, .bat files, .ps1 scripts
- **README files updated** (12 languages) to use clipshift.png
- **CI workflow updated** to reference ClipShift.exe and clipshift.ico
- **Icon references updated** across codebase
- **User-facing strings updated** in cli.py, updater.py, components.py, phone.py

### 🔄 In Progress / Active
- **Infinite reload issue** - Frontend rebuilt with version 1.2.113, server API shows matching versions and `restart_needed: false`. Need to verify in browser.
- **Schedule clips for tomorrow** - Need to use `/api/library/schedule` API

### ⏳ Blocked
- **Paddle webhook integration** - awaiting API Key + Webhook Secret from NZ friend (Paddle account not yet registered)
- **Windows installer build** - ready to build with `python installer/windows/build_installer.py` (requires Inno Setup ISCC)

---

## Next Steps

### 1. Verify Infinite Reload Fix
The frontend was rebuilt with version 1.2.113 and the server API shows:
- `version: "1.2.113"`
- `disk_version: "1.2.113"`
- `restart_needed: false`

**Action**: Open http://127.0.0.1:8000 in browser and verify no infinite reload.

### 2. Schedule Clips for Tomorrow
Use the scheduling API at `/api/library/schedule`:

```bash
# Get project details first
curl http://127.0.0.1:8000/api/projects/6-60-fps-100-drops-11425895

# Schedule clips for tomorrow (manual mode)
curl -X POST http://127.0.0.1:8000/api/library/schedule \
  -H "Content-Type: application/json" \
  -d '{
    "clips": [
      {"project_id": "6-60-fps-100-drops-11425895", "clip_id": "c01", "publish_at": "2026-12-19T10:00:00+03:00"},
      {"project_id": "6-60-fps-100-drops-11425895", "clip_id": "c02", "publish_at": "2026-12-19T14:00:00+03:00"}
    ],
    "mode": "manual"
  }'
```

**Note**: `publish_at` must be in ISO 8601 format. Use local time (e.g., `+03:00` for Moscow) or UTC (`Z`).

### 3. When Paddle Credentials Arrive
- Connect webhook in `backend/sharkyclips/license.py`
- Test payment flow
- Build Windows installer

---

## Key Files
- `backend/sharkyclips/license.py` - core licensing logic + daily render tracking
- `backend/sharkyclips/web/studio.py` - license API endpoints
- `backend/sharkyclips/web/app.py` - render pipeline with daily limit checks
- `backend/cli.py` - CLI entry point, owner mode init, `cmd_tiktok_warmup`, `cmd_launch`, `cmd_render`
- `backend/sharkyclips/tiktok_browser.py` - TikTok automation, `warmup_account()` function
- `backend/sharkyclips/welcome.py` - license in app_state for frontend
- `C:\Users\HP\Desktop\ClipShift.bat` - desktop launcher (uses `--browser`)
- `landing.html`, `terms.html`, `privacy.html` - marketing pages
- `rebrand_smart.py` - rebrand script (SharkyClips → ClipShift)

---

## Important Context
- User in Russia, cannot use Stripe/Paddle directly; using NZ friend (adult) for Paddle account
- Machine ID and owner email hardcoded in config for developer free Pro access
- Free tier limit is "1 video per day" not watermark — implemented counter/check in license.py + render pipeline
- All code changes are local, not yet committed/pushed
- **TikTok warm-up safety**: only simulates viewing (scroll, watch, like), never posts/comments/saves; stops immediately on CAPTCHA/verification/login wall; uses existing logged-in browser profile
- Settings folder remains `~/.sharkyclips` for backward compatibility (protected in rebrand)

---

## Commands Reference

### TikTok Warm-up
```bash
python cli.py tiktok-warmup --minutes 30 --headless --like-ratio 0.15 --comment-ratio 0.02 --save-ratio 0.05 --follow-ratio 0.01 --randomness 0.3
```

### Launch App (with browser flag for stability)
```bash
python cli.py launch --browser
```

### Schedule Clips (manual mode)
```bash
curl -X POST http://127.0.0.1:8000/api/library/schedule \
  -H "Content-Type: application/json" \
  -d '{"clips": [{"project_id": "PROJECT_ID", "clip_id": "CLIP_ID", "publish_at": "2026-12-19T10:00:00+03:00"}], "mode": "manual"}'
```

### Check Server Status
```bash
curl http://127.0.0.1:8000/api/app
```

### Restart Server (if needed)
```bash
curl -X POST http://127.0.0.1:8000/api/update/restart
```