"""Persistent configuration manager for the Gemini Token Usage Desktop Widget."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
from typing import Optional


def _default_config_dir() -> Path:
    base = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("XDG_CONFIG_HOME")
        or str(Path.home() / ".config")
    )
    return Path(base) / "gemini-token-monitor"


DEFAULT_CONFIG_DIR = _default_config_dir()
LEGACY_LOCAL_CONFIG = Path(__file__).resolve().parent.parent / "widget_config.json"
CONFIG_FILENAME = "widget_config.json"

VALID_WINDOW_MODES = ("desktop", "normal", "topmost")
VALID_THEMES = ("obsidian", "midnight", "emerald", "slate", "light")
VALID_CHART_TYPES = ("bar", "line", "pie", "donut")
VALID_WIDGET_CHARTS = ("bars", "pie", "donut", "sparkline")
VALID_CHART_SCOPES = ("models", "projects")


@dataclass
class WidgetConfig:
    """User preferences persisted locally across launches."""

    x: Optional[int] = None
    y: Optional[int] = None
    last_hours: float = 6.0
    window_mode: str = "desktop"  # "desktop" | "normal" | "topmost"
    always_on_top: bool = False  # kept in sync with window_mode == "topmost"
    theme: str = "obsidian"  # "obsidian" | "midnight" | "emerald" | "slate" | "light"
    font_size: int = 9  # base font size (8..14)
    opacity: float = 0.96
    metric_mode: str = "all"  # "all" | "new" | "output"
    chart_type: str = "bar"  # "bar" | "line" | "pie" | "donut"
    chart_scope: str = "models"  # "models" | "projects"
    widget_chart_type: str = "bars"  # "bars" | "pie" | "donut" | "sparkline"
    group_subagents: bool = True
    show_untagged: bool = True
    compact_mode: bool = False
    start_with_windows: bool = False
    refresh_seconds: float = 2.0
    detail_width: int = 1000
    detail_height: int = 680
    _config_path: Optional[Path] = None

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "WidgetConfig":
        path = config_path or (DEFAULT_CONFIG_DIR / CONFIG_FILENAME)
        cfg = cls(_config_path=path)
        read_path = path
        if not read_path.exists() and config_path is None and LEGACY_LOCAL_CONFIG.is_file():
            read_path = LEGACY_LOCAL_CONFIG
        if not read_path.exists():
            return cfg
        try:
            raw = json.loads(read_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cfg
        for key, val in raw.items():
            if not key.startswith("_") and hasattr(cfg, key):
                setattr(cfg, key, val)

        # Normalize & validate bounds
        cfg.last_hours = max(0.25, min(720.0, float(cfg.last_hours or 6.0)))
        cfg.opacity = max(0.45, min(1.0, float(cfg.opacity or 0.96)))
        cfg.refresh_seconds = max(1.0, min(60.0, float(cfg.refresh_seconds or 2.0)))
        try:
            cfg.font_size = max(8, min(14, int(cfg.font_size)))
        except (TypeError, ValueError):
            cfg.font_size = 9

        if "window_mode" not in raw:
            cfg.window_mode = "desktop"
        if cfg.window_mode not in VALID_WINDOW_MODES:
            cfg.window_mode = "desktop"
        cfg.always_on_top = cfg.window_mode == "topmost"

        if cfg.theme not in VALID_THEMES:
            cfg.theme = "obsidian"
        if cfg.metric_mode not in ("all", "new", "output"):
            cfg.metric_mode = "all"
        if cfg.chart_type not in VALID_CHART_TYPES:
            cfg.chart_type = "bar"
        if cfg.chart_scope not in VALID_CHART_SCOPES:
            cfg.chart_scope = "models"
        if cfg.widget_chart_type not in VALID_WIDGET_CHARTS:
            cfg.widget_chart_type = "bars"
        return cfg

    def set_window_mode(self, mode: str) -> None:
        if mode in VALID_WINDOW_MODES:
            self.window_mode = mode
            self.always_on_top = mode == "topmost"

    def save(self, config_path: Optional[Path] = None) -> None:
        path = config_path or self._config_path or (DEFAULT_CONFIG_DIR / CONFIG_FILENAME)
        self.always_on_top = self.window_mode == "topmost"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            data = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass
