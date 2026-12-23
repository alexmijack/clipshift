# Test voices for "Say clip it" (1.2.96)

Short synthetic speech clips (16 kHz mono FLAC) for `test_voiceclip.py`. Made with Piper text-to-speech
voices whose training data is CC0 (en_US-joe, tr_TR-fettah, tr_TR-fahrettin, pl_PL-darkman, pl_PL-gosia),
so no real person's recording is in here.

- `pos_*`: the phrase is said ("clip it", "klip al", "zrób klipa"), alone or at the end of a sentence.
- `neg_*`: words that sound close ("flip it", "click it", "clip art", "kitap al", "kilit al", "klima al",
  "zrób kawę", ...) and normal game talk: none of these may make a marker.

Game sound (shots, explosions, music) is made inside the test from noise and tones, never stored.
