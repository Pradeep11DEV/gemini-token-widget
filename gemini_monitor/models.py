"""Data models and formatting helpers for Gemini Token Usage Monitor."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
from typing import Dict, List, Optional


MODEL_DISPLAY_OVERRIDES: Dict[str, str] = {
    "gemini-4-hydrogen-xhigh": "Gemini 4 Hydrogen (XHigh)",
    "gemini-4-hydrogen-high": "Gemini 4 Hydrogen (High)",
    "gemini-4-hydrogen-tiered-high": "Gemini 4 Hydrogen (Tiered High)",
    "gemini-3.8-flash-tiered": "Gemini 3.8 Flash (Tiered)",
    "gemini-3.8-flash-high": "Gemini 3.8 Flash (High)",
    "gemini-3.8-flash-medium": "Gemini 3.8 Flash (Medium)",
    "gemini-3.8-flash-low": "Gemini 3.8 Flash (Low)",
    "untagged-legacy": "Gemini (Untagged / Legacy)",
}


def format_model_name(raw_model: Optional[str]) -> str:
    """Convert raw model ID into a clean human-readable display label."""
    if not raw_model:
        return MODEL_DISPLAY_OVERRIDES["untagged-legacy"]
    key = raw_model.strip()
    if not key:
        return MODEL_DISPLAY_OVERRIDES["untagged-legacy"]
    if key in MODEL_DISPLAY_OVERRIDES:
        return MODEL_DISPLAY_OVERRIDES[key]
    parts = key.split("-")
    formatted: List[str] = []
    tier_words = {"xhigh": "XHigh", "high": "High", "medium": "Medium", "low": "Low", "tiered": "Tiered", "lite": "Lite", "pro": "Pro", "flash": "Flash", "ultra": "Ultra", "preview": "Preview", "exp": "Exp"}
    suffixes: List[str] = []
    for i, part in enumerate(parts):
        low = part.lower()
        if i >= 2 and low in {"xhigh", "high", "medium", "low", "tiered"}:
            suffixes.append(tier_words[low])
        elif low in tier_words:
            formatted.append(tier_words[low])
        elif re.fullmatch(r"\d+(\.\d+)?", part):
            formatted.append(part)
        else:
            formatted.append(part.capitalize())
    base = " ".join(formatted) if formatted else key
    if suffixes:
        return f"{base} ({' '.join(suffixes)})"
    return base


def format_tokens(count: int) -> str:
    """Format token counts compactly (e.g., 1.42M, 384.2K, 912)."""
    n = int(count)
    abs_n = abs(n)
    if abs_n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if abs_n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if abs_n >= 10_000:
        return f"{n / 1_000:.1f}K"
    if abs_n >= 1_000:
        return f"{n / 1_000:.2f}K"
    return f"{n:,}"


def format_exact(count: int) -> str:
    """Format full integer token count with thousands separators."""
    return f"{int(count):,}"


def parse_timestamp(value: object) -> Optional[datetime]:
    """Parse ISO-8601 strings (including nanoseconds/Z) or epoch ms/sec to local-aware UTC datetime."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    # Normalize trailing Z and truncate sub-microsecond digits (e.g. .674529400Z)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    m = re.match(r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})(?:\.(\d+))?(.*)$", text)
    if m:
        base, frac, tz_part = m.groups()
        if frac:
            frac = (frac + "000000")[:6]
            text = f"{base}.{frac}{tz_part}"
        else:
            text = f"{base}{tz_part}"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


@dataclass(frozen=True)
class TokenEvent:
    """Single model invocation / turn with token accounting."""

    source: str  # "antigravity" | "gemini-cli"
    session_id: str
    root_session_id: str
    model_id: str
    timestamp: datetime
    input_tokens: int
    cache_read_tokens: int
    output_tokens: int
    thought_tokens: int = 0
    tool_tokens: int = 0
    step_type: str = "PLANNER_RESPONSE"

    def metric_total(self, mode: str = "all") -> int:
        """Compute total tokens according to selected accounting mode."""
        if mode == "new":
            return self.input_tokens + self.output_tokens + self.thought_tokens + self.tool_tokens
        if mode == "output":
            return self.output_tokens + self.thought_tokens
        # "all": fresh input + cached input + output (+ extra if reported separately)
        return (
            self.input_tokens
            + self.cache_read_tokens
            + self.output_tokens
            + self.thought_tokens
            + self.tool_tokens
        )


@dataclass
class TokenBucket:
    """Aggregated token counters across a slice (window / model / session / project)."""

    input_tokens: int = 0
    cache_read_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    tool_tokens: int = 0
    turns: int = 0

    def add(self, ev: TokenEvent) -> None:
        self.input_tokens += ev.input_tokens
        self.cache_read_tokens += ev.cache_read_tokens
        self.output_tokens += ev.output_tokens
        self.thought_tokens += ev.thought_tokens
        self.tool_tokens += ev.tool_tokens
        self.turns += 1

    def merge(self, other: "TokenBucket") -> None:
        self.input_tokens += other.input_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.output_tokens += other.output_tokens
        self.thought_tokens += other.thought_tokens
        self.tool_tokens += other.tool_tokens
        self.turns += other.turns

    def total(self, mode: str = "all") -> int:
        if mode == "new":
            return self.input_tokens + self.output_tokens + self.thought_tokens + self.tool_tokens
        if mode == "output":
            return self.output_tokens + self.thought_tokens
        return (
            self.input_tokens
            + self.cache_read_tokens
            + self.output_tokens
            + self.thought_tokens
            + self.tool_tokens
        )

    @property
    def cache_hit_ratio(self) -> float:
        denom = self.input_tokens + self.cache_read_tokens
        if denom <= 0:
            return 0.0
        return (self.cache_read_tokens / denom) * 100.0


@dataclass
class WindowedMetrics:
    """Total, Today, and Last-X-Hours token buckets."""

    total: TokenBucket = field(default_factory=TokenBucket)
    today: TokenBucket = field(default_factory=TokenBucket)
    last_x: TokenBucket = field(default_factory=TokenBucket)

    def add(self, ev: TokenEvent, is_today: bool, is_last_x: bool) -> None:
        self.total.add(ev)
        if is_today:
            self.today.add(ev)
        if is_last_x:
            self.last_x.add(ev)


@dataclass
class SessionMetadata:
    """Metadata describing an Antigravity or Gemini CLI session."""

    session_id: str
    source: str
    title: str
    project_id: str
    project_name: str
    project_path: str
    parent_session_id: str = ""
    root_session_id: str = ""
    is_active: bool = False
    status: str = ""
    last_updated: Optional[datetime] = None


@dataclass
class ModelSummary:
    """Aggregated stats for one Gemini model."""

    model_id: str
    display_name: str
    metrics: WindowedMetrics = field(default_factory=WindowedMetrics)
    session_ids: set[str] = field(default_factory=set)
    project_names: set[str] = field(default_factory=set)
    last_used: Optional[datetime] = None


@dataclass
class SessionSummary:
    """Aggregated stats for one session (optionally including child subagents)."""

    session_id: str
    title: str
    source: str
    project_name: str
    project_path: str
    is_active: bool
    subagent_count: int = 0
    metrics: WindowedMetrics = field(default_factory=WindowedMetrics)
    models_used: Dict[str, WindowedMetrics] = field(default_factory=dict)
    subagent_breakdown: Dict[str, WindowedMetrics] = field(default_factory=dict)
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None


@dataclass
class ProjectSummary:
    """Aggregated stats for one project / workspace."""

    project_key: str
    project_name: str
    project_path: str
    source_types: set[str] = field(default_factory=set)
    metrics: WindowedMetrics = field(default_factory=WindowedMetrics)
    session_ids: set[str] = field(default_factory=set)
    models_used: Dict[str, WindowedMetrics] = field(default_factory=dict)
    last_seen: Optional[datetime] = None


@dataclass
class HourlyBucket:
    """Time bucket for the real-time timeline chart."""

    label: str
    start_local: datetime
    by_model: Dict[str, int] = field(default_factory=dict)
    total: int = 0


@dataclass
class UsageSnapshot:
    """Complete immutable snapshot consumed by the UI."""

    generated_at: datetime
    last_hours: float
    metric_mode: str
    overall: WindowedMetrics
    models: List[ModelSummary]
    sessions: List[SessionSummary]
    projects: List[ProjectSummary]
    hourly_buckets: List[HourlyBucket]
    active_sessions_count: int
    total_files_watched: int
    last_event_time: Optional[datetime]
    recent_delta_tokens: int = 0
