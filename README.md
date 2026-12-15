# tv-live-subs

Live translated subtitles over any Android TV app (target: Xiaomi Mi Box, Android 11).
Audio is captured on-device (MediaProjection + AudioPlaybackCapture), sent to a cloud
STT/translation service and rendered in an opaque bottom overlay.

## Status

Stage 3: audio level meter prototype (capture + dBFS bar in the overlay) to find out which
TV apps allow playback capture.

## Build & install

`local.properties` (git-ignored) needs `sdk.dir=...`. Another device/emulator may be attached,
so always pass `-s`:

```sh
export DEV=192.168.1.49:5555
./gradlew :app:assembleDebug
adb -s $DEV install -r app/build/outputs/apk/debug/app-debug.apk
adb -s $DEV shell appops set dev.tvlivesubs SYSTEM_ALERT_WINDOW allow
adb -s $DEV shell pm grant dev.tvlivesubs android.permission.RECORD_AUDIO
adb -s $DEV logcat -s LevelMeter
```

Launching the app toggles capture (start → MediaProjection consent dialog; run again → stop).

## Server (Mac, `server/`)

Streaming STT + translation over WebSocket. Needs `brew install whisper-cpp ffmpeg uv`.

```sh
cd server
cp .env.example .env            # optional: GEMINI_API_KEY for --translator gemini
uv sync --extra local           # mlx-lm for the local translator (Apple Silicon)
uv run tvsubs-server --preload auto he
```

- **STT:** whisper.cpp (`whisper-server`, Metal). Hebrew uses the ivrit-ai fine-tune; other languages the stock
  large-v3-turbo. The source language is detected per segment by a small stock model (`--languages` limits it).
- **Translation (`--translator auto`):** local Gemma 4 E4B via mlx-lm if downloaded, else Gemini if a key is set,
  else NLLB. `--local-model` picks a bigger one (12B 9 GB, 26B-A4B 22 GB: better by ~0.05-0.1 on a blind test,
  but they don't keep up with live speech next to Whisper on a 34 GB Mac).
- **Glossary:** `glossary.txt` (`[lang]` sections, `source = target`). Terms are also learned from the stream and kept
  in `learned_terms.tsv` (git-ignored); they reach the prompts after being seen twice. Edit or promote them by hand.
- `--record DIR` saves each session's audio for offline replay: `uv run python test_client.py rec.wav --src auto --dst ru`.

### Comparing with Soniox (cloud STT + translation)

Same recording through the local server and through Soniox real-time (`SONIOX_API_KEY` in `.env`; the glossary is
sent as session context so both sides get the same terms), then side by side:

```sh
uv run python test_client.py rec.wav --src he --dst ru --out rec.local.jsonl
uv run python soniox_client.py rec.wav --src he --dst ru --out rec.soniox.jsonl
uv run python compare.py rec.local.jsonl rec.soniox.jsonl --source [--ref rec.ref.txt]
```

`--ref` is a hand-checked Hebrew transcript of the recording; with it `compare.py` reports the source WER of each run.
Soniox lines also carry a lag (arrival time minus the end of the speech in the audio). `--speed 2` replays faster.

### Where the models live

Everything is a re-downloadable cache, nothing is bundled in the repo:

| What | Where | Size |
|---|---|---|
| Whisper (ggml): ivrit-ai Hebrew, small (language ID), large-v3-turbo (other languages) | `~/.cache/tvsubs/` (`TVSUBS_CACHE`) | ~3.7 GB |
| Local translator (Gemma 4 via mlx-lm), NLLB fallback | `~/.cache/huggingface/hub/` (`HF_HOME` / `HF_HUB_CACHE`) | 7.5 GB for E4B, 0.6 GB NLLB |

To keep them elsewhere (e.g. an external SSD) set `HF_HOME` and `TVSUBS_CACHE` before starting the server.
`~/.cache` is **included** in Time Machine backups by default: `tmutil addexclusion -p ~/.cache/huggingface ~/.cache/tvsubs`.
Unused models can be removed with `huggingface-cli delete-cache` or by deleting the folders above.

### Band placement

The translation band sits over the app's own captions, per app (`Placements.kt`, fractions of the screen height;
the foreground app comes from the accessibility service). Tune live without rebuilding:

```sh
adb -s $DEV shell am start -n dev.tvlivesubs/.MainActivity --ef band_bottom 0.205 --ef band_height 0.185
```
