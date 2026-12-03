# Gemini Token Usage Desktop Widget

[![CI](https://img.shields.io/github/actions/workflow/status/Pradeep11DEV/gemini-token-widget/ci.yml?branch=main&label=CI)](https://github.com/Pradeep11DEV/gemini-token-widget/actions)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows%2011%20%7C%2010-0078D6.svg)](https://www.microsoft.com/windows)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A lightweight, real-time Windows desktop widget for monitoring **Gemini model token usage** across local **Antigravity** (`~/.gemini/antigravity`) and **Gemini CLI** (`~/.gemini/tmp`) sessions — featuring **Total**, **Today**, and configurable **Last X Hours** counters, live multi-theme customization, switchable **Bar / Line / Pie / Donut** graphs, and one-click drill-downs by **Session**, **Models**, and **Project**.

![Gemini Token Usage Desktop Widget](docs/widget-preview.png)

---

## Features

- **Real-Time Incremental Watching**: Tails append-only `transcript.jsonl` files using cached byte offsets and checks `conversation_summaries.db` / `projects.json` mtimes every 2 seconds with minimal CPU and memory footprint.
- **Total, Today & Last-X-Hours Breakdown**:
  - Hero KPI cards (**Total Usage**, **Today**, **Last Xh**)
  - Per-model live rows with proportional share bars and hover tooltips (`Fresh Input`, `Cache Read`, `Output`, `Cache Hit %`, `Turns`)
  - Quick presets (`1h`, `3h`, `6h`, `12h`, `24h`) plus custom `X` hours input
- **One-Click Detailed Analytics (`⤢`)**:
  - Click any model row, KPI card, `⤢` header icon, or footer quick-view pill (`Session` / `Models` / `Project`) to open sortable analytics tables:
    - **By Session**: Live/Idle status, subagent roll-up (`+N sub`), project, models used, and per-model + main/subagent split inspector
    - **By Models**: Display name, raw model ID, session count, turns, fresh input, cache read, output, cache hit %, and top sessions
    - **By Project**: Workspace folder / global standalone sessions, sources, session counts, and per-project model mix
- **Flexible Graph Views**:
  - **Widget Mini View**: Switch between `Bars`, `Pie`, `Donut`, and `Line` (24h trend) directly inside the widget
  - **Detailed View**: Switch between `Bar` (24h stacked by model), `Line` (24h velocity trend), `Pie`, and `Donut` (slice by **Models** or **Projects** across **Total**, **Today**, or **Last Xh**)
- **Window Placement Modes**:
  - **Desktop Only** (default): Sits on the desktop behind normal application windows
  - **Normal Window**: Standard Z-order (raises when clicked, covered when switching apps)
  - **Always on Top**: Floats above every window
- **Live Customization (`⚙`)**:
  - **5 Themes**: `Obsidian Cyan`, `Midnight Violet`, `Emerald Matrix`, `Solarized Slate`, `Light Frost`
  - **Font Scaling**: `8 pt` – `14 pt`
  - **Live Opacity Slider**: `45%` – `100%`
  - **Metric Accounting Modes**: `All Tokens` (`In + Cache + Out`), `New (In+Out)`, or `Output Only`
  - **Windows 11 Integration**: Rounded corners, Per-Monitor DPI scaling, and native System Tray icon

---

## Privacy & Local-Only Design

- **100% Local**: Reads only your own local Gemini logs under `~/.gemini/` in read-only mode (`?mode=ro` for SQLite).
- **Zero Telemetry / Zero Network Calls**: No external API keys, proxies, or analytics servers are contacted.

---

## Quick Start

### 1. Prerequisites
- Windows 10 or Windows 11
- Python **3.10+** (with `tkinter`, included in standard Windows Python installers)

### 2. Clone & Install

```powershell
git clone https://github.com/Pradeep11DEV/gemini-token-widget.git
cd gemini-token-widget
pip install -r requirements.txt
```

*(Note: `Pillow` provides the anti-aliased system tray icon; the app also includes a built-in fallback `.ico` generator if run directly with stdlib only.)*

### 3. Launch

- **Silent Desktop Launch (No Console Window)**: Double-click `launch_widget.vbs` or `launch_widget.bat`.
- **Command Line**:
  ```powershell
  python main.py
  python main.py --mode desktop --theme obsidian
  python main.py --hours 12 --detail
  python main.py --check-data
  python main.py --check-data --json
  ```
- **Create Desktop / Windows Startup Shortcut**:
  ```powershell
  # Desktop shortcut
  powershell -ExecutionPolicy Bypass -File .\create_desktop_shortcut.ps1

  # Desktop shortcut + auto-start on Windows login
  powershell -ExecutionPolicy Bypass -File .\create_desktop_shortcut.ps1 -AddToStartup
  ```

---

## Controls & Shortcuts

- **Drag** anywhere on the widget header to move it (position is saved automatically).
- **Header Controls**: `🖥 Desktop / ◻ Normal / 📌 Top` (cycle window mode) · `⚙` (Customize) · `◧` (Compact mode) · `⤢` (Detailed Analytics) · `✕` (Hide to System Tray).
- **System Tray Icon**: Left-click to show/hide the widget; right-click for **Detailed Analytics**, **Customize / Settings**, **Window Mode**, **Start with Windows**, **Refresh Now**, **Reset Widget Position**, or **Quit Monitor**.
- **Auto-Start on Login**: Toggle **Start automatically when Windows starts** in **⚙ Customize** or **Start with Windows** in the System Tray menu (stored in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`).
- **Configuration File**: Saved automatically to `%LOCALAPPDATA%\gemini-token-monitor\widget_config.json` on Windows (or `~/.config/gemini-token-monitor/widget_config.json` on Unix).

---

## Project Structure

```text
gemini-token-widget/
├── main.py                        # CLI & GUI entry point
├── launch_widget.vbs              # Silent Windows GUI launcher
├── launch_widget.bat              # Batch launcher
├── create_desktop_shortcut.ps1    # Desktop & Startup shortcut helper
├── requirements.txt               # Python dependencies (Pillow)
├── pyproject.toml                 # Package & metadata definition
├── gemini_monitor/
│   ├── __init__.py
│   ├── models.py                  # TokenEvent, WindowedMetrics, formatting helpers
│   ├── sources.py                 # Incremental Antigravity & Gemini CLI log engine
│   ├── config.py                  # Persistent WidgetConfig loader/saver
│   ├── ui_theme.py                # 5 color themes, font scaling, hover tooltips
│   ├── charts.py                  # Bar, Line, Pie, and Donut Canvas renderers
│   ├── win32_utils.py             # Win11 DWM styling, Z-order modes, System Tray
│   ├── settings_window.py         # Live customization panel
│   ├── detail_window.py           # Detailed View (By Session, Models, Project)
│   └── widget_app.py              # Floating desktop widget app
└── tests/
    ├── test_monitor.py            # Parser, incremental tailing & aggregation tests
    └── test_ui_smoke.py           # Chart hit-test & GUI smoke tests
```

---

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

---

## License

Released under the [MIT License](LICENSE).
