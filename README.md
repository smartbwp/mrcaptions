# MrCaptions — Free Offline AI Video Editor & CapCut Alternative for Windows

[![Latest Release](https://img.shields.io/github/v/release/smartbwp/mrcaptions?color=20D95B&label=Download%20Latest&style=for-the-badge)](https://github.com/smartbwp/mrcaptions/releases/latest)
[![Platform](https://img.shields.io/badge/Windows-10%20%2F%2011%20(64--bit)-0078D6?style=for-the-badge&logo=windows)](https://github.com/smartbwp/mrcaptions/releases/latest)
[![Price](https://img.shields.io/badge/100%25%20Free-No%20Watermark%20%7C%20Offline-20D95B?style=for-the-badge)](https://github.com/smartbwp/mrcaptions/releases/latest)

Built by **Saeed Bwp** — [youtube.com/@SaeedBwp](https://www.youtube.com/@SaeedBwp)

**MrCaptions** is a fast, free, **100% offline AI video editor and auto-caption studio for Windows** — designed as a lightweight, zero-watermark **CapCut alternative** for YouTubers, Shorts/Reels/TikTok creators, podcasters, and faceless channels. No cloud uploads, no account required, no Pro paywall.

![MrCaptions v1.3.6 — Premium 3D Dark Video Editor & Auto Captions](screenshot-editor.jpg)

---

## Why Creators Switch to MrCaptions (CapCut Alternative)

| Feature | MrCaptions (Free) | CapCut Desktop (Free) |
|---|---|---|
| **Auto Captions (90+ Languages + Urdu/Hindi)** | Unlimited, 100% Offline (Whisper AI) | Limited / Pro Paywall |
| **Kinetic Emoji & Viral Shorts Templates** | Included Free | Pro Only |
| **Auto B-Roll Finder** | 5-Layer Waterfall (Pexels, Pixabay + Free Fallbacks) | Paid Stock |
| **Export Watermark** | **Zero Watermark** | Watermark on Pro Features |
| **Hardware Export (NVENC / QSV / AMF)** | Included Free (Single-Pass FFmpeg) | Limited |
| **Account / Internet Required** | **No** (Works 100% Offline) | Yes |

---

## What's New in v1.3.6

- **Lag-Free Preview Playback & Faster Export Engine:**
  - Heavy per-pixel effects run off the UI thread on a background Qt worker (`_FxPreviewWorker`) with an LRU frame cache, `360p/480p` playback proxy (full HD preserved on pause & export), and late-frame drop guard so audio stays locked in sync.
  - Auto-detects the fastest GPU hardware encoder (`h264_nvenc` → `h264_qsv` → `h264_amf`) via a quick probe, with optimized multi-threaded CPU fallback (`libx264 -preset veryfast -threads 0`) and GPU-accelerated pipelined FX span rendering.
- **Upgraded 5-Layer Auto B-Roll with Auto Timeline Drop:**
  - Keeps **Pexels** and **Pixabay** primary sources, and automatically falls back to **Internet Archive**, **Wikimedia Commons**, and **Web Image Search** (zero API keys required) on a background thread with automatic Ken Burns zoom and timeline drop.
- **Pro Player & Timeline Upgrade:**
  - Viewer Zoom (`25%–200%` + `Ctrl+Wheel`), Preview Quality (`Auto / Full / Half / Quarter`), Safe/Grid/Center Guides, Playback Speed (`0.25x–2x`), Loop, Stop, Prev/Next Cut, Frame-by-Frame Stepping, Save/Copy Frame PNG, Ripple Delete Gap, and pinned effect lane resizing (effects stay in their exact lane when expanded across the full video).
- **Kinetic Emoji & Animated Caption Templates:**
  - Word-by-word highlighting synced to Whisper timestamps, full Unicode emoji library with Pop/Bounce/Zoom/Rotate animations, plus Viral Shorts, MrBeast, Hormozi, Karaoke, Cinematic, Podcast, Gaming, and Urdu Nastaliq / Hindi styles.
- **Audio Spectrum & Effects Studio + YouTube Stickers:**
  - Audio-reactive music visualizers (bars, circular, waveform, bass-reactive), Video Blur, Glitch, Film Grain, Vintage, and a complete YouTube Stickers library with Entrance, Exit & Loop animations.
- **Premium 3D Metallic Graphite UI & Redesigned Export Window:**
  - Consistent vector iconography across all 12 workspaces, slim capsule fish progress bar, smart usage-based sorting (*Most Used / Recently Used / Favorites*), and upgraded 3D Export dialog.

![MrCaptions v1.3.6 — Effects & Audio Spectrum Workspace](screenshot-templates.jpg)

![MrCaptions v1.3.6 — GPU Accelerated Export Dialog](screenshot-export.jpg)

---

## Quick Start (3 Steps)

1. **Download & Install:** Run [`MrCaptions-Setup-1.3.6.exe`](https://github.com/smartbwp/mrcaptions/releases/latest) on Windows 10 or 11 (64-bit).
2. **Import & Auto Caption:** Drag any video or audio file onto the window, open **Captions → Auto Captions**, pick your language (*Urdu, Hindi, English, Arabic, or 90+ others*), and click **Generate Captions**.
3. **Style, Enhance & Export:** Choose a **Kinetic Emoji / Viral Shorts** template, add **Auto B-Roll**, **Effects**, **Transitions**, or **Stickers**, and click **Export** (MP4 + SRT / ASS / VTT / TXT).

---

## Timeline Shortcuts

- `Space` = Play / Pause | `Ctrl+B` = Split | `Ctrl+Shift+B` = Split all unlocked tracks
- `Delete` / `Backspace` = Delete | `Q` / `W` = Ripple delete left / right
- `Alt+G` = Compound clip | `Ctrl+Z` / `Ctrl+Y` = Undo / Redo
- `N` = Snapping | `P` = Main track magnet | `M` = Add marker
- `Ctrl + Mouse Wheel` = Zoom timeline | `Shift + Mouse Wheel` = Horizontal scroll

---

## Offline Whisper Models (`models\`)

`tiny` and `small` come pre-bundled. Larger models download once inside the **Models** tab and work completely offline afterward.

| Model | Size | Best For |
|---|---|---|
| `tiny` | 75 MB | Very old PCs, instant tests |
| `base` | 145 MB | Low-spec laptops |
| `small` | 485 MB | Fast everyday English / Urdu / Hindi |
| `medium` | 1.5 GB | High accuracy Urdu & Hindi |
| `large-v3-turbo` | 1.6 GB | Best speed + accuracy with NVIDIA GPU |
| `large-v3` | 3.1 GB | Maximum accuracy (GPU recommended) |

---

## NVIDIA, Intel & AMD GPU Acceleration

- **Export:** Automatically detects and uses **NVIDIA NVENC**, **Intel Quick Sync (QSV)**, or **AMD AMF**, falling back cleanly to multi-threaded `libx264 -preset veryfast -threads 0`.
- **Whisper AI Captions (CUDA):** If you have an NVIDIA GPU, click **Download GPU pack** in the **Models** tab for 5–10× faster offline transcription.

---

## Urdu & Hindi Support

- Select **Urdu** or **Hindi** in **Spoken Language** to force accurate script output.
- Bundled fonts include **Jameel Noori Nastaleeq**, **Noto Nastaliq Urdu**, **Noto Naskh Arabic**, **Lalezar**, **Baloo 2**, **Noto Sans Devanagari**, and **Hind**.

---

## Build From Source

```powershell
# Run from source
.venv\Scripts\python run.py

# Build portable bundle
powershell -ExecutionPolicy Bypass -File build.ps1

# Build small delta patch zip
powershell -ExecutionPolicy Bypass -File make_patch.ps1 1.3.6
```

---

## Automatic Delta Patch Updates

When online, MrCaptions checks [github.com/smartbwp/mrcaptions](https://github.com/smartbwp/mrcaptions) on startup. Existing users only download the lightweight patch zip (`MrCaptions-Patch-x.y.z.zip`) — keeping all models, GPU packs, settings, and projects intact.

## Privacy & Anonymous Usage Stats

MrCaptions works fully offline. When online it sends anonymous usage stats to help fix crashes: a random install ID,
app version, Windows version, CPU/RAM/GPU, the website the app was downloaded from (only the site name, such as
github.com), country and city (looked up by PostHog from the connection, no exact location), which features are used,
and error reports. It never sends your videos, captions, script text, files or name. Turn it off any time in
**About > Send anonymous usage stats**.

## License

MrCaptions is free software, released under the **GNU General Public License v3.0** ([LICENSE](LICENSE)).
Copyright (c) 2026 Saeed Bwp (https://www.youtube.com/@SaeedBwp).

You may use, study, share and change it. Anyone who shares MrCaptions or a modified version, free or paid,
must share it under the same GPL-3.0 license, with its full source code, and keep the copyright notices.
That keeps MrCaptions and every copy of it open and free for everyone.

**Name and logo:** the GPL covers the code only. The name **MrCaptions** and its logo belong to Saeed Bwp
and are not licensed under the GPL. A modified version shared by someone else must use its own name and logo,
so people can tell it apart from the official MrCaptions.

## Contributing

Pull Requests with new features, bug fixes, theme upgrades and issue fixes are welcome on
[github.com/smartbwp/mrcaptions](https://github.com/smartbwp/mrcaptions). See [CONTRIBUTING.md](CONTRIBUTING.md) to get started.

## Third-Party Licences

Fonts: SIL Open Font License (`licenses\`). FFmpeg: GPL build from gyan.dev. Qt for Python (PySide6): LGPL-3.0. faster-whisper and CTranslate2: MIT. Whisper models: MIT (OpenAI) converted by Systran / Mobius Labs. Libra-TTS and MODNet: Apache-2.0. Sound effects: CC0 (`licenses\SFX-CC0-CREDITS.md`). All of these can be shared together with GPL-3.0 software.
