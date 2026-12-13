# MrCaptions (offline auto captions & video editor)

Built by **Saeed Bwp** - [youtube.com/@SaeedBwp](https://www.youtube.com/@SaeedBwp)

Free, offline auto captions and multi-track video editor with a CapCut-style workspace. No internet, no account, no Pro watermark.

![MrCaptions v1.2.0 Editor](screenshot-editor.jpg)

## What's New in v1.2.0
- **Redesigned Pro Timeline:** Electric-cyan playhead & toolbar, multi-timeline tabs (`+` / rename / pin), `V1/V2` video & `A1/A2` audio track headers, snapping (`N`), magnet (`P`), markers (`M`), keyframes (`Alt+K`), and `Ctrl + Mouse Wheel` zoom anchored to cursor.
- **Multi-Select & Compound Clips:** Drag marquee selection on the timeline to move multiple clips together, or nest them into **Compound Clips** (`Alt+G`) and uncompound anytime.
- **Smart Caption Templates Library:** Categorized templates (*Viral Shorts, Cinematic, Documentary, Gaming, Meme, Podcast*), live search, style filter, and optional synchronized sound effects (`Pop`, `Whoosh`, `Impact`, `Typewriter`, `Glitch`, `Boing`).
- **AI Auto Fix (Any Language):** One-click spelling/grammar cleanup for Urdu, Hindi, English, Arabic, and more using your own Gemini or Grok API key.
- **Fast Export & 3-Level Compression:** Hardware-accelerated (`NVENC`, `QSV`, `AMF`) or `x264` export with **Extreme (lossless-look) / Normal / Low** H.265 compression, plus long-path & large-graph (`WinError 206`) protection.
- **Voiceover & Offline Voice Matching:** Built-in Libra-TTS (16 languages including Urdu & Hindi) + offline 10-band pitch/timbre voice matching.
- **Tiny ~10 MB Delta Patch Updates:** Existing users only download small patch zips (`MrCaptions-Patch-x.y.z.zip`) instead of re-downloading the full 700+ MB installer.

![MrCaptions v1.2.0 Templates](screenshot-templates.jpg)

## Start
Double-click `MrCaptions.exe` (or run the installer `MrCaptions-Setup-1.2.0.exe`).
Needs Windows 10 or 11 (64-bit). Any CPU works; an NVIDIA card makes captions 5-10x faster.

## Make captions (3 steps)
1. **Import** a video or audio file (or drag it onto the window).
2. **Captions -> Auto captions**: pick the spoken language (Urdu, Hindi, English or 90+ more, or Auto detect), pick a model, press **Generate captions**.
3. Pick a style under **Templates** (word highlight, karaoke, glow, boxes, one word at a time, Urdu Jameel Noori / Nastaliq, Hindi), then **Export**: MP4 with captions burned in, plus SRT / ASS / VTT / TXT.

## Timeline Shortcuts
- `Space` = Play / Pause | `Ctrl+B` = Split | `Ctrl+Shift+B` = Split all unlocked tracks
- `Delete` / `Backspace` = Delete | `Q` / `W` = Ripple delete left / right
- `Alt+G` = Compound clip | `Ctrl+Z` / `Ctrl+Y` = Undo / Redo
- `N` = Snapping | `P` = Main track magnet | `M` = Add marker
- `Ctrl + Mouse Wheel` = Zoom timeline | `Shift + Mouse Wheel` = Horizontal scroll

## Models (folder `models\`)
`tiny` and `small` come pre-bundled. Other models download once in the **Models** tab; after that everything works offline.

| model | size | good for |
|---|---|---|
| tiny | 75 MB | very old PCs, quick tests |
| base | 145 MB | old PCs |
| small | 485 MB | good everyday choice |
| medium | 1.5 GB | better Urdu / Hindi |
| large-v3-turbo | 1.6 GB | best speed + quality with an NVIDIA card |
| large-v3 | 3.1 GB | best quality (slow without a GPU) |

## NVIDIA GPU
If the app says "GPU pack is missing", press **Download GPU pack** in the **Models** tab (official NVIDIA cuBLAS + cuDNN files, saved in `gpu\`). Without it the app uses the CPU. Video export uses NVENC on NVIDIA cards and x264 everywhere else.

## Urdu and Hindi
- Pick **Urdu** or **Hindi** in "Spoken language" to force the right script.
- Urdu fonts: Jameel Noori Nastaleeq (default), Noto Nastaliq Urdu, Noto Naskh Arabic, Lalezar. Hindi fonts: Baloo 2, Noto Sans Devanagari, Hind.
- Burned-in MP4 renders Nastaliq cleanly; `.ass` subtitles use Naskh so external players (VLC/mpv) render them properly.

## Build from source
- Portable app: `powershell -ExecutionPolicy Bypass -File build.ps1`
- Delta patch (~10 MB): `powershell -ExecutionPolicy Bypass -File make_patch.ps1 1.2.0`
- Run from source: `.venv\Scripts\python run.py`

## Updates
When online, MrCaptions checks [github.com/smartbwp/mrcaptions](https://github.com/smartbwp/mrcaptions) on startup. When an update or mini-patch is available, it downloads only the small patch zip (~10 MB), updates the app files, and restarts automatically while keeping your models, GPU pack, settings, and projects.

## Licences
Fonts: SIL Open Font License (see `licenses\`). FFmpeg: GPL build from gyan.dev. Whisper models: MIT (OpenAI) converted by Systran / Mobius Labs. Libra-TTS: Apache-2.0.
