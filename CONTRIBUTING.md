# Contributing to MrCaptions

Thank you for your interest in contributing to **MrCaptions** by **Saeed Bwp**!
MrCaptions is free software under the **GNU General Public License v3.0**, so developers and creators can help make it even better.

---

## What You CAN Contribute

We welcome Pull Requests and Issues for:
- **New Features** (editing tools, transitions, effects, AI workflows, export improvements)
- **Bug Fixes & Issue Fixes** (playback, timeline, rendering, crash fixes)
- **Theme & UI Upgrades** (styling, layout polish, responsiveness, accessibility)
- **Performance Optimizations** (faster preview, lower RAM/CPU usage, GPU acceleration)
- **Translations & Documentation**

---

## Before You Contribute

1. **License:** MrCaptions is licensed under the [GNU GPL v3.0](LICENSE). By sending a Pull Request you agree
   that your contribution is released under the same license.
2. **Name and logo:** the name **MrCaptions** and its logo belong to **Saeed Bwp** and are not covered by the GPL.
   Please keep the app name, logo, credits, YouTube links and About section as they are in your Pull Requests.
   If you share your own modified version, give it a different name and logo.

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
- Keep the **MrCaptions** name, logo, credits and About section as they are.
- Open your Pull Request against the `main` branch of `smartbwp/mrcaptions` with a clear description of what you changed and why.
