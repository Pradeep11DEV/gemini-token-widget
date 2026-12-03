# Contributing to Gemini Token Usage Desktop Widget

Thank you for your interest in improving this project!

## Local Setup

```powershell
git clone https://github.com/Pradeep11DEV/gemini-token-widget.git
cd gemini-token-widget
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

For parser-only testing without touching your real `~/.gemini` folder, use temporary fixtures as demonstrated in `tests/test_monitor.py`, or pass `--gemini-dir <path>` to `main.py`.

## Pull Request Checklist

1. Keep changes modular inside `gemini_monitor/`.
2. Ensure all existing and new tests in `tests/` pass (`python -m unittest discover -s tests -v`).
3. Verify `python main.py --check-data` runs without errors.
4. Do not commit local config files (`widget_config.json`), screenshots of personal chats, or `~/.gemini` session data.
