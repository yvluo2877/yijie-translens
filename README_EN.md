# TransLens v3.21

[中文](README.md) | [English](README_EN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D4.svg)]()
[![Version](https://img.shields.io/badge/Version-3.21-2ea44f.svg)](CHANGELOG.md)

> Real-time screen translation tool · for games / videos / web pages

Automatically captures on-screen text → OCR recognition → translation → overlay display at original position. Supports three translation modes (fullscreen / application window / region), integrates AI translation engine, and provides rich performance and UI customization options.

v3.0 introduces the **Golden Engine** (DXGI acceleration + incremental OCR + multi-scale recognition + temporal-spatial filtering + SQLite cache), dramatically improving translation speed and accuracy.

Since v3.20, AI translation cache in Page and Workshop modes uses a **3-minute rolling window**: cleared immediately when you press Clear or quit the app, and expired entries are swept every 3 minutes. Visual-novel cache is kept long-term. Repeated text still hits the cache with zero latency, so you save quota without pasting stale translations onto new screens.

## Features

### Three Translation Modes

| Mode | Scenario | Description |
|------|----------|-------------|
| **Fullscreen** | Web pages, desktop apps | Captures the entire screen, recognizes and translates all visible text |
| **Application** | Games, fullscreen apps | Selects a target window and translates only its content |
| **Region** | Video subtitles, specific areas | Drags to select a screen region; supports re-selection |

### Translation Purpose

Beyond *where* to translate, you pick *how* — the two rhythms are quite different:

| Purpose | Trigger | Good for |
|---------|---------|----------|
| **Visual Novel · Live** | Re-translates whenever the screen changes | Story-driven games, visual novels |
| **Page · On-click** | One tap on the floating ball = one capture + one translation | Web pages, store pages, MOD descriptions — no constant CPU use |
| **Workshop** | Ticking it binds the Steam window and switches purpose to Workshop | Browsing the Workshop with translation plus MOD analysis |

### Workshop MOD Analysis (v3.0 New)

Paste a Steam Workshop link; the app calls Steam's official public API for real data, then hands it to AI for interpretation — **the AI does not guess, and comments are not scraped.**

Six sections: one-line summary, type & dependencies, safety, popularity & maintenance, usage tips, verdict. Seven link formats are recognized, and the link is read from the clipboard automatically when it's there.

### MOD Risk Warnings (v3.0 New)

A standalone panel on the right side scores risk from measurable signals, optionally re-checked by AI:

- Abnormal **comments-to-subscriptions ratio** (a classic sign of review/subscription farming)
- **Whether the comment section is closed** (often a bad sign)
- Whether comments are clustered in time and suspiciously similar
- Outputs a 0-100 score plus Safe / Caution / High-risk, with the reasons listed

Expanded by default so results show up immediately; can be disabled in settings.

### Translation Reading Page (v3.0 New)

A standalone page on the left that merges and de-duplicates translated batches into one readable list:

- **Collapsible** — collapses to a 52px strip with a single arrow, out of the way
- **One-click clear** — the「清空」button on the title row clears everything and resets de-duplication
- **Click-through by default** — overlays never block your game input; right-click the floating ball to make it interactive
- **Adjustable** — font size 9-16, width 360-900, solid or translucent background
- **API counter** — the title shows "N segments · M API calls", reset on every on-click translation

### Golden Engine (v3.0 New)

DXGI Desktop Duplication capture + dirty-rectangle incremental OCR + multi-scale recognition + temporal-spatial filtering + SQLite cache. Compared to the legacy solution (mss + RapidOCR), per-frame processing time drops from 7.3s to under 1.5s.

| Feature | Description |
|---------|-------------|
| **DXGI High-Speed Capture** | Windows 10 1903+ native API, hot path 0.1-6ms (mss: 25-40ms) |
| **Dirty-Rectangle Incremental OCR** | OCR only on changed screen regions, skip static content |
| **Multi-Scale Recognition** | Fullscreen low-res fast detection → text region high-res recognition, balancing speed and small-font accuracy |
| **Temporal-Spatial Filtering** | Consecutive N frames confirm text stability, filtering single-frame recognition noise |
| **SQLite Translation Cache** | 80%+ hit rate for repeated content, zero latency |
| **Legacy Compatibility** | One-click switch back to mss compatibility mode in settings |

> Golden Engine requires Windows 10 1903+ and the `dxcam` library. Automatically falls back to compatibility mode when unavailable.

### Multiple Translation Engines

- **AI Translation** (recommended): Supports OpenAI-compatible APIs (OpenAI / Doubao / third-party relays), batch translation, high accuracy
- **Baidu Translate**: Requires API key
- **Youdao Translate**: Requires API key, fast in China
- **DeepL**: Requires API key
- **MyMemory Free**: No configuration needed, ready to use

### Performance

- **OCR Acceleration**: Based on RapidOCR + ONNX Runtime, tunable parameters (detection threshold, resolution, confidence)
- **Model Warmup**: Preloads the OCR model at startup to avoid cold-start latency
- **Frame Change Detection**: Re-translates only when the screen changes (MAD algorithm, resists cursor-blink noise)
- **Dynamic Loop Interval**: Adjusts capture frequency based on processing speed
- **Translation Cache**: Avoids duplicate API requests for identical content

### Translation Quality

- **Paragraph Merging Algorithm**: Two-stage strategy (horizontal partition + vertical merge) that consolidates scattered text lines into complete paragraphs before translation
- **Text Compatibility Check**: Determines whether adjacent lines belong to the same paragraph based on language script types
- **URL / Code Filtering**: Automatically filters URLs, file paths, and code symbols
- **Overlap Detection**: Translation overlays auto-offset to prevent text stacking

### UI & Controls

- **Floating ball**: tap to translate once, drag to reposition, right-click for a menu (back to settings / stop / toggle click-through / toggle solid background / bring to front / expand-collapse)
- **Left edge arrows**: one each for the reading page and the risk panel, labelled underneath so you can tell them apart
- **One-click quit**: the power button next to "Start" stops translation, saves settings, removes the tray icon and ends the process — nothing left running
- **Match Original Font Size**: Translation result adapts to the original font size (enabled by default)
- **Adjustable Overlay Style**: Background opacity, font scale, border radius, padding, and spacing are all customizable
- **Bilingual Interface**: 中文 / English one-click switching
- **System Tray**: Minimize to tray for quick start/stop
- **Glossary**: define game-specific terms (operators, weapons, skills) so names stay consistent
- **One-Click Initialize**: First-run wizard + re-initialization anytime

## Quick Start

> This repository ships **source code only** — there is no prebuilt exe. Follow the steps below to run it; to hand it to someone else, build it yourself (see Development → Build Executable).

### Run from Source

```bash
# 1. Clone the repository
git clone https://github.com/yvluo2877/yijie-translens.git
cd yijie-translens

# 2. Create a virtual environment (recommended, dependencies are not small)
python -m venv .venv
.venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run
python -m shiyi
```

> Requirements: Python 3.8+, Windows. After setup you can also just double-click `启动.bat`.

### Packaging for Others

> **⚠️ Antivirus false positives**
>
> The exe has no code signature. PyInstaller builds are frequently flagged by antivirus software and Windows SmartScreen as an "unknown publisher" or a "virus". This is **normal for unsigned exes**, not an actual infection.
>
> - Ask the recipient to check it on VirusTotal, or to read the source and build it themselves;
> - **Do not send the zip through WeChat / QQ.** Those apps tag files with a "downloaded from the internet" mark (Zone.Identifier), which makes SmartScreen far more aggressive. A cloud drive or GitHub Releases works much better.

## Usage Guide

### First Launch

On first run, an initialization wizard appears:

1. Select interface language (中文 / English)
2. Choose default translation provider
3. Choose translation preset (Performance / Balanced / Accurate)

The application automatically restarts after completion. Click the "Initialize" button in settings to re-configure anytime.

### Basic Workflow

1. On launch, the "TransLens" title and a settings gear button appear in the top-left corner
2. Click the gear to open Settings, select a translation engine on the "Translation Source" tab and configure keys
3. On the "Performance" tab, choose the capture engine (DXGI High-Speed / mss Compatible) and translation preset
4. Return to the home page and choose a translation mode (Fullscreen / Application / Region) and purpose (Live / On-click)
5. Click the mode card to start; translation results overlay in real time at the original text position
6. Collapse arrows appear on the left edge (reading page / risk panel) — click one to expand that panel
7. To finish: "Stop" ends the task but keeps the reading page; the power button on the right is a full quit

### Shortcuts

| Shortcut | Function |
|----------|----------|
| `F6` | Start / Stop translation |
| `Esc` | Stop the current translation task |

### AI Translation Configuration

In Settings → Translation Source, select "AI Translation" and fill in:

| Field | Description | Example |
|-------|-------------|---------|
| API URL | OpenAI-compatible API endpoint | `https://api.openai.com/v1` |
| API Key | Your secret key | `sk-...` |
| Model | Model name | `gpt-4o-mini` |

Built-in quick presets for OpenAI, Doubao, etc., auto-fill with one click.

### Region Translation

1. Select the "Region Translation" mode
2. Click the card and drag to select a screen region
3. After translation starts, click "Re-select" to choose a new region

## Settings Reference

All settings are auto-saved to `config.json` and can be reset to defaults via the Initialize button.

### General Settings

| Setting | Description | Default |
|---------|-------------|---------|
| Interface Language | 中文 / English | 中文 |
| Default Provider | AI / Baidu / Youdao / DeepL / MyMemory | Chosen on first launch |
| Translation Purpose | Visual Novel · Live / Page · On-click / Workshop | Page |
| Translation Preset | Performance / Balanced / Accurate | Balanced |

### Performance Settings

| Setting | Description | Default |
|---------|-------------|---------|
| Capture Engine | DXGI High-Speed (recommended) / mss Compatible | DXGI |
| OCR Warmup | Preload model at startup | On |
| Frame Change Detection | Translate only when the screen changes | On |
| Dynamic Loop Interval | Adaptive capture frequency | On |
| Translation Cache | SQLite cache for results | On |
| Incremental OCR | Process only dirty-rectangle regions | On |
| Multi-Scale Recognition | Low-res fast detection + high-res recognition | On |
| Temporal-Spatial Filter | Consecutive frames confirm text stability | On |
| Fullscreen Resolution Cap | OCR image scaling size | 1152px |
| Detection Threshold (box_thresh) | Higher = faster, may miss text | 0.55 |

### UI Settings

| Setting | Description | Default |
|---------|-------------|---------|
| Match Original Font Size | Adapt to original font size | On |
| Background Opacity | Overlay transparency | 85% |
| Font Scale | Translation text scaling | 72% |
| Background Radius | Overlay corner radius | 5px |
| Horizontal/Vertical Padding | Overlay inner padding | 14px / 12px |
| Overlay Min Gap | Prevents label overlap | 4px |

### Reading Page & Risk Panel

| Setting | Description | Default |
|---------|-------------|---------|
| Reading Page Font Size | 9-16 | 12 |
| Reading Page Width | 360-900 px | 560 |
| Reading Page Click-through | Never blocks game input; toggle from the floating ball | On |
| Reading Page Solid Background | Off = translucent, same tone as the risk panel | Off |
| Collapse Reading Page by Default | Starts as just the left arrow | On |
| MOD Risk Panel | Show the risk card | On |
| Risk AI Review | Second opinion from AI on top of rule-based scoring | On |
| Expand Risk Panel by Default | Show results immediately, no extra click | On |
| Workshop | Binds the Steam window and switches to Workshop purpose | Off |

## Project Structure

```
yijie-translens/
├── shiyi/
│   ├── __main__.py             # Entry point
│   ├── config.py               # Configuration + preset definitions
│   ├── translation.py          # Translation core (multi-engine + AI batch + long-sentence split)
│   ├── capture.py              # mss compatible capture + window enumeration
│   ├── dxgi_capture.py         # DXGI high-speed capture + dirty-rectangle detection (Golden)
│   ├── worker.py               # Background translation thread (OCR + merge + incremental OCR)
│   ├── ocr_advanced.py         # Multi-scale OCR + temporal-spatial filtering (Golden)
│   ├── translate_cache.py      # SQLite translation cache (Golden)
│   ├── risk.py                 # MOD risk scoring (comments/subs ratio, comment status)
│   ├── workshop.py             # Steam Workshop: link parsing + public API + prompt building
│   ├── api_stats.py            # API request / token counters
│   ├── state.py                # Translation state encapsulation
│   ├── i18n.py                 # Multi-language framework (中文 / English)
│   ├── logo.py                 # Logo loading and corner processing
│   └── ui/
│       ├── settings_window.py  # Main UI + settings panel
│       ├── reading_page.py     # Reading page (collapsible, one-click clear)
│       ├── risk_panel.py       # MOD risk panel
│       ├── collapse.py         # Left-edge collapse arrows (reading / risk)
│       ├── workshop_dialog.py  # Workshop analysis window
│       ├── overlay.py          # Translation overlay
│       ├── floating_ball.py    # Floating ball
│       ├── region_selector.py  # Region selector
│       ├── theme.py            # Design tokens (colors / radii / widget styles)
│       └── game_dict_dialog.py # Glossary editor
├── assets/                     # Icon resources
├── data/                       # Default glossary (cache DB is generated at runtime)
├── docs/                       # Documentation images
├── tests/                      # Test scripts
├── tools/
│   ├── offline_checks.py       # Offline self-check (15 checks, no network / API key needed)
│   ├── make_release.py         # Assemble release folder + zip
│   └── make_logo.py            # Generate icons
├── shiyi_portable.spec         # PyInstaller config (portable onedir)
├── requirements.txt
└── README.md
```

## Development

### Offline Self-Check

No network, no API key. Run it after changes — it catches most regressions:

```bash
python tools/offline_checks.py
# prints OFFLINE_CHECKS_OK when everything passes
```

### Run Tests

```bash
pip install pytest      # or: pip install -e ".[dev]"
python -m pytest tests/ -q
```

### Build Executable

```bash
pip install pyinstaller

# Single-file build (one exe, slower startup)
pyinstaller shiyi.spec --clean --noconfirm
# Output: dist/译界.exe

# Portable onedir build (used for releases, faster startup)
pyinstaller shiyi_portable.spec --clean --noconfirm
# Output: dist/译界/ (with _internal)
```

## Tech Stack

- **GUI Framework**: PySide6 (Qt for Python 6)
- **OCR Engine**: RapidOCR + ONNX Runtime
- **Translation API**: requests (HTTP connection pool reuse) + multi-source fallback chain
- **Workshop Data**: Steam Web API (`ISteamRemoteStorage/GetPublishedFileDetails`)
- **Screen Capture**: DXGI Desktop Duplication (Golden) / mss (Compatible)
- **Image Processing**: Pillow + NumPy
- **Translation Cache**: SQLite (WAL mode)
- **Multi-language**: Custom i18n framework

## Credits

This project is based on **[Tangruwo/shiyi-overlay-trans](https://github.com/Tangruwo/shiyi-overlay-trans)** (originally "时译", MIT License). The OCR pipeline, capture layer, translation engine framework and UI skeleton come from upstream; the original copyright notice is retained in [LICENSE](LICENSE).

Added / rewritten on top of it: Steam Workshop analysis, MOD risk assessment, a collapsible reading page with one-click clear, the "golden" DXGI + incremental OCR engine, and a reworked visual system.

If you fork or build on this, please keep the attribution to upstream as well.

## License

[MIT License](LICENSE)
