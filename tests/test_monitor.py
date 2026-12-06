"""Comprehensive unit tests for Gemini Token Usage Monitor."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

from gemini_monitor.config import WidgetConfig
from gemini_monitor.models import format_model_name, format_tokens, parse_timestamp
from gemini_monitor.sources import UsageDataEngine
from gemini_monitor.win32_utils import (
    HWND_TOP,
    SWP_NOACTIVATE,
    SWP_NOCOPYBITS,
    SWP_NOMOVE,
    SWP_NOOWNERZORDER,
    SWP_NOSIZE,
    WindowZEntry,
    compute_desktop_insert_after,
    default_autostart_command,
    find_desktop_owner_hwnd,
    is_windows_autostart_enabled,
    place_widget_on_desktop,
    set_windows_autostart,
    sync_desktop_owner,
)


class TestFormattingAndTimestamps(unittest.TestCase):
    def test_format_model_name(self) -> None:
        self.assertEqual(
            format_model_name("gemini-4-hydrogen-xhigh"),
            "Gemini 4 Hydrogen (XHigh)",
        )
        self.assertEqual(
            format_model_name("gemini-3.8-flash-medium"),
            "Gemini 3.8 Flash (Medium)",
        )
        self.assertEqual(
            format_model_name(None),
            "Gemini (Untagged / Legacy)",
        )

    def test_format_tokens(self) -> None:
        self.assertEqual(format_tokens(912), "912")
        self.assertEqual(format_tokens(1_250), "1.25K")
        self.assertEqual(format_tokens(45_670), "45.7K")
        self.assertEqual(format_tokens(2_500_000), "2.50M")

    def test_parse_timestamp_nanoseconds_and_epoch(self) -> None:
        dt = parse_timestamp("2026-12-03T18:39:43.674529400Z")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.year, 2026)
        self.assertEqual(dt.microsecond, 674529)

        dt_ms = parse_timestamp(1764787183000)
        self.assertIsNotNone(dt_ms)
        self.assertEqual(dt_ms.tzinfo, timezone.utc)


class TestUsageDataEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ag_dir = self.root / "antigravity"
        self.ag_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _create_db(self, rows: list[tuple]) -> None:
        db_path = self.ag_dir / "conversation_summaries.db"
        conn = sqlite3.connect(db_path)
        conn.execute(
            """
            CREATE TABLE conversation_summaries (
                conversation_id text PRIMARY KEY,
                title text NOT NULL DEFAULT "",
                preview text NOT NULL DEFAULT "",
                workspace_uris text NOT NULL DEFAULT "",
                status text NOT NULL DEFAULT "",
                project_id text NOT NULL DEFAULT "",
                parent_conversation_id text NOT NULL DEFAULT "",
                not_fully_idle numeric NOT NULL DEFAULT 0,
                last_modified_time datetime NOT NULL DEFAULT "",
                app_data_dir text NOT NULL DEFAULT "antigravity"
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO conversation_summaries
            (conversation_id, title, preview, workspace_uris, status, project_id, parent_conversation_id, not_fully_idle, last_modified_time, app_data_dir)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()
        conn.close()

    def _write_transcript(self, conv_id: str, entries: list[dict], append: bool = False) -> Path:
        log_path = (
            self.ag_dir / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        )
        log_path.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with log_path.open(mode, encoding="utf-8") as f:
            for item in entries:
                f.write(json.dumps(item) + "\n")
        return log_path

    def test_windowing_subagent_rollup_and_incremental_tailing(self) -> None:
        # Use fixed local-midnight-aware timestamps
        now_utc = datetime(2026, 12, 4, 10, 0, 0, tzinfo=timezone.utc)
        now_local = now_utc.astimezone()
        local_midnight_utc = now_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

        yesterday_utc = local_midnight_utc - timedelta(hours=3)
        today_older_utc = local_midnight_utc + timedelta(minutes=30)
        recent_utc = now_utc - timedelta(hours=1)

        def iso(dt: datetime) -> str:
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        self._create_db(
            [
                (
                    "sess-main",
                    "Build Desktop Widget",
                    "Build Desktop Widget",
                    "file:///d%3A/projects/widget_app",
                    "CASCADE_RUN_STATUS_RUNNING",
                    "proj-widget",
                    "",
                    1,
                    iso(recent_utc),
                    "antigravity",
                ),
                (
                    "sess-sub1",
                    "",
                    "",
                    "file:///d%3A/projects/widget_app",
                    "CASCADE_RUN_STATUS_IDLE",
                    "proj-widget",
                    "sess-main",
                    0,
                    iso(recent_utc),
                    "antigravity",
                ),
            ]
        )

        # Main session has 1 turn yesterday + 1 turn earlier today + 1 turn 1h ago
        main_log = self._write_transcript(
            "sess-main",
            [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "created_at": iso(yesterday_utc),
                    "content": "<USER_REQUEST>Create widget</USER_REQUEST>",
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "created_at": iso(yesterday_utc),
                    "model": "gemini-3.8-flash-medium",
                    "input_tokens": 1000,
                    "cache_read_tokens": 0,
                    "output_tokens": 200,
                },
                {
                    "step_index": 2,
                    "type": "PLANNER_RESPONSE",
                    "created_at": iso(today_older_utc),
                    "model": "gemini-4-hydrogen-xhigh",
                    "input_tokens": 500,
                    "cache_read_tokens": 1500,
                    "output_tokens": 300,
                },
                {
                    "step_index": 3,
                    "type": "PLANNER_RESPONSE",
                    "created_at": iso(recent_utc),
                    "model": "gemini-4-hydrogen-xhigh",
                    "input_tokens": 400,
                    "cache_read_tokens": 2000,
                    "output_tokens": 100,
                },
            ],
        )

        # Subagent adds 1 turn 1h ago using Flash
        self._write_transcript(
            "sess-sub1",
            [
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "created_at": iso(recent_utc),
                    "model": "gemini-3.8-flash-medium",
                    "input_tokens": 300,
                    "cache_read_tokens": 100,
                    "output_tokens": 50,
                }
            ],
        )

        engine = UsageDataEngine(gemini_root=self.root)
        snap = engine.build_snapshot(last_hours=2.0, metric_mode="all", group_subagents=True, now=now_utc)

        # Total = (1200) + (2300) + (2500) + (450) = 6450
        self.assertEqual(snap.overall.total.total("all"), 6450)
        # Today = 2300 + 2500 + 450 = 5250 (yesterday 1200 excluded unless today_older was < local midnight, which it isn't)
        self.assertEqual(snap.overall.today.total("all"), 5250)
        # Last 2h = 2500 + 450 = 2950
        self.assertEqual(snap.overall.last_x.total("all"), 2950)

        # New (In+Out) mode: (1000+200) + (500+300) + (400+100) + (300+50) = 2850
        self.assertEqual(snap.overall.total.total("new"), 2850)

        # Subagent rolled into sess-main -> 1 session, 1 project
        self.assertEqual(len(snap.sessions), 1)
        self.assertEqual(snap.sessions[0].title, "Build Desktop Widget")
        self.assertEqual(snap.sessions[0].subagent_count, 1)
        self.assertTrue(snap.sessions[0].is_active)
        self.assertEqual(snap.sessions[0].project_name, "widget_app")

        # Now append a new line in real time -> incremental tailing should pick up ONLY new delta
        self._write_transcript(
            "sess-main",
            [
                {
                    "step_index": 4,
                    "type": "PLANNER_RESPONSE",
                    "created_at": iso(now_utc - timedelta(minutes=5)),
                    "model": "gemini-4-hydrogen-xhigh",
                    "input_tokens": 100,
                    "cache_read_tokens": 900,
                    "output_tokens": 50,
                }
            ],
            append=True,
        )
        snap2 = engine.build_snapshot(last_hours=2.0, metric_mode="all", group_subagents=True, now=now_utc)
        self.assertEqual(snap2.overall.total.total("all"), 6450 + 1050)
        self.assertEqual(snap2.recent_delta_tokens, 1050)
        self.assertEqual(snap2.overall.last_x.total("all"), 2950 + 1050)
        self.assertTrue(main_log.exists())

    def test_gemini_cli_set_patch_deduplication_and_projects_json(self) -> None:
        now_utc = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)
        (self.root / "projects.json").write_text(
            json.dumps({"projects": {r"D:\youtube\my_cli_proj": "my-cli-proj"}}),
            encoding="utf-8",
        )
        chats_dir = self.root / "tmp" / "my-cli-proj" / "chats"
        chats_dir.mkdir(parents=True)
        session_file = chats_dir / "session-2026-12-04T10-00.jsonl"

        # Simulate Gemini CLI $set patch snapshots where line 2 repeats msg 1 + adds msg 2
        msg1 = {
            "id": "m1",
            "type": "gemini",
            "model": "gemini-2.5-pro",
            "timestamp": "2026-12-04T11:00:00Z",
            "tokens": {"input": 1000, "cached": 600, "output": 200, "thought": 50, "tool": 0, "total": 1250},
        }
        msg2 = {
            "id": "m2",
            "type": "gemini",
            "model": "gemini-2.5-pro",
            "timestamp": "2026-12-04T11:30:00Z",
            "tokens": {"input": 400, "cached": 100, "output": 100, "thought": 0, "tool": 0, "total": 500},
        }
        lines = [
            {"sessionId": "abc-cli", "projectHash": "h1", "kind": "main"},
            {"$set": {"messages": [{"id": "u1", "type": "user", "text": "Analyze video script"}, msg1]}},
            {"$set": {"messages": [{"id": "u1", "type": "user", "text": "Analyze video script"}, msg1, msg2]}},
        ]
        session_file.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

        engine = UsageDataEngine(gemini_root=self.root)
        snap = engine.build_snapshot(last_hours=3.0, metric_mode="all", now=now_utc)

        # Must count msg1 ONCE + msg2 ONCE (1250 + 500 = 1750), NOT double-count msg1!
        self.assertEqual(snap.overall.total.total("all"), 1750)
        self.assertEqual(snap.overall.total.turns, 2)
        self.assertEqual(len(snap.projects), 1)
        self.assertEqual(snap.projects[0].project_name, "my_cli_proj")
        self.assertEqual(snap.sessions[0].title, "Analyze video script")

    def test_config_roundtrip(self) -> None:
        cfg_path = self.root / "cfg.json"
        cfg = WidgetConfig(
            x=120,
            y=240,
            last_hours=12.0,
            window_mode="normal",
            theme="midnight",
            font_size=11,
            opacity=0.82,
            chart_type="pie",
            widget_chart_type="donut",
            metric_mode="new",
            start_with_windows=True,
        )
        cfg.save(cfg_path)
        loaded = WidgetConfig.load(cfg_path)
        self.assertEqual(loaded.x, 120)
        self.assertEqual(loaded.y, 240)
        self.assertEqual(loaded.last_hours, 12.0)
        self.assertEqual(loaded.window_mode, "normal")
        self.assertFalse(loaded.always_on_top)
        self.assertEqual(loaded.theme, "midnight")
        self.assertEqual(loaded.font_size, 11)
        self.assertAlmostEqual(loaded.opacity, 0.82)
        self.assertEqual(loaded.chart_type, "pie")
        self.assertEqual(loaded.widget_chart_type, "donut")
        self.assertEqual(loaded.metric_mode, "new")
        self.assertTrue(loaded.start_with_windows)

    def test_legacy_config_defaults_to_desktop_mode(self) -> None:
        cfg_path = self.root / "legacy_cfg.json"
        cfg_path.write_text(json.dumps({"always_on_top": True, "last_hours": 6.0}), encoding="utf-8")
        loaded = WidgetConfig.load(cfg_path)
        self.assertEqual(loaded.window_mode, "desktop")
        self.assertFalse(loaded.always_on_top)

    def test_autostart_command_and_registry_roundtrip(self) -> None:
        cmd = default_autostart_command(Path("main.py"))
        self.assertIn("main.py", cmd)

        store: dict[tuple[str, str], str] = {}

        class _FakeKey:
            def __init__(self, path: str, create: bool = False) -> None:
                self.path = path
                if not create and not any(k[0] == path for k in store):
                    raise FileNotFoundError(path)

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        class _FakeWinreg:
            HKEY_CURRENT_USER = 1
            KEY_READ = 2
            KEY_SET_VALUE = 4
            REG_SZ = 1

            @staticmethod
            def OpenKey(_root, path, _res, _access):
                return _FakeKey(path, create=False)

            @staticmethod
            def CreateKeyEx(_root, path, _res, _access):
                return _FakeKey(path, create=True)

            @staticmethod
            def SetValueEx(key, name, _res, _type, val):
                store[(key.path, name)] = val

            @staticmethod
            def QueryValueEx(key, name):
                if (key.path, name) not in store:
                    raise FileNotFoundError(name)
                return store[(key.path, name)], 1

            @staticmethod
            def DeleteValue(key, name):
                if (key.path, name) not in store:
                    raise FileNotFoundError(name)
                del store[(key.path, name)]

        with mock.patch("gemini_monitor.win32_utils.IS_WINDOWS", True), mock.patch.dict(
            sys.modules, {"winreg": _FakeWinreg}
        ):
            self.assertFalse(is_windows_autostart_enabled())
            self.assertTrue(set_windows_autostart(True, command=cmd))
            self.assertTrue(is_windows_autostart_enabled())
            self.assertTrue(set_windows_autostart(False))
            self.assertFalse(is_windows_autostart_enabled())
            # Idempotent disable when key no longer exists
            self.assertTrue(set_windows_autostart(False))

    def test_desktop_z_order_places_above_wallpaper_and_below_apps(self) -> None:
        def win(
            hwnd: int,
            cls: str = "Chrome_WidgetWin_1",
            vis: bool = True,
            mini: bool = False,
            cloaked: bool = False,
            topmost: bool = False,
            shell: bool = False,
            w: int = 1200,
            h: int = 800,
        ) -> WindowZEntry:
            return WindowZEntry(hwnd, cls, vis, mini, cloaked, topmost, shell, w, h)

        widget = 999

        # 1. Widget stuck behind Progman (wallpaper): must move right after lowest normal app (20)
        entries = [
            win(10, "Chrome_WidgetWin_1"),
            win(20, "CabinetWClass"),
            win(30, "Progman"),
            win(widget, "TkTopLevel", w=440, h=300),
        ]
        self.assertEqual(compute_desktop_insert_after(entries, widget), 20)

        # 2. Widget already below lowest normal app (20) and above Progman (30): no-op (None)
        entries_ok = [
            win(10, "Chrome_WidgetWin_1"),
            win(20, "CabinetWClass"),
            win(widget, "TkTopLevel", w=440, h=300),
            win(30, "Progman"),
        ]
        self.assertIsNone(compute_desktop_insert_after(entries_ok, widget))

        # 3. Win+D raised WorkerW above normal apps and buried widget underneath: lift to HWND_TOP
        entries_wind = [
            win(5, "Shell_TrayWnd", topmost=True, w=1920, h=48),
            win(31, "WorkerW", shell=True, w=1920, h=1080),
            win(10, "Chrome_WidgetWin_1"),
            win(widget, "TkTopLevel", w=440, h=300),
        ]
        self.assertEqual(compute_desktop_insert_after(entries_wind, widget), HWND_TOP)

        # 4. All apps minimized + cloaked UWP app, widget already above Progman: stay put (None)
        entries_min = [
            win(11, "ApplicationFrameWindow", cloaked=True),
            win(12, "Chrome_WidgetWin_1", mini=True),
            win(widget, "TkTopLevel", w=440, h=300),
            win(30, "Progman"),
        ]
        self.assertIsNone(compute_desktop_insert_after(entries_min, widget))

        # 5. All apps minimized, widget buried below Progman: lift to HWND_TOP
        entries_min_buried = [
            win(12, "Chrome_WidgetWin_1", mini=True),
            win(30, "Progman"),
            win(widget, "TkTopLevel", w=440, h=300),
        ]
        self.assertEqual(compute_desktop_insert_after(entries_min_buried, widget), HWND_TOP)

    def test_desktop_z_order_ignores_toolwindows_and_stays_stable_across_ticks(self) -> None:
        widget = 999
        detail_win = 888
        # During Show Desktop on Win11, shell islands / toolwindows / noactivate overlays sit above WorkerW.
        # None of them should trigger repositioning or flicker once widget is above WorkerW.
        entries_show_desktop = [
            WindowZEntry(1, "Shell_TrayWnd", True, False, False, True, False, 1920, 48, True, False),
            WindowZEntry(2, "XamlExplorerHostIslandWindow", True, False, False, False, False, 400, 400, True, False),
            WindowZEntry(3, "CustomOverlay", True, False, False, False, False, 1920, 1080, True, True),
            WindowZEntry(detail_win, "TkTopLevel", True, False, False, False, False, 980, 660, False, False),
            WindowZEntry(widget, "TkTopLevel", True, False, False, False, False, 440, 300, True, False),
            WindowZEntry(31, "WorkerW", True, False, False, False, True, 1920, 1080, False, False),
            WindowZEntry(20, "Chrome_WidgetWin_1", True, False, False, False, False, 1920, 1040, False, False),
        ]
        # Widget (999) is already above WorkerW (31), and Detail (888) is in own_hwnds -> returns None (no flicker)
        self.assertIsNone(
            compute_desktop_insert_after(entries_show_desktop, widget, own_hwnds={widget, detail_win})
        )

        # If widget drops below WorkerW (31), must lift back once to HWND_TOP
        entries_buried = [e for e in entries_show_desktop if e.hwnd != widget] + [
            WindowZEntry(widget, "TkTopLevel", True, False, False, False, False, 440, 300, True, False),
        ]
        self.assertEqual(
            compute_desktop_insert_after(entries_buried, widget, own_hwnds={widget, detail_win}),
            HWND_TOP,
        )

    def test_find_and_sync_desktop_owner_progman_and_workerw(self) -> None:
        # Case 1: Windows 11 24H2 where Progman directly hosts SHELLDLL_DefView
        fake_user32 = mock.MagicMock()
        fake_user32.FindWindowW.return_value = 1001
        fake_user32.FindWindowExW.side_effect = lambda parent, _after, cls, _t: (
            5001 if (parent == 1001 and cls == "SHELLDLL_DefView") else 0
        )
        with mock.patch("gemini_monitor.win32_utils.IS_WINDOWS", True), mock.patch(
            "gemini_monitor.win32_utils.ctypes.windll",
            create=True,
        ) as fake_windll:
            fake_windll.user32 = fake_user32
            self.assertEqual(find_desktop_owner_hwnd(), 1001)

        # Case 2: Windows 10 / Win11 23H2 where a WorkerW window hosts SHELLDLL_DefView
        fake_user32_w = mock.MagicMock()
        fake_user32_w.FindWindowW.return_value = 1001

        def find_ex(parent, after, cls, _t):
            if parent is None and cls == "WorkerW":
                return {0: 2001, 2001: 2002}.get(after or 0, 0)
            if parent == 2002 and cls == "SHELLDLL_DefView":
                return 5002
            return 0

        fake_user32_w.FindWindowExW.side_effect = find_ex
        with mock.patch("gemini_monitor.win32_utils.IS_WINDOWS", True), mock.patch(
            "gemini_monitor.win32_utils.ctypes.windll",
            create=True,
        ) as fake_windll:
            fake_windll.user32 = fake_user32_w
            self.assertEqual(find_desktop_owner_hwnd(), 2002)

        # Case 3: sync_desktop_owner attaches once and detaches cleanly
        owner_state = {"val": 0}
        with mock.patch("gemini_monitor.win32_utils.IS_WINDOWS", True), mock.patch(
            "gemini_monitor.win32_utils.find_desktop_owner_hwnd", return_value=2002
        ), mock.patch(
            "gemini_monitor.win32_utils._get_window_long_ptr",
            side_effect=lambda _h, _i: owner_state["val"],
        ), mock.patch(
            "gemini_monitor.win32_utils._set_window_long_ptr",
            side_effect=lambda _h, _i, v: owner_state.__setitem__("val", v),
        ) as set_ptr:
            sync_desktop_owner(999, True)
            self.assertEqual(owner_state["val"], 2002)
            # Second call when already attached is a no-op
            sync_desktop_owner(999, True)
            self.assertEqual(set_ptr.call_count, 1)
            # Detach clears owner back to 0
            sync_desktop_owner(999, False)
            self.assertEqual(owner_state["val"], 0)
            self.assertEqual(set_ptr.call_count, 2)

    def test_desktop_z_order_ignores_transparent_and_win11_shell_overlays(self) -> None:
        widget = 999
        entries = [
            WindowZEntry(1, "SearchHost", True, False, False, False, False, 800, 600),
            WindowZEntry(2, "StartMenuExperienceHost", True, False, False, False, False, 700, 700),
            WindowZEntry(3, "TaskListThumbnailWnd", True, False, False, False, False, 240, 160),
            WindowZEntry(4, "ClickThroughOverlay", True, False, False, False, False, 1920, 1080, is_transparent=True),
            WindowZEntry(5, "InvisibleOverlay", True, False, False, False, False, 1920, 1080, is_zero_alpha=True),
            WindowZEntry(widget, "TkTopLevel", True, False, False, False, False, 440, 300, is_toolwindow=True),
            WindowZEntry(30, "Progman", True, False, False, False, True, 1920, 1080),
        ]
        # None of those Win11 overlays should force the widget behind them
        self.assertIsNone(compute_desktop_insert_after(entries, widget))

    def test_place_widget_on_desktop_uses_noownerzorder_and_nocopybits(self) -> None:
        widget = 999
        fake_entries = [
            WindowZEntry(10, "Chrome_WidgetWin_1", True, False, False, False, False, 1200, 800),
            WindowZEntry(widget, "TkTopLevel", True, False, False, False, False, 440, 300, is_toolwindow=True),
            WindowZEntry(30, "Progman", True, False, False, False, True, 1920, 1080),
        ]
        # Wait: widget at 999 is between Chrome (10) and Progman (30) -> returns None.
        # Put widget BELOW Progman first so _set_win_pos must execute with 10 as target.
        buried_entries = [fake_entries[0], fake_entries[2], fake_entries[1]]
        with mock.patch("gemini_monitor.win32_utils.IS_WINDOWS", True), mock.patch(
            "gemini_monitor.win32_utils.is_own_process_foreground", return_value=False
        ), mock.patch("gemini_monitor.win32_utils.get_hwnd", return_value=widget), mock.patch(
            "gemini_monitor.win32_utils.sync_desktop_owner"
        ) as sync_owner, mock.patch(
            "gemini_monitor.win32_utils._enumerate_windows_z", return_value=buried_entries
        ), mock.patch(
            "gemini_monitor.win32_utils._get_own_process_hwnds", return_value={widget}
        ), mock.patch(
            "gemini_monitor.win32_utils._set_win_pos"
        ) as set_pos:
            place_widget_on_desktop(object(), allow_while_own_focus=False)
            sync_owner.assert_called_once_with(widget, True)
            set_pos.assert_called_once_with(
                widget,
                10,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOCOPYBITS,
            )


if __name__ == "__main__":
    unittest.main()
