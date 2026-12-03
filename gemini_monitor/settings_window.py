"""Interactive customization and settings window for Gemini Token Monitor."""

from __future__ import annotations

import tkinter as tk
from typing import Callable, Dict, Optional

from .config import WidgetConfig
from .ui_theme import THEMES, ThemePalette, font_spec, get_theme
from .win32_utils import (
    IS_WINDOWS,
    apply_win11_style,
    is_windows_autostart_enabled,
    set_windows_autostart,
)


class SettingsWindow:
    """Live customization panel for window mode, theme, font size, opacity, and chart views."""

    def __init__(
        self,
        parent: tk.Tk,
        config: WidgetConfig,
        on_apply: Callable[[bool, bool], None],  # (retheme, refresh_data)
        on_set_autostart: Optional[Callable[[bool], bool]] = None,
    ) -> None:
        self.parent = parent
        self.config = config
        self.on_apply = on_apply
        self.on_set_autostart = on_set_autostart
        self.win: Optional[tk.Toplevel] = None
        self._mode_buttons: Dict[str, tk.Button] = {}
        self._theme_buttons: Dict[str, tk.Frame] = {}
        self._widget_chart_buttons: Dict[str, tk.Button] = {}
        self._detail_chart_buttons: Dict[str, tk.Button] = {}
        self._metric_buttons: Dict[str, tk.Button] = {}
        self._refresh_buttons: Dict[float, tk.Button] = {}
        self._opacity_var = tk.IntVar(value=int(round(config.opacity * 100)))
        self._opacity_lbl: Optional[tk.Label] = None
        self._font_lbl: Optional[tk.Label] = None
        self._subagents_var = tk.BooleanVar(value=config.group_subagents)
        self._untagged_var = tk.BooleanVar(value=config.show_untagged)
        self._autostart_var = tk.BooleanVar(
            value=(is_windows_autostart_enabled() or config.start_with_windows)
        )

    def is_open(self) -> bool:
        return self.win is not None and self.win.winfo_exists()

    def open_or_focus(self) -> None:
        if self.is_open():
            self.win.deiconify()
            self.win.lift()
            self.win.focus_force()
            self._sync_values()
            return
        self._build_window()

    def close(self) -> None:
        if self.is_open():
            self.win.destroy()
            self.win = None

    def rebuild_if_open(self) -> None:
        if not self.is_open():
            return
        geom = self.win.geometry()
        self.win.destroy()
        self.win = None
        self._build_window(preserve_geometry=geom)

    def _build_window(self, preserve_geometry: Optional[str] = None) -> None:
        t: ThemePalette = get_theme(self.config.theme)
        f = self.config.font_size

        win = tk.Toplevel(self.parent)
        self.win = win
        win.title("Customize — Gemini Token Monitor")
        win.configure(bg=t.bg_root)
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _e: self.close())

        body = tk.Frame(win, bg=t.bg_root, padx=16, pady=14)
        body.pack(fill="both", expand=True)

        # Header
        hdr = tk.Frame(body, bg=t.bg_root)
        hdr.pack(fill="x", pady=(0, 10))
        tk.Label(
            hdr,
            text="⚙  CUSTOMIZE MONITOR",
            bg=t.bg_root,
            fg=t.accent_primary,
            font=font_spec(f, 2, "bold"),
        ).pack(side="left")
        tk.Label(
            hdr,
            text="Changes apply live",
            bg=t.bg_root,
            fg=t.text_muted,
            font=font_spec(f, -1),
        ).pack(side="right")

        # 1. Window Placement Mode & Startup
        sec1 = self._section(body, t, f, "WINDOW PLACEMENT & STARTUP")
        mode_row = tk.Frame(sec1, bg=t.bg_card)
        mode_row.pack(fill="x")
        self._mode_buttons.clear()
        for mid, label in (
            ("desktop", "Desktop Only"),
            ("normal", "Normal Window"),
            ("topmost", "Always on Top"),
        ):
            btn = tk.Button(
                mode_row,
                text=label,
                command=lambda m=mid: self._set_window_mode(m),
                bd=0,
                padx=10,
                pady=5,
                cursor="hand2",
                font=font_spec(f, -1, "bold"),
            )
            btn.pack(side="left", padx=(0, 6))
            self._mode_buttons[mid] = btn

        if IS_WINDOWS:
            self._autostart_var.set(
                is_windows_autostart_enabled() or self.config.start_with_windows
            )
            startup_row = tk.Frame(sec1, bg=t.bg_card)
            startup_row.pack(fill="x", pady=(8, 0))
            tk.Checkbutton(
                startup_row,
                text="Start automatically when Windows starts",
                variable=self._autostart_var,
                command=self._toggle_autostart,
                bg=t.bg_card,
                fg=t.text_secondary,
                selectcolor=t.bg_elevated,
                activebackground=t.bg_card,
                activeforeground=t.text_primary,
                font=font_spec(f, -1),
                bd=0,
                highlightthickness=0,
                cursor="hand2",
            ).pack(side="left")

        # 2. Theme Presets
        sec2 = self._section(body, t, f, "THEME")
        theme_row = tk.Frame(sec2, bg=t.bg_card)
        theme_row.pack(fill="x")
        self._theme_buttons.clear()
        for key, pal in THEMES.items():
            card = tk.Frame(
                theme_row,
                bg=pal.bg_root,
                highlightthickness=2,
                padx=8,
                pady=6,
                cursor="hand2",
            )
            card.pack(side="left", padx=(0, 6))
            sw = tk.Frame(card, bg=pal.bg_root, cursor="hand2")
            sw.pack()
            d1 = tk.Label(sw, text="●", bg=pal.bg_root, fg=pal.accent_primary, font=font_spec(f, 0), cursor="hand2")
            d1.pack(side="left")
            d2 = tk.Label(sw, text="●", bg=pal.bg_root, fg=pal.accent_secondary, font=font_spec(f, 0), cursor="hand2")
            d2.pack(side="left", padx=(2, 4))
            lbl = tk.Label(
                sw,
                text=pal.label.split()[0],
                bg=pal.bg_root,
                fg=pal.text_primary,
                font=font_spec(f, -1, "bold"),
                cursor="hand2",
            )
            lbl.pack(side="left")
            for w in (card, sw, d1, d2, lbl):
                w.bind("<Button-1>", lambda _e, k=key: self._set_theme(k))
            self._theme_buttons[key] = card

        # 3. Font Size & Opacity
        sec3 = self._section(body, t, f, "TYPOGRAPHY & OPACITY")
        row_font = tk.Frame(sec3, bg=t.bg_card)
        row_font.pack(fill="x", pady=(0, 8))
        tk.Label(
            row_font, text="Font Size:", bg=t.bg_card, fg=t.text_secondary, font=font_spec(f)
        ).pack(side="left")
        tk.Button(
            row_font,
            text="−",
            command=lambda: self._step_font(-1),
            bg=t.bg_pill,
            fg=t.text_primary,
            activebackground=t.bg_hover,
            bd=0,
            padx=9,
            pady=2,
            cursor="hand2",
            font=font_spec(f, 0, "bold"),
        ).pack(side="left", padx=(10, 4))
        self._font_lbl = tk.Label(
            row_font,
            text=f"{self.config.font_size} pt",
            width=6,
            bg=t.bg_elevated,
            fg=t.accent_primary,
            font=font_spec(f, 0, "bold", mono=True),
            pady=2,
        )
        self._font_lbl.pack(side="left")
        tk.Button(
            row_font,
            text="+",
            command=lambda: self._step_font(1),
            bg=t.bg_pill,
            fg=t.text_primary,
            activebackground=t.bg_hover,
            bd=0,
            padx=9,
            pady=2,
            cursor="hand2",
            font=font_spec(f, 0, "bold"),
        ).pack(side="left", padx=(4, 0))

        row_op = tk.Frame(sec3, bg=t.bg_card)
        row_op.pack(fill="x")
        tk.Label(
            row_op, text="Widget Opacity:", bg=t.bg_card, fg=t.text_secondary, font=font_spec(f)
        ).pack(side="left")
        self._opacity_var.set(int(round(self.config.opacity * 100)))
        self._opacity_lbl = tk.Label(
            row_op,
            text=f"{self._opacity_var.get()}%",
            width=5,
            anchor="e",
            bg=t.bg_card,
            fg=t.accent_primary,
            font=font_spec(f, 0, "bold", mono=True),
        )
        self._opacity_lbl.pack(side="right")
        scale = tk.Scale(
            row_op,
            from_=45,
            to=100,
            orient="horizontal",
            variable=self._opacity_var,
            command=self._on_opacity_slide,
            showvalue=False,
            bg=t.bg_card,
            fg=t.accent_primary,
            troughcolor=t.bg_elevated,
            activebackground=t.accent_primary,
            highlightthickness=0,
            bd=0,
            sliderlength=16,
        )
        scale.pack(side="left", fill="x", expand=True, padx=10)

        # 4. Graph Views
        sec4 = self._section(body, t, f, "GRAPH VIEWS")
        w_row = tk.Frame(sec4, bg=t.bg_card)
        w_row.pack(fill="x", pady=(0, 6))
        tk.Label(
            w_row, text="Widget View:", width=12, anchor="w", bg=t.bg_card, fg=t.text_secondary, font=font_spec(f, -1)
        ).pack(side="left")
        self._widget_chart_buttons.clear()
        for cid, label in (
            ("bars", "Model Bars"),
            ("pie", "Pie Chart"),
            ("donut", "Donut Chart"),
            ("sparkline", "24h Line"),
        ):
            btn = tk.Button(
                w_row,
                text=label,
                command=lambda c=cid: self._set_widget_chart(c),
                bd=0,
                padx=8,
                pady=3,
                cursor="hand2",
                font=font_spec(f, -1, "bold"),
            )
            btn.pack(side="left", padx=(0, 4))
            self._widget_chart_buttons[cid] = btn

        d_row = tk.Frame(sec4, bg=t.bg_card)
        d_row.pack(fill="x")
        tk.Label(
            d_row, text="Detail Chart:", width=12, anchor="w", bg=t.bg_card, fg=t.text_secondary, font=font_spec(f, -1)
        ).pack(side="left")
        self._detail_chart_buttons.clear()
        for cid, label in (
            ("bar", "Bar Chart"),
            ("line", "Line Trend"),
            ("pie", "Pie Chart"),
            ("donut", "Donut Chart"),
        ):
            btn = tk.Button(
                d_row,
                text=label,
                command=lambda c=cid: self._set_detail_chart(c),
                bd=0,
                padx=8,
                pady=3,
                cursor="hand2",
                font=font_spec(f, -1, "bold"),
            )
            btn.pack(side="left", padx=(0, 4))
            self._detail_chart_buttons[cid] = btn

        # 5. Tracking & Refresh
        sec5 = self._section(body, t, f, "DATA & REFRESH")
        m_row = tk.Frame(sec5, bg=t.bg_card)
        m_row.pack(fill="x", pady=(0, 6))
        tk.Label(
            m_row, text="Tokens:", width=9, anchor="w", bg=t.bg_card, fg=t.text_secondary, font=font_spec(f, -1)
        ).pack(side="left")
        self._metric_buttons.clear()
        for mid, label in (("all", "All Tokens"), ("new", "New (In+Out)"), ("output", "Output")):
            btn = tk.Button(
                m_row,
                text=label,
                command=lambda m=mid: self._set_metric(m),
                bd=0,
                padx=8,
                pady=3,
                cursor="hand2",
                font=font_spec(f, -1, "bold"),
            )
            btn.pack(side="left", padx=(0, 4))
            self._metric_buttons[mid] = btn

        r_row = tk.Frame(sec5, bg=t.bg_card)
        r_row.pack(fill="x", pady=(0, 6))
        tk.Label(
            r_row, text="Poll Rate:", width=9, anchor="w", bg=t.bg_card, fg=t.text_secondary, font=font_spec(f, -1)
        ).pack(side="left")
        self._refresh_buttons.clear()
        for sec in (1.0, 2.0, 5.0, 10.0):
            btn = tk.Button(
                r_row,
                text=f"{int(sec)}s",
                command=lambda s=sec: self._set_refresh(s),
                bd=0,
                padx=9,
                pady=3,
                cursor="hand2",
                font=font_spec(f, -1, "bold", mono=True),
            )
            btn.pack(side="left", padx=(0, 4))
            self._refresh_buttons[sec] = btn

        c_row = tk.Frame(sec5, bg=t.bg_card)
        c_row.pack(fill="x")
        self._subagents_var.set(self.config.group_subagents)
        self._untagged_var.set(self.config.show_untagged)
        for var, label, cmd in (
            (self._subagents_var, "Group Subagents into Parent", self._toggle_subagents),
            (self._untagged_var, "Show Untagged / Legacy", self._toggle_untagged),
        ):
            tk.Checkbutton(
                c_row,
                text=label,
                variable=var,
                command=cmd,
                bg=t.bg_card,
                fg=t.text_secondary,
                selectcolor=t.bg_elevated,
                activebackground=t.bg_card,
                activeforeground=t.text_primary,
                font=font_spec(f, -1),
                bd=0,
                highlightthickness=0,
                cursor="hand2",
            ).pack(side="left", padx=(0, 12))

        # Footer buttons
        ftr = tk.Frame(body, bg=t.bg_root)
        ftr.pack(fill="x", pady=(10, 0))
        tk.Button(
            ftr,
            text="Reset Defaults",
            command=self._reset_defaults,
            bg=t.bg_pill,
            fg=t.text_secondary,
            activebackground=t.bg_hover,
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
            font=font_spec(f, -1, "bold"),
        ).pack(side="left")
        tk.Button(
            ftr,
            text="Done",
            command=self.close,
            bg=t.bg_pill_active,
            fg=t.accent_primary,
            activebackground=t.bg_hover,
            bd=0,
            padx=16,
            pady=5,
            cursor="hand2",
            font=font_spec(f, -1, "bold"),
        ).pack(side="right")

        self._sync_values()
        win.update_idletasks()
        if preserve_geometry:
            pos_part = preserve_geometry.split("+", 1)[1] if "+" in preserve_geometry else ""
            if pos_part:
                win.geometry(f"+{pos_part}")
        else:
            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            ww = win.winfo_reqwidth()
            wh = win.winfo_reqheight()
            win.geometry(f"+{max(20, (sw - ww) // 2)}+{max(20, (sh - wh) // 2)}")
        apply_win11_style(win, rounded=True, dark_mode=t.is_dark)

    def _section(
        self, parent: tk.Frame, t: ThemePalette, f: int, title: str
    ) -> tk.Frame:
        wrap = tk.Frame(
            parent,
            bg=t.bg_card,
            highlightbackground=t.border_subtle,
            highlightthickness=1,
            padx=12,
            pady=9,
        )
        wrap.pack(fill="x", pady=(0, 8))
        tk.Label(
            wrap, text=title, bg=t.bg_card, fg=t.text_muted, font=font_spec(f, -2, "bold")
        ).pack(anchor="w", pady=(0, 6))
        return wrap

    def _sync_values(self) -> None:
        if not self.is_open():
            return
        t = get_theme(self.config.theme)
        for mid, btn in self._mode_buttons.items():
            active = self.config.window_mode == mid
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
            )
        for k, card in self._theme_buttons.items():
            active = self.config.theme == k
            card.configure(
                highlightbackground=t.accent_primary if active else t.border_subtle
            )
        for cid, btn in self._widget_chart_buttons.items():
            active = self.config.widget_chart_type == cid
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
            )
        for cid, btn in self._detail_chart_buttons.items():
            active = self.config.chart_type == cid
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
            )
        for mid, btn in self._metric_buttons.items():
            active = self.config.metric_mode == mid
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
            )
        for sec, btn in self._refresh_buttons.items():
            active = abs(self.config.refresh_seconds - sec) < 0.1
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
            )
        if self._font_lbl is not None:
            self._font_lbl.configure(text=f"{self.config.font_size} pt")
        if self._opacity_lbl is not None:
            self._opacity_lbl.configure(text=f"{int(round(self.config.opacity * 100))}%")
        if IS_WINDOWS:
            self._autostart_var.set(is_windows_autostart_enabled())

    def _set_window_mode(self, mode: str) -> None:
        self.config.set_window_mode(mode)
        self.config.save()
        self._sync_values()
        self.on_apply(False, False)

    def _set_theme(self, theme_key: str) -> None:
        self.config.theme = theme_key
        self.config.save()
        self.on_apply(True, False)
        self.rebuild_if_open()

    def _step_font(self, delta: int) -> None:
        new_size = max(8, min(14, self.config.font_size + delta))
        if new_size != self.config.font_size:
            self.config.font_size = new_size
            self.config.save()
            self.on_apply(True, False)
            self.rebuild_if_open()

    def _on_opacity_slide(self, val_str: str) -> None:
        pct = max(45, min(100, int(float(val_str))))
        self.config.opacity = pct / 100.0
        self.config.save()
        if self._opacity_lbl is not None:
            self._opacity_lbl.configure(text=f"{pct}%")
        self.on_apply(False, False)

    def _set_widget_chart(self, chart: str) -> None:
        self.config.widget_chart_type = chart
        self.config.save()
        self._sync_values()
        self.on_apply(False, False)

    def _set_detail_chart(self, chart: str) -> None:
        self.config.chart_type = chart
        self.config.save()
        self._sync_values()
        self.on_apply(False, False)

    def _set_metric(self, mode: str) -> None:
        self.config.metric_mode = mode
        self.config.save()
        self._sync_values()
        self.on_apply(False, True)

    def _set_refresh(self, sec: float) -> None:
        self.config.refresh_seconds = sec
        self.config.save()
        self._sync_values()
        self.on_apply(False, True)

    def _toggle_subagents(self) -> None:
        self.config.group_subagents = bool(self._subagents_var.get())
        self.config.save()
        self.on_apply(False, True)

    def _toggle_untagged(self) -> None:
        self.config.show_untagged = bool(self._untagged_var.get())
        self.config.save()
        self.on_apply(False, True)

    def _toggle_autostart(self) -> None:
        wanted = bool(self._autostart_var.get())
        if self.on_set_autostart is not None:
            ok = self.on_set_autostart(wanted)
        else:
            ok = set_windows_autostart(wanted)
            if ok:
                self.config.start_with_windows = wanted
                self.config.save()
        if not ok:
            self._autostart_var.set(is_windows_autostart_enabled())

    def _reset_defaults(self) -> None:
        defaults = WidgetConfig()
        self.config.set_window_mode(defaults.window_mode)
        self.config.theme = defaults.theme
        self.config.font_size = defaults.font_size
        self.config.opacity = defaults.opacity
        self.config.chart_type = defaults.chart_type
        self.config.widget_chart_type = defaults.widget_chart_type
        self.config.metric_mode = defaults.metric_mode
        self.config.refresh_seconds = defaults.refresh_seconds
        self.config.group_subagents = defaults.group_subagents
        self.config.show_untagged = defaults.show_untagged
        self.config.save()
        self.on_apply(True, True)
        self.rebuild_if_open()
