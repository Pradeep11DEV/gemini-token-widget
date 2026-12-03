"""CLI and GUI entry point for Gemini Token Usage Desktop Widget."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from gemini_monitor.config import WidgetConfig
from gemini_monitor.models import format_exact, format_tokens
from gemini_monitor.sources import UsageDataEngine


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Real-time desktop widget for Gemini model token usage."
    )
    parser.add_argument(
        "--gemini-dir",
        type=Path,
        default=None,
        help="Override ~/.gemini root directory (useful for testing).",
    )
    parser.add_argument(
        "--hours",
        type=float,
        default=None,
        help="Override Last-X-Hours rolling window.",
    )
    parser.add_argument(
        "--mode",
        choices=("desktop", "normal", "topmost"),
        default=None,
        help="Override window placement mode (desktop, normal, topmost).",
    )
    parser.add_argument(
        "--theme",
        choices=("obsidian", "midnight", "emerald", "slate", "light"),
        default=None,
        help="Override widget color theme.",
    )
    parser.add_argument(
        "--detail",
        action="store_true",
        help="Open the detailed analytics window immediately on launch.",
    )
    parser.add_argument(
        "--no-tray",
        action="store_true",
        help="Disable system tray icon.",
    )
    parser.add_argument(
        "--check-data",
        action="store_true",
        help="Print current parsed usage summary to stdout and exit (no GUI).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="With --check-data, emit machine-readable JSON.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = WidgetConfig.load()
    if args.hours is not None:
        config.last_hours = max(0.25, min(720.0, args.hours))
    if args.mode is not None:
        config.set_window_mode(args.mode)
    if args.theme is not None:
        config.theme = args.theme
    engine = UsageDataEngine(gemini_root=args.gemini_dir)

    if args.check_data:
        snap = engine.build_snapshot(
            last_hours=config.last_hours,
            metric_mode=config.metric_mode,
            group_subagents=config.group_subagents,
            show_untagged=config.show_untagged,
        )
        mode = snap.metric_mode
        if args.json:
            payload = {
                "last_hours": snap.last_hours,
                "metric_mode": mode,
                "files_watched": snap.total_files_watched,
                "active_sessions": snap.active_sessions_count,
                "overall": {
                    "total": snap.overall.total.total(mode),
                    "today": snap.overall.today.total(mode),
                    "last_x": snap.overall.last_x.total(mode),
                    "turns": snap.overall.total.turns,
                },
                "models": [
                    {
                        "model_id": m.model_id,
                        "display_name": m.display_name,
                        "total": m.metrics.total.total(mode),
                        "today": m.metrics.today.total(mode),
                        "last_x": m.metrics.last_x.total(mode),
                        "turns": m.metrics.total.turns,
                    }
                    for m in snap.models
                ],
                "sessions_count": len(snap.sessions),
                "projects_count": len(snap.projects),
            }
            print(json.dumps(payload, indent=2))
            return 0

        print(
            f"Files watched: {snap.total_files_watched} | "
            f"Sessions: {len(snap.sessions)} (active: {snap.active_sessions_count}) | "
            f"Projects: {len(snap.projects)}"
        )
        print(
            f"OVERALL -> Total: {format_exact(snap.overall.total.total(mode))} | "
            f"Today: {format_exact(snap.overall.today.total(mode))} | "
            f"Last {snap.last_hours:g}h: {format_exact(snap.overall.last_x.total(mode))}"
        )
        print("\nBy Model:")
        for m in snap.models:
            print(
                f"  {m.display_name:<34} "
                f"Total={format_tokens(m.metrics.total.total(mode)):>8} "
                f"Today={format_tokens(m.metrics.today.total(mode)):>8} "
                f"Last{snap.last_hours:g}h={format_tokens(m.metrics.last_x.total(mode)):>8} "
                f"({m.metrics.total.turns} turns)"
            )
        return 0

    from gemini_monitor.widget_app import GeminiTokenWidgetApp

    app = GeminiTokenWidgetApp(
        engine=engine,
        config=config,
        enable_tray=not args.no_tray,
        start_with_detail=args.detail,
    )
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
