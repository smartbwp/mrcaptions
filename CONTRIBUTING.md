# Contributing to MrCaptions

Thank you for your interest in contributing to **MrCaptions** by **Saeed Bwp**!
This repository is **source-available** so developers and creators can help make MrCaptions even better directly on GitHub.

---

## What You CAN Contribute

We welcome Pull Requests and Issues for:
- **New Features** (editing tools, transitions, effects, AI workflows, export improvements)
- **Bug Fixes & Issue Fixes** (playback, timeline, rendering, crash fixes)
- **Theme & UI Upgrades** (styling, layout polish, responsiveness, accessibility)
- **Performance Optimizations** (faster preview, lower RAM/CPU usage, GPU acceleration)
- **Translations & Documentation**

---

## Strict Rules (Must Read Before Contributing)

1. **Brand Protection (Non-Negotiable):**
   - **Name (`MrCaptions`), Logo, Branding, Credits, and `About Us`** are the exclusive property of **Saeed Bwp**.
   - **DO NOT** modify, remove, hide, or replace the app name, logo, branding, YouTube links, or About Us section in any Pull Request or fork.
2. **GitHub-Only Contribution Policy (No External Redistribution):**
   - Forking is permitted **only on GitHub** to develop and submit Pull Requests back to [`smartbwp/mrcaptions`](https://github.com/smartbwp/mrcaptions).
   - **Cloning, rebranding, or redistributing** MrCaptions (source code or compiled builds) on any other website, store, or platform without written permission from **Saeed Bwp** is **strictly prohibited and illegal**.
3. **License Agreement:**
   - All contributions are subject to the [LICENSE](LICENSE) file in this repository.

---

## Local Development Setup

```powershell
# 1. Clone your fork of https://github.com/smartbwp/mrcaptions
git clone https://github.com/<your-username>/mrcaptions.git
cd mrcaptions

# 2. Create a Python virtual environment (Python 3.11+)
python -m venv .venv
.venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run MrCaptions from source
python run.py
```

---

## Pull Request Checklist

- Keep changes focused and clean (one feature or bug fix per PR).
- Verify there are no syntax errors or regressions in preview playback and export.
- Do **not** commit API keys, `.env`, `settings.json`, `stock_keys.json`, or large media/build folders.
- Confirm that **MrCaptions** name, logo, branding, and About Us remain completely untouched.
- Open your Pull Request against the `main` branch of `smartbwp/mrcaptions` with a clear description of what you changed and why.
