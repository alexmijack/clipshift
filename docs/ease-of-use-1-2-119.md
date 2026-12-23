# Ease of use check (1.2.119)

Two people open SharkyClips for the first time: a 55-year-old woman who teaches knitting (photos -> video) and a
young player (recording -> clips). Every screen was walked through with one list: one clear main action, letters of
16 px or more, AA contrast, no technical words, an empty screen says what to do, an error says what to do, undo,
advanced things hidden, no needless question before the first success.

| Screen | Problem | Weight | What was done |
|---|---|---|---|
| All screens | 12-13 px letters, 30-36 px buttons (9-45 kinds of small text per screen) | high | Easy mode: 16 px and 48 px or more everywhere (`big.css`) |
| First start | 4-5 steps of questions and a tour before anything is made | high | One question (bigger letters?), then two big cards |
| Settings | No way to make everything bigger | high | Easy mode is the first card |
| Error messages | English, technical, no way out | high | 29 situations in plain words: what happened, what to do, 12 languages (`plainerror.ts`); the original goes into the report |
| Whole app (Turkish) | "sen" and "siz" mixed | high | "siz" everywhere, also on the website and in the README |
| Promises (README, website) | TikTok / Instagram / Facebook were described differently | high | One true sentence in 12 languages |
| Home | The two ways (video, photos) were not equally easy to see | medium | Two cards until the first choice |
| Accounts | Asked before there was anything to share | medium | Asked at the first share, for that platform only |
| Share result | After connecting an account you had to start again | medium | It goes on by itself |
| Library, history, share (empty) | No next step; "Reconnect YouTube" shown to people who never connected | medium | Picture, what to do, big button; no numbers before the first share |
| Slideshow lesson | 60 photos in one video; words on some steps only | medium | The best 20 are chosen (the others can come back); words on every step or on none |
| Slideshow signs | Small words on a phone | medium | 54 px or more, bold, with a shadow, inside the safe area |
| Settings > Advanced, phone width | A long streamer name made the page wider than the screen | medium | Wraps |
| Project board | Many chips and small ticks | medium | Bigger in Easy mode; the order stays the same |
| Quick pick | The gesture hints are only words | low | Left as it is |

Proof: `backend/tests/e2e/first_start_check.py` (both people, then 17 screens x 3 sizes with Easy mode on). With Easy
mode off the 17 screens were compared pixel by pixel with 1.2.118: the same, except the new cards in Settings and the
frames of playing videos.
