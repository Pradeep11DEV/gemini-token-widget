"""Real-time floating Windows desktop widget for Gemini token usage."""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from typing import Callable, Dict, List, Optional

from .charts import (
    ChartHitRegion,
    draw_hourly_line_chart,
    draw_pie_or_donut_chart,
    hit_test,
)
from .config import VALID_WINDOW_MODES, WidgetConfig
from .detail_window import DetailedAnalyticsWindow
from .models import ModelSummary, UsageSnapshot, format_exact, format_tokens
from .settings_window import SettingsWindow
from .sources import UsageDataEngine
from .ui_theme import (
    HoverTooltip,
    ThemePalette,
    font_spec,
    get_model_color,
    get_theme,
)
from .win32_utils import (
    DesktopWindowGuard,
    SystemTrayManager,
    apply_win11_style,
    apply_window_mode,
    bring_widget_to_front,
    enable_dpi_awareness,
    ensure_window_not_minimized,
    get_hwnd,
    get_virtual_screen_bounds,
    is_own_process_foreground,
    is_windows_autostart_enabled,
    place_widget_on_desktop,
    set_windows_autostart,
)


PRESET_HOURS = (1.0, 3.0, 6.0, 12.0, 24.0)


class GeminiTokenWidgetApp:
    """Floating desktop widget with Desktop/Normal/Topmost modes, theming, and graphs."""

    def __init__(
        self,
        engine: Optional[UsageDataEngine] = None,
        config: Optional[WidgetConfig] = None,
        enable_tray: bool = True,
        start_with_detail: bool = False,
    ) -> None:
        enable_dpi_awareness()
        self.engine = engine or UsageDataEngine()
        self.config = config or WidgetConfig.load()
        self.enable_tray = enable_tray
        self.start_with_detail = start_with_detail

        t = get_theme(self.config.theme)
        self.root = tk.Tk()
        self.root.title("Gemini Token Monitor")
        self.root.overrideredirect(True)
        self.root.configure(bg=t.border_outer)
        self.root.attributes("-alpha", self.config.opacity)

        self._snapshot: Optional[UsageSnapshot] = None
        self._result_queue: queue.Queue[UsageSnapshot] = queue.Queue()
        self._stop_event = threading.Event()
        self._force_poll_event = threading.Event()
        self._drag_origin = (0, 0)
        self._pulse_phase = 0
        self._tray: Optional[SystemTrayManager] = None
        self._user_hidden = False
        self._peek_until = 0.0
        self._last_geometry: Optional[str] = None
        self._desktop_guard = DesktopWindowGuard(
            is_guard_active_fn=self._is_desktop_guard_active,
            on_desktop_restored=self._schedule_desktop_replace,
        )

        self._hour_buttons: Dict[float, tk.Button] = {}
        self._widget_chart_buttons: Dict[str, tk.Button] = {}
        self._hours_entry_var = tk.StringVar(value=self._fmt_hours(self.config.last_hours))
        self._last_models_render_sig: Optional[tuple] = None
        self._mini_chart_regions: List[ChartHitRegion] = []
        self._mini_chart_canvas: Optional[tk.Canvas] = None
        self._mini_chart_tooltip: Optional[HoverTooltip] = None
        self._mini_chart_frame: Optional[tk.Frame] = None

        self.settings_win = SettingsWindow(
            parent=self.root,
            config=self.config,
            on_apply=self._on_settings_applied,
            on_set_autostart=self.set_autostart,
        )
        self.detail_win = DetailedAnalyticsWindow(
            parent=self.root,
            config=self.config,
            on_config_changed=self._save_config,
            on_refresh_requested=self.trigger_refresh,
            on_open_settings=self.open_settings,
        )

        self._build_ui()
        self._position_widget()
        apply_win11_style(
            self.root, rounded=True, dark_mode=t.is_dark, exclude_from_peek=True
        )
        self._desktop_guard.attach(get_hwnd(self.root))
        apply_window_mode(self.root, self.config.window_mode, allow_while_own_focus=False)

        self.root.protocol(
            "WM_DELETE_WINDOW", self.hide_to_tray if self.enable_tray else self.quit
        )
        self.root.bind("<FocusOut>", self._on_focus_out)

        if self.enable_tray:
            self._tray = SystemTrayManager(
                tooltip="Gemini Token Monitor",
                on_toggle_widget=lambda: self.root.after(0, self.toggle_visibility),
                on_open_detail=lambda: self.root.after(0, lambda: self.open_details("sessions")),
                on_open_settings=lambda: self.root.after(0, self.open_settings),
                on_refresh=lambda: self.root.after(0, self.trigger_refresh),
                on_set_window_mode=lambda m: self.root.after(0, lambda mode=m: self.set_window_mode(mode)),
                on_reset_pos=lambda: self.root.after(0, self.reset_position),
                on_exit=lambda: self.root.after(0, self.quit),
                get_window_mode_fn=lambda: self.config.window_mode,
                on_toggle_autostart=lambda: self.root.after(0, self.toggle_autostart),
                is_autostart_fn=self.is_autostart_enabled,
                on_show_widget=lambda: self.root.after(0, self.show_and_peek),
                on_hide_widget=lambda: self.root.after(0, self.hide_to_tray),
            )
            self._tray.start()

    @staticmethod
    def _fmt_hours(val: float) -> str:
        return str(int(val)) if float(val).is_integer() else f"{val:g}"

    def _widget_width(self) -> int:
        return 440 + max(-2, self.config.font_size - 9) * 28

    def _save_config(self) -> None:
        self.config.save()

    def _position_widget(self) -> None:
        self.root.update_idletasks()
        w = max(self._widget_width(), self.root.winfo_reqwidth())
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        v_left, v_top, v_right, v_bottom = get_virtual_screen_bounds(self.root)
        req_h = max(220, self.root.winfo_reqheight())
        if self.config.x is not None and self.config.y is not None:
            x = max(v_left, min(self.config.x, v_right - w - 8))
            y = max(v_top, min(self.config.y, v_bottom - req_h - 40))
        else:
            x = max(16, sw - w - 24)
            y = max(16, sh - req_h - 68)
        geom = f"{w}x{req_h}+{x}+{y}"
        self._last_geometry = geom
        self.root.geometry(geom)

    def reset_position(self) -> None:
        self.config.x = None
        self.config.y = None
        self._save_config()
        self._position_widget()
        self.show_and_peek()

    def _build_ui(self) -> None:
        t: ThemePalette = get_theme(self.config.theme)
        f = self.config.font_size
        self.root.configure(bg=t.border_outer)
        self._last_models_render_sig = None

        outer = tk.Frame(self.root, bg=t.bg_root, padx=12, pady=10)
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        self._outer = outer

        # --- Header bar (draggable) ---
        hdr = tk.Frame(outer, bg=t.bg_root, cursor="fleur")
        hdr.pack(fill="x")
        self._bind_drag(hdr)

        left_hdr = tk.Frame(hdr, bg=t.bg_root, cursor="fleur")
        left_hdr.pack(side="left")
        self._bind_drag(left_hdr)

        diamond = tk.Label(
            left_hdr,
            text="◆",
            bg=t.bg_root,
            fg=t.accent_primary,
            font=font_spec(f, 2, "bold"),
            cursor="fleur",
        )
        diamond.pack(side="left")
        self._bind_drag(diamond)

        title_lbl = tk.Label(
            left_hdr,
            text="GEMINI TOKENS",
            bg=t.bg_root,
            fg=t.text_primary,
            font=font_spec(f, 1, "bold"),
            cursor="fleur",
        )
        title_lbl.pack(side="left", padx=(5, 8))
        self._bind_drag(title_lbl)

        self._live_dot = tk.Label(
            left_hdr, text="●", bg=t.bg_root, fg=t.accent_tertiary, font=font_spec(f, -1)
        )
        self._live_dot.pack(side="left")
        self._live_lbl = tk.Label(
            left_hdr,
            text="LIVE",
            bg=t.bg_root,
            fg=t.accent_tertiary,
            font=font_spec(f, -1, "bold"),
        )
        self._live_lbl.pack(side="left", padx=(2, 6))

        self._delta_lbl = tk.Label(
            left_hdr,
            text="",
            bg=t.bg_root,
            fg=t.accent_primary,
            font=font_spec(f, -1, "bold", mono=True),
        )
        self._delta_lbl.pack(side="left")

        # Right controls
        right_hdr = tk.Frame(hdr, bg=t.bg_root)
        right_hdr.pack(side="right")

        self._mode_btn = tk.Button(
            right_hdr,
            text=self._mode_badge_text(),
            command=self.cycle_window_mode,
            bg=t.bg_pill,
            fg=self._mode_badge_color(t),
            activebackground=t.bg_hover,
            activeforeground=t.text_primary,
            bd=0,
            padx=7,
            pady=2,
            cursor="hand2",
            font=font_spec(f, -2, "bold"),
        )
        self._mode_btn.pack(side="left", padx=2)
        self._mode_tooltip = HoverTooltip(
            self._mode_btn,
            "Click to switch Window Mode:\n• Desktop Only (behind all apps)\n• Normal Window\n• Always on Top",
            theme=t,
        )

        self._settings_btn = self._make_icon_btn(
            right_hdr,
            "⚙",
            self.open_settings,
            "Customize theme, font size, opacity, window mode & charts",
            t,
            f,
        )
        self._settings_btn.pack(side="left", padx=1)

        self._compact_btn = self._make_icon_btn(
            right_hdr,
            "◧",
            self.toggle_compact,
            "Compact / Standard View",
            t,
            f,
        )
        self._compact_btn.pack(side="left", padx=1)

        detail_btn = tk.Button(
            right_hdr,
            text="⤢",
            command=lambda: self.open_details("sessions"),
            bg=t.bg_pill_active,
            fg=t.accent_primary,
            activebackground=t.bg_hover,
            activeforeground=t.text_primary,
            bd=0,
            padx=6,
            pady=1,
            cursor="hand2",
            font=font_spec(f, 0, "bold"),
        )
        detail_btn.pack(side="left", padx=2)
        HoverTooltip(detail_btn, "Open Detailed View (Session / Models / Project)", theme=t)

        hide_btn = self._make_icon_btn(
            right_hdr,
            "✕" if self.enable_tray else "⏻",
            self.hide_to_tray if self.enable_tray else self.quit,
            "Hide to System Tray (Right-click tray icon to quit)" if self.enable_tray else "Close Widget",
            t,
            f,
        )
        hide_btn.pack(side="left", padx=(1, 0))

        # --- Last X Hours Selector + Metric Strip ---
        ctrl = tk.Frame(outer, bg=t.bg_root)
        ctrl.pack(fill="x", pady=(8, 6))

        tk.Label(
            ctrl, text="Window:", bg=t.bg_root, fg=t.text_muted, font=font_spec(f, -1)
        ).pack(side="left", padx=(0, 5))

        self._hour_buttons.clear()
        for h in PRESET_HOURS:
            btn = tk.Button(
                ctrl,
                text=f"{int(h)}h",
                command=lambda hrs=h: self._set_last_hours(hrs),
                bd=0,
                padx=7,
                pady=2,
                cursor="hand2",
                font=font_spec(f, -1, "bold", mono=True),
            )
            btn.pack(side="left", padx=1)
            self._hour_buttons[h] = btn

        custom_wrap = tk.Frame(ctrl, bg=t.bg_panel, padx=4, pady=1)
        custom_wrap.pack(side="left", padx=(4, 0))
        hrs_entry = tk.Entry(
            custom_wrap,
            textvariable=self._hours_entry_var,
            width=3,
            justify="center",
            bg=t.bg_panel,
            fg=t.accent_primary,
            insertbackground=t.accent_primary,
            bd=0,
            font=font_spec(f, -1, "bold", mono=True),
        )
        hrs_entry.pack(side="left")
        hrs_entry.bind("<Return>", lambda _e: self._apply_custom_hours())
        hrs_entry.bind("<FocusOut>", lambda _e: self._apply_custom_hours())
        tk.Label(
            custom_wrap, text="h", bg=t.bg_panel, fg=t.text_muted, font=font_spec(f, -1, mono=True)
        ).pack(side="left")
        HoverTooltip(custom_wrap, "Enter custom X hours and press Enter", theme=t)

        self._metric_btn = tk.Button(
            ctrl,
            text=self._metric_pill_label(),
            command=self._cycle_metric_mode,
            bg=t.bg_pill,
            fg=t.text_secondary,
            activebackground=t.bg_hover,
            activeforeground=t.text_primary,
            bd=0,
            padx=8,
            pady=2,
            cursor="hand2",
            font=font_spec(f, -1, "bold"),
        )
        self._metric_btn.pack(side="right")
        HoverTooltip(
            self._metric_btn,
            "Click to switch metric accounting:\nAll = In + Cache + Out\nNew = Uncached In + Out\nOut = Output tokens only",
            theme=t,
        )

        # --- Hero Totals Strip (Total / Today / Last Xh) ---
        kpi_row = tk.Frame(outer, bg=t.bg_root)
        kpi_row.pack(fill="x", pady=(0, 8))
        for col in range(3):
            kpi_row.columnconfigure(col, weight=1, uniform="kpi")

        self._kpi_val_labels: Dict[str, tk.Label] = {}
        self._kpi_sub_labels: Dict[str, tk.Label] = {}
        self._kpi_title_labels: Dict[str, tk.Label] = {}
        self._kpi_cards: Dict[str, tk.Frame] = {}
        self._kpi_tooltips: Dict[str, HoverTooltip] = {}

        for col, (key, title, accent) in enumerate(
            [
                ("total", "TOTAL USAGE", t.accent_secondary),
                ("today", "TODAY", t.accent_primary),
                ("last_x", f"LAST {self._fmt_hours(self.config.last_hours)}H", t.accent_tertiary),
            ]
        ):
            card = tk.Frame(
                kpi_row,
                bg=t.bg_card,
                highlightbackground=t.border_subtle,
                highlightthickness=1,
                padx=10,
                pady=7,
                cursor="hand2",
            )
            card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 0))
            t_lbl = tk.Label(
                card,
                text=title,
                bg=t.bg_card,
                fg=t.text_muted,
                font=font_spec(f, -2, "bold"),
                cursor="hand2",
            )
            t_lbl.pack(anchor="w")
            v_lbl = tk.Label(
                card,
                text="—",
                bg=t.bg_card,
                fg=accent,
                font=font_spec(f, 4, "bold", mono=True),
                cursor="hand2",
            )
            v_lbl.pack(anchor="w", pady=(1, 0))
            s_lbl = tk.Label(
                card,
                text="",
                bg=t.bg_card,
                fg=t.text_secondary,
                font=font_spec(f, -2),
                cursor="hand2",
            )
            s_lbl.pack(anchor="w")

            for w in (card, t_lbl, v_lbl, s_lbl):
                w.bind("<Button-1>", lambda _e: self.open_details("sessions"))
            self._kpi_cards[key] = card
            self._kpi_title_labels[key] = t_lbl
            self._kpi_val_labels[key] = v_lbl
            self._kpi_sub_labels[key] = s_lbl
            tip = HoverTooltip(card, "", theme=t)
            for w in (t_lbl, v_lbl, s_lbl):
                tip.attach(w)
            self._kpi_tooltips[key] = tip

        # --- Per-Model Real-Time Panel + Mini Graph Switcher ---
        self._models_container = tk.Frame(
            outer,
            bg=t.bg_card,
            highlightbackground=t.border_subtle,
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        self._models_container.pack(fill="x")

        # Mini Graph Selector Row inside card
        graph_hdr = tk.Frame(self._models_container, bg=t.bg_card)
        graph_hdr.pack(fill="x", pady=(0, 5))
        tk.Label(
            graph_hdr,
            text="MODELS & VISUAL",
            bg=t.bg_card,
            fg=t.text_muted,
            font=font_spec(f, -2, "bold"),
        ).pack(side="left")

        g_btns = tk.Frame(graph_hdr, bg=t.bg_card)
        g_btns.pack(side="right")
        self._widget_chart_buttons.clear()
        for cid, clbl in (
            ("bars", "Bars"),
            ("pie", "Pie"),
            ("donut", "Donut"),
            ("sparkline", "Line"),
        ):
            b = tk.Button(
                g_btns,
                text=clbl,
                command=lambda c=cid: self._set_widget_chart_type(c),
                bd=0,
                padx=6,
                pady=1,
                cursor="hand2",
                font=font_spec(f, -2, "bold"),
            )
            b.pack(side="left", padx=1)
            self._widget_chart_buttons[cid] = b

        # Optional Mini Chart Canvas (shown for pie / donut / sparkline)
        self._mini_chart_frame = tk.Frame(self._models_container, bg=t.bg_card)
        self._mini_chart_canvas = tk.Canvas(
            self._mini_chart_frame, height=112, bg=t.bg_card, highlightthickness=0, bd=0
        )
        self._mini_chart_canvas.pack(fill="x", pady=(0, 6))
        self._mini_chart_canvas.bind("<Configure>", lambda _e: self._draw_mini_chart())
        self._mini_chart_canvas.bind("<Motion>", self._on_mini_chart_hover)
        self._mini_chart_tooltip = HoverTooltip(
            self._mini_chart_canvas, "", delay_ms=80, theme=t
        )

        # Table Column Header
        tbl_hdr = tk.Frame(self._models_container, bg=t.bg_card)
        tbl_hdr.pack(fill="x", pady=(0, 4))
        self._tbl_hdr = tbl_hdr
        tbl_hdr.columnconfigure(0, weight=1)
        tk.Label(
            tbl_hdr, text="MODEL", bg=t.bg_card, fg=t.text_muted, font=font_spec(f, -2, "bold")
        ).grid(row=0, column=0, sticky="w")
        for c_idx, (cid, htext) in enumerate(
            [
                ("total", "TOTAL"),
                ("today", "TODAY"),
                ("last_x", f"LAST {self._fmt_hours(self.config.last_hours)}H"),
            ],
            start=1,
        ):
            lbl = tk.Label(
                tbl_hdr,
                text=htext,
                width=8,
                anchor="e",
                bg=t.bg_card,
                fg=t.text_muted,
                font=font_spec(f, -2, "bold"),
            )
            lbl.grid(row=0, column=c_idx, sticky="e", padx=(4, 0))
            if cid == "last_x":
                self._model_col_last_x_lbl = lbl

        self._models_list_frame = tk.Frame(self._models_container, bg=t.bg_card)
        self._models_list_frame.pack(fill="x")

        # --- Footer Quick-View Buttons (1-click to Session / Models / Project) ---
        footer = tk.Frame(outer, bg=t.bg_root)
        footer.pack(fill="x", pady=(8, 0))
        self._footer_frame = footer

        quick_wrap = tk.Frame(footer, bg=t.bg_root)
        quick_wrap.pack(side="left")
        tk.Label(
            quick_wrap, text="View by:", bg=t.bg_root, fg=t.text_muted, font=font_spec(f, -1)
        ).pack(side="left", padx=(0, 4))

        for tab_id, label in (
            ("sessions", "Session"),
            ("models", "Models"),
            ("projects", "Project"),
        ):
            btn = tk.Button(
                quick_wrap,
                text=label,
                command=lambda t_id=tab_id: self.open_details(t_id),
                bg=t.bg_panel,
                fg=t.text_primary,
                activebackground=t.bg_pill_active,
                activeforeground=t.accent_primary,
                bd=0,
                padx=8,
                pady=3,
                cursor="hand2",
                font=font_spec(f, -1, "bold"),
            )
            btn.pack(side="left", padx=2)
            HoverTooltip(btn, f"Click to open detailed breakdown by {label}", theme=t)

        self._status_lbl = tk.Label(
            footer, text="Scanning…", bg=t.bg_root, fg=t.text_muted, font=font_spec(f, -1)
        )
        self._status_lbl.pack(side="right")

        self._refresh_hour_buttons()
        self._refresh_widget_chart_buttons()
        self._apply_compact_state()

    def _mode_badge_text(self) -> str:
        return {
            "desktop": "🖥 Desktop",
            "normal": "◻ Normal",
            "topmost": "📌 Top",
        }.get(self.config.window_mode, "🖥 Desktop")

    def _mode_badge_color(self, t: ThemePalette) -> str:
        if self.config.window_mode == "topmost":
            return t.accent_amber
        if self.config.window_mode == "normal":
            return t.text_primary
        return t.accent_primary

    def _make_icon_btn(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        tooltip: str,
        t: ThemePalette,
        f: int,
        fg: Optional[str] = None,
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=t.bg_root,
            fg=fg or t.text_secondary,
            activebackground=t.bg_elevated,
            activeforeground=t.text_primary,
            bd=0,
            padx=5,
            pady=1,
            cursor="hand2",
            font=font_spec(f),
        )
        HoverTooltip(btn, tooltip, theme=t)
        return btn

    def _bind_drag(self, widget: tk.Widget) -> None:
        widget.bind("<ButtonPress-1>", self._start_drag)
        widget.bind("<B1-Motion>", self._on_drag)
        widget.bind("<ButtonRelease-1>", self._end_drag)

    def _start_drag(self, event) -> None:
        self._drag_origin = (
            event.x_root - self.root.winfo_x(),
            event.y_root - self.root.winfo_y(),
        )

    def _on_drag(self, event) -> None:
        nx = event.x_root - self._drag_origin[0]
        ny = event.y_root - self._drag_origin[1]
        self.root.geometry(f"+{nx}+{ny}")

    def _end_drag(self, _event) -> None:
        self.config.x = self.root.winfo_x()
        self.config.y = self.root.winfo_y()
        self._save_config()

    def _is_desktop_guard_active(self) -> bool:
        return (
            self.config.window_mode == "desktop"
            and not self._user_hidden
            and not self._stop_event.is_set()
        )

    def _schedule_desktop_replace(self) -> None:
        if self._stop_event.is_set():
            return
        try:
            self.root.after(0, self._reapply_desktop_zorder)
        except tk.TclError:
            pass

    def _reapply_desktop_zorder(self) -> None:
        if self._is_desktop_guard_active() and time.monotonic() >= self._peek_until:
            place_widget_on_desktop(self.root, allow_while_own_focus=False)

    def _on_focus_out(self, _event=None) -> None:
        if self.config.window_mode == "desktop":
            self.root.after(140, self._drop_desktop_if_unfocused)

    def _drop_desktop_if_unfocused(self) -> None:
        if self.config.window_mode == "desktop" and not is_own_process_foreground():
            self._peek_until = 0.0
            if not self._user_hidden and self.root.state() != "withdrawn":
                place_widget_on_desktop(self.root, allow_while_own_focus=False)

    def _metric_pill_label(self) -> str:
        return {
            "all": "All Tokens",
            "new": "New (In+Out)",
            "output": "Output Only",
        }.get(self.config.metric_mode, "All Tokens")

    def _cycle_metric_mode(self) -> None:
        order = ("all", "new", "output")
        idx = order.index(self.config.metric_mode) if self.config.metric_mode in order else 0
        self.config.metric_mode = order[(idx + 1) % len(order)]
        self._metric_btn.configure(text=self._metric_pill_label())
        self._save_config()
        self.trigger_refresh()

    def set_window_mode(self, mode: str) -> None:
        self._user_hidden = False
        self._peek_until = 0.0
        self.config.set_window_mode(mode)
        self._save_config()
        if self.root.state() == "withdrawn":
            self.root.deiconify()
        t = get_theme(self.config.theme)
        self._mode_btn.configure(text=self._mode_badge_text(), fg=self._mode_badge_color(t))
        apply_win11_style(
            self.root, rounded=True, dark_mode=t.is_dark, exclude_from_peek=True
        )
        self._desktop_guard.attach(get_hwnd(self.root))
        apply_window_mode(self.root, self.config.window_mode, allow_while_own_focus=False)
        if self.settings_win.is_open():
            self.settings_win._sync_values()

    def cycle_window_mode(self) -> None:
        idx = (
            VALID_WINDOW_MODES.index(self.config.window_mode)
            if self.config.window_mode in VALID_WINDOW_MODES
            else 0
        )
        self.set_window_mode(VALID_WINDOW_MODES[(idx + 1) % len(VALID_WINDOW_MODES)])

    def _set_widget_chart_type(self, chart_type: str) -> None:
        self.config.widget_chart_type = chart_type
        self._save_config()
        self._refresh_widget_chart_buttons()
        self._draw_mini_chart()
        self._resize_to_fit()
        if self.settings_win.is_open():
            self.settings_win._sync_values()

    def _refresh_widget_chart_buttons(self) -> None:
        t = get_theme(self.config.theme)
        for cid, btn in self._widget_chart_buttons.items():
            active = self.config.widget_chart_type == cid
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
            )
        if self._mini_chart_frame is not None:
            if self.config.widget_chart_type == "bars":
                if self._mini_chart_frame.winfo_ismapped():
                    self._mini_chart_frame.pack_forget()
            else:
                if not self._mini_chart_frame.winfo_ismapped():
                    self._mini_chart_frame.pack(fill="x", before=self._tbl_hdr)

    def _set_last_hours(self, hours: float) -> None:
        self.config.last_hours = hours
        self._hours_entry_var.set(self._fmt_hours(hours))
        self._save_config()
        self._refresh_hour_buttons()
        self.trigger_refresh()

    def _apply_custom_hours(self) -> None:
        try:
            val = float(self._hours_entry_var.get().strip())
        except ValueError:
            self._hours_entry_var.set(self._fmt_hours(self.config.last_hours))
            return
        val = max(0.25, min(720.0, val))
        self.config.last_hours = val
        self._hours_entry_var.set(self._fmt_hours(val))
        self._save_config()
        self._refresh_hour_buttons()
        self.trigger_refresh()

    def _refresh_hour_buttons(self) -> None:
        t = get_theme(self.config.theme)
        for h, btn in self._hour_buttons.items():
            active = abs(self.config.last_hours - h) < 1e-6
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
                activeforeground=t.text_primary,
            )

    def _apply_compact_state(self) -> None:
        if self.config.compact_mode:
            self._models_container.pack_forget()
        else:
            if not self._models_container.winfo_ismapped():
                self._models_container.pack(fill="x", before=self._footer_frame)
        self._resize_to_fit()

    def _resize_to_fit(self) -> None:
        if self.root.state() == "withdrawn":
            return
        self.root.update_idletasks()
        w = max(self._widget_width(), self.root.winfo_reqwidth())
        req_h = max(145, self.root.winfo_reqheight())
        v_left, v_top, v_right, v_bottom = get_virtual_screen_bounds(self.root)
        x = max(v_left, min(self.root.winfo_x(), v_right - w - 8))
        y = max(v_top, min(self.root.winfo_y(), v_bottom - req_h - 32))
        geom = f"{w}x{req_h}+{x}+{y}"
        if geom != self._last_geometry:
            self._last_geometry = geom
            self.root.geometry(geom)

    def toggle_compact(self) -> None:
        self.config.compact_mode = not self.config.compact_mode
        self._save_config()
        self._apply_compact_state()

    def show_and_peek(self) -> None:
        """Ensure widget is deiconified, on-screen, and brought to front without taskbar icon."""
        self._user_hidden = False
        self._peek_until = time.monotonic() + 3.5 if self.config.window_mode == "desktop" else 0.0
        if self.root.state() == "withdrawn":
            self.root.deiconify()
        t = get_theme(self.config.theme)
        self._resize_to_fit()
        apply_win11_style(
            self.root, rounded=True, dark_mode=t.is_dark, exclude_from_peek=True
        )
        self._desktop_guard.attach(get_hwnd(self.root))
        if self.config.window_mode == "topmost":
            apply_window_mode(self.root, "topmost")
        else:
            self.root.attributes("-topmost", False)
            bring_widget_to_front(self.root)

    def toggle_visibility(self) -> None:
        if self.root.state() == "withdrawn":
            self.show_and_peek()
        elif self.config.window_mode == "desktop" and not is_own_process_foreground():
            self.show_and_peek()
        else:
            self.hide_to_tray()

    def hide_to_tray(self) -> None:
        self._user_hidden = True
        self._peek_until = 0.0
        self.root.withdraw()

    def open_details(self, tab: str = "sessions", select_key: Optional[str] = None) -> None:
        self.detail_win.open_or_focus(self._snapshot, tab=tab, select_key=select_key)

    def open_settings(self) -> None:
        self.settings_win.open_or_focus()

    def is_autostart_enabled(self) -> bool:
        return is_windows_autostart_enabled()

    def set_autostart(self, enabled: bool) -> bool:
        ok = set_windows_autostart(enabled)
        if ok:
            self.config.start_with_windows = enabled
            self._save_config()
            if self.settings_win.is_open():
                self.settings_win._sync_values()
        return ok

    def toggle_autostart(self) -> None:
        self.set_autostart(not self.is_autostart_enabled())

    def _on_settings_applied(self, retheme: bool, refresh_data: bool) -> None:
        t = get_theme(self.config.theme)
        self.root.attributes("-alpha", self.config.opacity)
        apply_window_mode(self.root, self.config.window_mode, allow_while_own_focus=False)
        if retheme:
            self._rebuild_ui()
            self.detail_win.rebuild_if_open()
        else:
            self._mode_btn.configure(text=self._mode_badge_text(), fg=self._mode_badge_color(t))
            self._refresh_widget_chart_buttons()
            self._draw_mini_chart()
            self._resize_to_fit()
            if self.detail_win.is_open() and self._snapshot is not None:
                self.detail_win.update_snapshot(self._snapshot)
        if refresh_data:
            self.trigger_refresh()

    def _rebuild_ui(self) -> None:
        t = get_theme(self.config.theme)
        x = self.root.winfo_x()
        y = self.root.winfo_y()
        if hasattr(self, "_outer") and self._outer.winfo_exists():
            self._outer.destroy()
        self._build_ui()
        apply_win11_style(
            self.root, rounded=True, dark_mode=t.is_dark, exclude_from_peek=True
        )
        apply_window_mode(self.root, self.config.window_mode, allow_while_own_focus=False)
        if self._snapshot is not None:
            self._render_snapshot(self._snapshot)
        self.root.update_idletasks()
        w = max(self._widget_width(), self.root.winfo_reqwidth())
        req_h = max(145, self.root.winfo_reqheight())
        geom = f"{w}x{req_h}+{x}+{y}"
        self._last_geometry = geom
        self.root.geometry(geom)

    def trigger_refresh(self) -> None:
        self._force_poll_event.set()

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                snap = self.engine.build_snapshot(
                    last_hours=self.config.last_hours,
                    metric_mode=self.config.metric_mode,
                    group_subagents=self.config.group_subagents,
                    show_untagged=self.config.show_untagged,
                )
                self._result_queue.put(snap)
            except Exception:
                pass
            self._force_poll_event.wait(timeout=self.config.refresh_seconds)
            self._force_poll_event.clear()

    def _ui_tick(self) -> None:
        if self._stop_event.is_set():
            return
        latest: Optional[UsageSnapshot] = None
        while not self._result_queue.empty():
            try:
                latest = self._result_queue.get_nowait()
            except queue.Empty:
                break
        if latest is not None:
            self._snapshot = latest
            self._render_snapshot(latest)
            if self.detail_win.is_open():
                self.detail_win.update_snapshot(latest)

        if not self._user_hidden and self.root.state() != "withdrawn":
            ensure_window_not_minimized(self.root)
            if self.config.window_mode == "desktop":
                if is_own_process_foreground() or time.monotonic() < self._peek_until:
                    pass
                else:
                    self._peek_until = 0.0
                    place_widget_on_desktop(self.root, allow_while_own_focus=False)

        t = get_theme(self.config.theme)
        self._pulse_phase = (self._pulse_phase + 1) % 2
        if self._snapshot and self._snapshot.active_sessions_count > 0:
            col = t.accent_tertiary if self._pulse_phase == 0 else t.accent_primary
            self._live_dot.configure(fg=col)
            self._live_lbl.configure(
                text=f"LIVE ({self._snapshot.active_sessions_count})", fg=t.accent_tertiary
            )
        else:
            self._live_dot.configure(fg=t.text_muted)
            self._live_lbl.configure(text="IDLE", fg=t.text_muted)

        self.root.after(450, self._ui_tick)

    def _render_snapshot(self, snap: UsageSnapshot) -> None:
        mode = snap.metric_mode
        hrs_lbl = self._fmt_hours(snap.last_hours)
        self._metric_btn.configure(text=self._metric_pill_label())

        self._kpi_title_labels["last_x"].configure(text=f"LAST {hrs_lbl.upper()}H")
        self._model_col_last_x_lbl.configure(text=f"LAST {hrs_lbl.upper()}H")

        for key, bucket in (
            ("total", snap.overall.total),
            ("today", snap.overall.today),
            ("last_x", snap.overall.last_x),
        ):
            self._kpi_val_labels[key].configure(text=format_tokens(bucket.total(mode)))
            self._kpi_sub_labels[key].configure(text=f"{bucket.turns:,} turns")
            self._kpi_tooltips[key].set_text(
                f"{key.upper()} ({hrs_lbl}h window)\n"
                f"Total: {format_exact(bucket.total(mode))}\n"
                f"Fresh Input: {format_exact(bucket.input_tokens)}\n"
                f"Cache Read: {format_exact(bucket.cache_read_tokens)}\n"
                f"Output: {format_exact(bucket.output_tokens)}\n"
                f"Cache Hit: {bucket.cache_hit_ratio:.1f}%"
            )

        if snap.recent_delta_tokens > 0:
            self._delta_lbl.configure(text=f"+{format_tokens(snap.recent_delta_tokens)}")
        else:
            self._delta_lbl.configure(text="")

        self._draw_mini_chart()
        self._render_model_rows(snap)

        ts_local = snap.generated_at.astimezone().strftime("%H:%M:%S")
        self._status_lbl.configure(text=f"{snap.total_files_watched} logs · {ts_local}")
        self._resize_to_fit()

    def _draw_mini_chart(self) -> None:
        canvas = self._mini_chart_canvas
        snap = self._snapshot
        wtype = self.config.widget_chart_type
        if canvas is None or snap is None or wtype == "bars":
            return
        t = get_theme(self.config.theme)
        f = self.config.font_size
        mode = snap.metric_mode

        if wtype == "sparkline":
            self._mini_chart_regions = draw_hourly_line_chart(
                canvas, snap.hourly_buckets, t, base_font=f, show_axis_labels=True
            )
        else:
            slices = [
                (m.display_name, m.metrics.total.total(mode), get_model_color(m.model_id, t))
                for m in snap.models
            ]
            self._mini_chart_regions = draw_pie_or_donut_chart(
                canvas,
                slices,
                t,
                donut=(wtype == "donut"),
                base_font=f,
                show_legend=True,
                center_label=format_tokens(snap.overall.total.total(mode)),
            )

    def _on_mini_chart_hover(self, event) -> None:
        if self._mini_chart_tooltip is None:
            return
        self._mini_chart_tooltip.set_text(hit_test(self._mini_chart_regions, event.x, event.y))

    def _render_model_rows(self, snap: UsageSnapshot) -> None:
        t = get_theme(self.config.theme)
        f = self.config.font_size
        mode = snap.metric_mode
        models: List[ModelSummary] = snap.models
        sig = (
            self.config.theme,
            f,
            snap.last_hours,
            mode,
            tuple(
                (
                    m.model_id,
                    m.metrics.total.total(mode),
                    m.metrics.today.total(mode),
                    m.metrics.last_x.total(mode),
                    m.metrics.total.turns,
                )
                for m in models
            ),
        )
        if sig == self._last_models_render_sig:
            return
        self._last_models_render_sig = sig

        for child in self._models_list_frame.winfo_children():
            child.destroy()

        if not models:
            tk.Label(
                self._models_list_frame,
                text="No Gemini model usage found yet in ~/.gemini logs.",
                bg=t.bg_card,
                fg=t.text_muted,
                font=font_spec(f),
                pady=10,
            ).pack()
            return

        max_total = max((m.metrics.total.total(mode) for m in models), default=1) or 1
        max_rows = 8
        visible = models[:max_rows]

        for m in visible:
            row = tk.Frame(self._models_list_frame, bg=t.bg_card, pady=4, cursor="hand2")
            row.pack(fill="x")
            row.columnconfigure(0, weight=1)

            color = get_model_color(m.model_id, t)
            tot_val = m.metrics.total.total(mode)
            tod_val = m.metrics.today.total(mode)
            lx_val = m.metrics.last_x.total(mode)

            left = tk.Frame(row, bg=t.bg_card, cursor="hand2")
            left.grid(row=0, column=0, sticky="ew")

            name_line = tk.Frame(left, bg=t.bg_card, cursor="hand2")
            name_line.pack(fill="x")
            dot = tk.Label(
                name_line,
                text="●",
                bg=t.bg_card,
                fg=color,
                font=font_spec(f, -1),
                cursor="hand2",
            )
            dot.pack(side="left", padx=(0, 5))
            short_name = (
                m.display_name[:26] + "…" if len(m.display_name) > 27 else m.display_name
            )
            nlbl = tk.Label(
                name_line,
                text=short_name,
                bg=t.bg_card,
                fg=t.text_primary,
                font=font_spec(f),
                anchor="w",
                cursor="hand2",
            )
            nlbl.pack(side="left", fill="x")

            bar_bg = tk.Canvas(
                left, height=3, bg=t.bg_elevated, highlightthickness=0, bd=0, cursor="hand2"
            )
            bar_bg.pack(fill="x", padx=(13, 8), pady=(2, 0))
            frac = max(0.03, tot_val / max_total)
            bar_bg.bind(
                "<Configure>",
                lambda e, c=bar_bg, fr=frac, col=color: (
                    c.delete("all"),
                    c.create_rectangle(0, 0, max(2, int(e.width * fr)), 3, fill=col, outline=""),
                ),
            )

            c_tot = tk.Label(
                row,
                text=format_tokens(tot_val),
                width=8,
                anchor="e",
                bg=t.bg_card,
                fg=t.text_primary,
                font=font_spec(f, 0, "bold", mono=True),
                cursor="hand2",
            )
            c_tot.grid(row=0, column=1, sticky="e", padx=(4, 0))

            c_tod = tk.Label(
                row,
                text=format_tokens(tod_val),
                width=8,
                anchor="e",
                bg=t.bg_card,
                fg=t.accent_primary if tod_val > 0 else t.text_muted,
                font=font_spec(f, 0, mono=True),
                cursor="hand2",
            )
            c_tod.grid(row=0, column=2, sticky="e", padx=(4, 0))

            c_lx = tk.Label(
                row,
                text=format_tokens(lx_val),
                width=8,
                anchor="e",
                bg=t.bg_card,
                fg=t.accent_tertiary if lx_val > 0 else t.text_muted,
                font=font_spec(f, 0, mono=True),
                cursor="hand2",
            )
            c_lx.grid(row=0, column=3, sticky="e", padx=(4, 0))

            tip_text = (
                f"{m.display_name} ({m.model_id})\n"
                f"Total: {format_exact(tot_val)} ({m.metrics.total.turns:,} turns)\n"
                f"Today: {format_exact(tod_val)} ({m.metrics.today.turns:,} turns)\n"
                f"Last {self._fmt_hours(snap.last_hours)}h: {format_exact(lx_val)} ({m.metrics.last_x.turns:,} turns)\n"
                f"Fresh In: {format_exact(m.metrics.total.input_tokens)} | "
                f"Cache: {format_exact(m.metrics.total.cache_read_tokens)} | "
                f"Out: {format_exact(m.metrics.total.output_tokens)}\n"
                f"Click to view detailed breakdown"
            )

            widgets = [row, left, name_line, dot, nlbl, bar_bg, c_tot, c_tod, c_lx]
            row_tip = HoverTooltip(row, tip_text, theme=t)
            for w in widgets:
                w.bind("<Button-1>", lambda _e, mid=m.model_id: self.open_details("models", mid))
                w.bind(
                    "<Enter>",
                    lambda _e, ws=widgets, bg_h=t.bg_hover: [
                        x.configure(bg=bg_h) for x in ws if not isinstance(x, tk.Canvas)
                    ],
                )
                w.bind(
                    "<Leave>",
                    lambda _e, ws=widgets, bg_c=t.bg_card: [
                        x.configure(bg=bg_c) for x in ws if not isinstance(x, tk.Canvas)
                    ],
                )
                if w is not row:
                    row_tip.attach(w)

        if len(models) > max_rows:
            more_lbl = tk.Label(
                self._models_list_frame,
                text=f"+ {len(models) - max_rows} more models — click to view all ↗",
                bg=t.bg_card,
                fg=t.accent_secondary,
                font=font_spec(f, -1),
                cursor="hand2",
                pady=3,
            )
            more_lbl.pack(anchor="e")
            more_lbl.bind("<Button-1>", lambda _e: self.open_details("models"))

    def run(self) -> None:
        worker = threading.Thread(target=self._worker_loop, daemon=True, name="UsagePoller")
        worker.start()
        self.root.after(150, self._ui_tick)
        if self.start_with_detail:
            self.root.after(400, lambda: self.open_details("sessions"))
        self.root.mainloop()

    def quit(self) -> None:
        self._stop_event.set()
        self._force_poll_event.set()
        self._save_config()
        if self._tray is not None:
            self._tray.stop()
        try:
            self._desktop_guard.detach()
        except Exception:
            pass
        try:
            self.root.quit()
            self.root.destroy()
        except tk.TclError:
            pass
