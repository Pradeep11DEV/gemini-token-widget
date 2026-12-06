"""Headless-safe UI smoke test for widget, detail views, settings, themes, and charts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from gemini_monitor.charts import ChartHitRegion, hit_test
from gemini_monitor.config import WidgetConfig
from gemini_monitor.sources import UsageDataEngine


def _can_run_tk_gui() -> bool:
    if sys.platform != "win32" and not os.environ.get("DISPLAY"):
        return False
    try:
        import tkinter  # noqa: F401
        return True
    except ImportError:
        return False


class TestWidgetUISmoke(unittest.TestCase):
    def test_chart_hit_testing(self) -> None:
        rect = ChartHitRegion(kind="rect", x0=10, y0=5, x1=30, y1=50, tooltip="bar1")
        self.assertEqual(hit_test([rect], 20, 20), "bar1")
        self.assertEqual(hit_test([rect], 5, 20), "")

        wedge = ChartHitRegion(
            kind="wedge",
            cx=100,
            cy=100,
            r_inner=20,
            r_outer=50,
            start_deg=0,
            extent_deg=90,
            tooltip="slice1",
        )
        # (130, 70) -> dx=30, dy=30 (45 deg, r=42.4) inside donut ring
        self.assertEqual(hit_test([wedge], 130, 70), "slice1")
        # Inside donut hole (105, 95) -> r=7.07 < 20
        self.assertEqual(hit_test([wedge], 105, 95), "")

    @unittest.skipUnless(
        _can_run_tk_gui(),
        "GUI smoke test requires Tkinter and Windows or an X11 DISPLAY",
    )
    def test_widget_detail_settings_themes_and_charts_render_cleanly(self) -> None:
        from gemini_monitor.widget_app import GeminiTokenWidgetApp

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ag = root / "antigravity"
            log = ag / "brain" / "conv-ui-1" / ".system_generated" / "logs" / "transcript.jsonl"
            log.parent.mkdir(parents=True, exist_ok=True)
            now = datetime.now(timezone.utc)
            entries = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "created_at": (now - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "content": "<USER_REQUEST>Smoke test UI</USER_REQUEST>",
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "created_at": (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "model": "gemini-4-hydrogen-xhigh",
                    "input_tokens": 12000,
                    "cache_read_tokens": 30000,
                    "output_tokens": 1500,
                },
                {
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "created_at": (now - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "model": "gemini-3.8-flash-medium",
                    "input_tokens": 4000,
                    "cache_read_tokens": 8000,
                    "output_tokens": 600,
                },
            ]
            log.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

            engine = UsageDataEngine(gemini_root=root)
            cfg = WidgetConfig(last_hours=6.0, _config_path=root / "widget_config.json")
            app = GeminiTokenWidgetApp(engine=engine, config=cfg, enable_tray=True)

            snap = engine.build_snapshot(last_hours=6.0)
            app._snapshot = snap
            app._render_snapshot(snap)

            # Cycle window modes (desktop -> normal -> topmost -> desktop)
            self.assertEqual(app.config.window_mode, "desktop")
            app.cycle_window_mode()
            self.assertEqual(app.config.window_mode, "normal")
            app.cycle_window_mode()
            self.assertEqual(app.config.window_mode, "topmost")
            app.cycle_window_mode()
            self.assertEqual(app.config.window_mode, "desktop")

            # Cycle widget mini chart modes
            for wc in ("pie", "donut", "sparkline", "bars"):
                app._set_widget_chart_type(wc)
                app.root.update()

            # Open detail window and cycle tabs + chart views
            app.open_details("sessions")
            app.root.update()
            self.assertTrue(app.detail_win.is_open())

            for dc in ("bar", "line", "pie", "donut"):
                app.detail_win._set_chart_type(dc)
                app.root.update()
            app.detail_win._set_chart_scope("projects")
            app.detail_win._set_pie_window("today")
            app.root.update()

            app.open_details("models", "gemini-4-hydrogen-xhigh")
            app.root.update()
            app.open_details("projects")
            app.root.update()

            # Open Settings and test live theme, font size, and opacity changes
            app.open_settings()
            app.root.update()
            self.assertTrue(app.settings_win.is_open())
            app.settings_win._set_theme("light")
            app.settings_win._step_font(2)
            app.settings_win._on_opacity_slide("82")
            app.root.update()

            self.assertEqual(app.config.theme, "light")
            self.assertEqual(app.config.font_size, 11)
            self.assertAlmostEqual(app.config.opacity, 0.82)

            app.settings_win.close()
            app.detail_win.close()

            # Verify tray show/hide, no-taskbar toolwindow style, DesktopWindowGuard, and close-to-tray
            if sys.platform == "win32":
                import ctypes
                from gemini_monitor.win32_utils import (
                    GWL_EXSTYLE,
                    HWND_BOTTOM,
                    SC_MINIMIZE,
                    SWP_HIDEWINDOW,
                    SWP_NOACTIVATE,
                    SWP_NOMOVE,
                    SWP_NOSIZE,
                    WM_SYSCOMMAND,
                    WS_EX_APPWINDOW,
                    WS_EX_TOOLWINDOW,
                    get_hwnd,
                )

                for mode in ("desktop", "normal", "topmost"):
                    app.set_window_mode(mode)
                    app.root.update()
                    hwnd = get_hwnd(app.root)
                    ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                    self.assertTrue(ex & WS_EX_TOOLWINDOW, f"Missing WS_EX_TOOLWINDOW in {mode}")
                    self.assertFalse(ex & WS_EX_APPWINDOW, f"Unexpected taskbar flag WS_EX_APPWINDOW in {mode}")

                # Switch back to desktop mode and verify Show Desktop minimize/hide/offscreen guards
                app.set_window_mode("desktop")
                app.root.update()
                hwnd = get_hwnd(app.root)
                orig_x = app.root.winfo_x()
                u = ctypes.windll.user32

                # 1. External WM_SYSCOMMAND(SC_MINIMIZE) & SW_HIDE & offscreen move must be blocked
                u.SendMessageW(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
                u.ShowWindow(hwnd, 0)  # SW_HIDE
                u.SetWindowPos(
                    hwnd,
                    HWND_BOTTOM,
                    -32000,
                    -32000,
                    0,
                    0,
                    SWP_NOSIZE | SWP_NOACTIVATE | SWP_HIDEWINDOW,
                )
                app.root.update()
                self.assertTrue(bool(u.IsWindowVisible(hwnd)))
                self.assertFalse(bool(u.IsIconic(hwnd)))
                self.assertEqual(app.root.winfo_x(), orig_x)

                # 2. Direct SW_MINIMIZE must recover immediately without staying iconic or moving offscreen
                u.ShowWindow(hwnd, 6)  # SW_MINIMIZE
                app.root.after(40, app.root.quit)
                app.root.mainloop()
                app.root.update()
                self.assertTrue(bool(u.IsWindowVisible(hwnd)))
                self.assertFalse(bool(u.IsIconic(hwnd)))
                self.assertEqual(app.root.winfo_x(), orig_x)

                # 3. Normal user drag / geometry update must NOT be blocked by guard
                app.root.geometry(f"+{orig_x + 5}+{app.root.winfo_y()}")
                app.root.update()
                self.assertEqual(app.root.winfo_x(), orig_x + 5)

                app.show_and_peek()
                app.root.update()
                self.assertGreater(app._peek_until, 0.0)
                ex = ctypes.windll.user32.GetWindowLongW(get_hwnd(app.root), GWL_EXSTYLE)
                self.assertTrue(ex & WS_EX_TOOLWINDOW)
                self.assertFalse(ex & WS_EX_APPWINDOW)

            # Closing root via WM_DELETE_WINDOW handler must hide to tray, not quit
            app.hide_to_tray()
            self.assertEqual(app.root.state(), "withdrawn")
            self.assertTrue(app._user_hidden)
            self.assertEqual(app._peek_until, 0.0)
            self.assertFalse(app._stop_event.is_set())

            # Opening Settings or Detail while widget is hidden in tray must work cleanly
            app.open_details("sessions")
            app.root.update()
            self.assertTrue(app.detail_win.is_open())
            app.detail_win.close()
            self.assertEqual(app.root.state(), "withdrawn")

            # Clicking tray toggle while withdrawn must restore visibly
            app.toggle_visibility()
            app.root.update()
            self.assertNotEqual(app.root.state(), "withdrawn")
            self.assertFalse(app._user_hidden)

            app.quit()


if __name__ == "__main__":
    unittest.main()
