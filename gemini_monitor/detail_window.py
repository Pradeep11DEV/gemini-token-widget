"""Detailed analytics view broken down by Session, Models, and Project."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, List, Optional, Tuple

from .charts import (
    ChartHitRegion,
    draw_hourly_bar_chart,
    draw_hourly_line_chart,
    draw_pie_or_donut_chart,
    hit_test,
)
from .config import WidgetConfig
from .models import (
    UsageSnapshot,
    WindowedMetrics,
    format_exact,
    format_model_name,
    format_tokens,
)
from .ui_theme import (
    HoverTooltip,
    ThemePalette,
    font_spec,
    get_model_color,
    get_theme,
)
from .win32_utils import apply_win11_style


def _configure_ttk_style(root: tk.Misc, t: ThemePalette, f: int) -> None:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    row_h = max(24, int(f * 3.0))
    style.layout(
        "Dark.Treeview.Heading",
        [
            ("Treeheading.cell", {"sticky": "nswe"}),
            (
                "Treeheading.border",
                {
                    "sticky": "nswe",
                    "children": [
                        (
                            "Treeheading.padding",
                            {
                                "sticky": "nswe",
                                "children": [("Treeheading.text", {"sticky": "we"})],
                            },
                        )
                    ],
                },
            ),
        ],
    )
    style.configure(
        "Dark.Treeview",
        background=t.bg_card,
        foreground=t.text_primary,
        fieldbackground=t.bg_card,
        borderwidth=0,
        rowheight=row_h,
        font=font_spec(f),
    )
    style.configure("Dark.Treeview.Item", padding=(6, 0))
    style.map(
        "Dark.Treeview",
        background=[("selected", t.bg_pill_active)],
        foreground=[("selected", t.accent_primary)],
    )
    style.configure(
        "Dark.Treeview.Heading",
        background=t.bg_elevated,
        foreground=t.text_secondary,
        borderwidth=0,
        relief="flat",
        font=font_spec(f, 0, "bold"),
        padding=(6, 6),
    )
    style.map(
        "Dark.Treeview.Heading",
        background=[("active", t.bg_hover)],
        foreground=[("active", t.text_primary)],
    )
    style.configure(
        "Dark.Vertical.TScrollbar",
        background=t.bg_elevated,
        troughcolor=t.bg_card,
        borderwidth=0,
        arrowsize=12,
    )


class DetailedAnalyticsWindow:
    """Interactive pop-out window showing detailed usage by Session, Models, and Project."""

    def __init__(
        self,
        parent: tk.Tk,
        config: WidgetConfig,
        on_config_changed: Callable[[], None],
        on_refresh_requested: Callable[[], None],
        on_open_settings: Optional[Callable[[], None]] = None,
    ) -> None:
        self.parent = parent
        self.config = config
        self.on_config_changed = on_config_changed
        self.on_refresh_requested = on_refresh_requested
        self.on_open_settings = on_open_settings

        self.win: Optional[tk.Toplevel] = None
        self.snapshot: Optional[UsageSnapshot] = None
        self.active_tab: str = "sessions"
        self.pie_window: str = "total"  # "total" | "today" | "last_x"
        self.search_var = tk.StringVar()
        self.sort_state: Dict[str, Tuple[str, bool]] = {
            "sessions": ("last_seen", True),
            "models": ("today", True),
            "projects": ("total", True),
        }
        self._selected_keys: Dict[str, Optional[str]] = {
            "sessions": None,
            "models": None,
            "projects": None,
        }

        self._tab_buttons: Dict[str, tk.Button] = {}
        self._metric_buttons: Dict[str, tk.Button] = {}
        self._chart_buttons: Dict[str, tk.Button] = {}
        self._scope_buttons: Dict[str, tk.Button] = {}
        self._pie_win_buttons: Dict[str, tk.Button] = {}
        self._trees: Dict[str, ttk.Treeview] = {}
        self._tree_columns: Dict[str, List[Tuple[str, str, int, str]]] = {}
        self._tree_frames: Dict[str, tk.Frame] = {}
        self._kpi_labels: Dict[str, tk.Label] = {}
        self._chart_canvas: Optional[tk.Canvas] = None
        self._chart_tooltip: Optional[HoverTooltip] = None
        self._chart_regions: List[ChartHitRegion] = []
        self._chart_title_lbl: Optional[tk.Label] = None
        self._chart_peak_lbl: Optional[tk.Label] = None
        self._pie_opts_frame: Optional[tk.Frame] = None
        self._inspector_title: Optional[tk.Label] = None
        self._inspector_subtitle: Optional[tk.Label] = None
        self._inspector_body: Optional[tk.Frame] = None
        self._hours_var = tk.StringVar(value=self._format_hours(config.last_hours))
        self._subagents_var = tk.BooleanVar(value=config.group_subagents)
        self._untagged_var = tk.BooleanVar(value=config.show_untagged)

    @staticmethod
    def _format_hours(val: float) -> str:
        return str(int(val)) if float(val).is_integer() else f"{val:g}"

    def is_open(self) -> bool:
        return self.win is not None and self.win.winfo_exists()

    def open_or_focus(
        self,
        snapshot: Optional[UsageSnapshot],
        tab: str = "sessions",
        select_key: Optional[str] = None,
    ) -> None:
        self.snapshot = snapshot
        if tab in ("sessions", "models", "projects"):
            self.active_tab = tab
        if select_key is not None:
            self._selected_keys[self.active_tab] = select_key

        if not self.is_open():
            self._build_window()
        else:
            self.win.deiconify()
            self.win.lift()
            self.win.focus_force()

        self._switch_tab(self.active_tab)
        if snapshot is not None:
            self.update_snapshot(snapshot)

    def rebuild_if_open(self) -> None:
        """Rebuild the window cleanly when theme or font size changes."""
        if not self.is_open():
            return
        geom = self.win.geometry()
        self.win.destroy()
        self.win = None
        self._build_window(preserve_geometry=geom)
        self._switch_tab(self.active_tab)
        if self.snapshot is not None:
            self.update_snapshot(self.snapshot)

    def close(self) -> None:
        if self.is_open():
            self._save_geometry()
            self.win.destroy()
            self.win = None

    def _save_geometry(self) -> None:
        if not self.is_open():
            return
        try:
            self.config.detail_width = max(760, self.win.winfo_width())
            self.config.detail_height = max(520, self.win.winfo_height())
            self.on_config_changed()
        except tk.TclError:
            pass

    def _build_window(self, preserve_geometry: Optional[str] = None) -> None:
        t = get_theme(self.config.theme)
        f = self.config.font_size

        win = tk.Toplevel(self.parent)
        self.win = win
        win.title("Gemini Token Usage — Detailed Analytics")
        win.configure(bg=t.bg_root)
        win.minsize(820, 560)

        if preserve_geometry:
            win.geometry(preserve_geometry)
        else:
            w = self.config.detail_width
            h = self.config.detail_height
            sw = win.winfo_screenwidth()
            sh = win.winfo_screenheight()
            x = max(20, (sw - w) // 2)
            y = max(20, (sh - h) // 2)
            win.geometry(f"{w}x{h}+{x}+{y}")

        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _e: self.close())

        _configure_ttk_style(win, t, f)
        apply_win11_style(win, rounded=True, dark_mode=t.is_dark)

        # Header / filter bar
        top = tk.Frame(win, bg=t.bg_card, padx=16, pady=12)
        top.pack(fill="x")

        title_row = tk.Frame(top, bg=t.bg_card)
        title_row.pack(fill="x")

        tk.Label(
            title_row,
            text="◆ GEMINI TOKEN ANALYTICS",
            bg=t.bg_card,
            fg=t.accent_primary,
            font=font_spec(f, 3, "bold"),
        ).pack(side="left")

        self._header_meta = tk.Label(
            title_row,
            text="",
            bg=t.bg_card,
            fg=t.text_secondary,
            font=font_spec(f),
        )
        self._header_meta.pack(side="left", padx=(12, 0))

        right_top = tk.Frame(title_row, bg=t.bg_card)
        right_top.pack(side="right")

        if self.on_open_settings is not None:
            s_btn = tk.Button(
                right_top,
                text="⚙ Customize",
                command=self.on_open_settings,
                bg=t.bg_pill,
                fg=t.text_primary,
                activebackground=t.bg_hover,
                activeforeground=t.accent_primary,
                bd=0,
                padx=10,
                pady=3,
                cursor="hand2",
                font=font_spec(f, -1, "bold"),
            )
            s_btn.pack(side="right", padx=(10, 0))
            HoverTooltip(s_btn, "Customize theme, font size, opacity, window mode & charts", theme=t)

        mode_box = tk.Frame(right_top, bg=t.bg_card)
        mode_box.pack(side="right")
        tk.Label(
            mode_box, text="Metric:", bg=t.bg_card, fg=t.text_muted, font=font_spec(f, -1)
        ).pack(side="left", padx=(0, 6))
        self._metric_buttons.clear()
        for mode_id, label, tip in (
            ("all", "All Tokens", "Input (Fresh) + Cache Read + Output"),
            ("new", "New (In+Out)", "Uncached Input + Output only"),
            ("output", "Output", "Generated Output tokens only"),
        ):
            btn = tk.Button(
                mode_box,
                text=label,
                command=lambda m=mode_id: self._set_metric_mode(m),
                bd=0,
                padx=10,
                pady=3,
                cursor="hand2",
                font=font_spec(f, -1, "bold"),
            )
            btn.pack(side="left", padx=2)
            HoverTooltip(btn, tip, theme=t)
            self._metric_buttons[mode_id] = btn

        # Controls row: Search + Last X Hours + Checkboxes
        ctrl_row = tk.Frame(top, bg=t.bg_card)
        ctrl_row.pack(fill="x", pady=(10, 0))

        search_wrap = tk.Frame(
            ctrl_row, bg=t.bg_panel, highlightbackground=t.border_outer, highlightthickness=1
        )
        search_wrap.pack(side="left", fill="x", expand=True, padx=(0, 12))
        tk.Label(
            search_wrap, text="⌕", bg=t.bg_panel, fg=t.text_muted, font=font_spec(f, 1)
        ).pack(side="left", padx=(8, 4))
        search_entry = tk.Entry(
            search_wrap,
            textvariable=self.search_var,
            bg=t.bg_panel,
            fg=t.text_primary,
            insertbackground=t.accent_primary,
            bd=0,
            font=font_spec(f),
        )
        search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        self.search_var.trace_add("write", lambda *_: self._render_tables())

        hrs_frame = tk.Frame(ctrl_row, bg=t.bg_panel, padx=8, pady=3)
        hrs_frame.pack(side="left", padx=(0, 10))
        tk.Label(
            hrs_frame, text="Last", bg=t.bg_panel, fg=t.text_secondary, font=font_spec(f)
        ).pack(side="left")
        hrs_entry = tk.Entry(
            hrs_frame,
            textvariable=self._hours_var,
            width=4,
            justify="center",
            bg=t.bg_elevated,
            fg=t.accent_primary,
            insertbackground=t.accent_primary,
            bd=0,
            font=font_spec(f, 0, "bold", mono=True),
        )
        hrs_entry.pack(side="left", padx=5)
        hrs_entry.bind("<Return>", lambda _e: self._apply_hours())
        hrs_entry.bind("<FocusOut>", lambda _e: self._apply_hours())
        tk.Label(
            hrs_frame, text="hours", bg=t.bg_panel, fg=t.text_secondary, font=font_spec(f)
        ).pack(side="left")

        for var, label, cmd in (
            (self._subagents_var, "Group Subagents", self._toggle_subagents),
            (self._untagged_var, "Show Untagged", self._toggle_untagged),
        ):
            chk = tk.Checkbutton(
                ctrl_row,
                text=label,
                variable=var,
                command=cmd,
                bg=t.bg_card,
                fg=t.text_secondary,
                selectcolor=t.bg_elevated,
                activebackground=t.bg_card,
                activeforeground=t.text_primary,
                font=font_spec(f),
                bd=0,
                highlightthickness=0,
                cursor="hand2",
            )
            chk.pack(side="left", padx=6)

        # KPI Strip + Interactive Multi-Mode Chart Row
        summary_row = tk.Frame(win, bg=t.bg_root, padx=16, pady=10)
        summary_row.pack(fill="x")

        kpi_grid = tk.Frame(summary_row, bg=t.bg_root)
        kpi_grid.pack(side="left", fill="y")

        self._kpi_labels.clear()
        for idx, (key, title, accent) in enumerate(
            [
                ("total", "TOTAL USAGE", t.accent_secondary),
                ("today", "TODAY'S USAGE", t.accent_primary),
                ("last_x", "LAST XH USAGE", t.accent_tertiary),
            ]
        ):
            card = tk.Frame(
                kpi_grid,
                bg=t.bg_card,
                highlightbackground=t.border_subtle,
                highlightthickness=1,
                padx=12,
                pady=8,
                width=max(150, int(f * 17.5)),
            )
            card.grid(row=0, column=idx, padx=(0, 8), sticky="nsew")
            card.grid_propagate(False)
            t_lbl = tk.Label(
                card, text=title, bg=t.bg_card, fg=t.text_muted, font=font_spec(f, -1, "bold")
            )
            t_lbl.pack(anchor="w")
            v_lbl = tk.Label(
                card, text="—", bg=t.bg_card, fg=accent, font=font_spec(f, 6, "bold", mono=True)
            )
            v_lbl.pack(anchor="w", pady=(2, 0))
            s_lbl = tk.Label(
                card, text="", bg=t.bg_card, fg=t.text_secondary, font=font_spec(f, -1)
            )
            s_lbl.pack(anchor="w")
            self._kpi_labels[f"{key}_title"] = t_lbl
            self._kpi_labels[f"{key}_val"] = v_lbl
            self._kpi_labels[f"{key}_sub"] = s_lbl

        # Interactive Graph Card (Bar / Line / Pie / Donut)
        chart_card = tk.Frame(
            summary_row,
            bg=t.bg_card,
            highlightbackground=t.border_subtle,
            highlightthickness=1,
            padx=10,
            pady=7,
        )
        chart_card.pack(side="left", fill="both", expand=True)

        chart_hdr = tk.Frame(chart_card, bg=t.bg_card)
        chart_hdr.pack(fill="x")
        self._chart_title_lbl = tk.Label(
            chart_hdr,
            text="GRAPH",
            bg=t.bg_card,
            fg=t.text_muted,
            font=font_spec(f, -1, "bold"),
        )
        self._chart_title_lbl.pack(side="left")

        # Graph switcher buttons right inside chart header
        chart_ctrl = tk.Frame(chart_hdr, bg=t.bg_card)
        chart_ctrl.pack(side="right")
        self._chart_buttons.clear()
        for cid, label in (
            ("bar", "Bar"),
            ("line", "Line"),
            ("pie", "Pie"),
            ("donut", "Donut"),
        ):
            btn = tk.Button(
                chart_ctrl,
                text=label,
                command=lambda c=cid: self._set_chart_type(c),
                bd=0,
                padx=7,
                pady=1,
                cursor="hand2",
                font=font_spec(f, -2, "bold"),
            )
            btn.pack(side="left", padx=1)
            self._chart_buttons[cid] = btn

        # Secondary bar for Pie/Donut scope + Peak readout
        sub_hdr = tk.Frame(chart_card, bg=t.bg_card)
        sub_hdr.pack(fill="x", pady=(2, 0))
        self._chart_peak_lbl = tk.Label(
            sub_hdr, text="", bg=t.bg_card, fg=t.text_secondary, font=font_spec(f, -2, mono=True)
        )
        self._chart_peak_lbl.pack(side="left")

        self._pie_opts_frame = tk.Frame(sub_hdr, bg=t.bg_card)
        self._scope_buttons.clear()
        for sid, slbl in (("models", "Models"), ("projects", "Projects")):
            b = tk.Button(
                self._pie_opts_frame,
                text=slbl,
                command=lambda s=sid: self._set_chart_scope(s),
                bd=0,
                padx=6,
                pady=1,
                cursor="hand2",
                font=font_spec(f, -2, "bold"),
            )
            b.pack(side="left", padx=1)
            self._scope_buttons[sid] = b

        tk.Label(
            self._pie_opts_frame, text="|", bg=t.bg_card, fg=t.border_outer, font=font_spec(f, -2)
        ).pack(side="left", padx=3)

        self._pie_win_buttons.clear()
        for wid, wlbl in (("total", "Total"), ("today", "Today"), ("last_x", "Xh")):
            b = tk.Button(
                self._pie_opts_frame,
                text=wlbl,
                command=lambda w=wid: self._set_pie_window(w),
                bd=0,
                padx=5,
                pady=1,
                cursor="hand2",
                font=font_spec(f, -2, "bold"),
            )
            b.pack(side="left", padx=1)
            self._pie_win_buttons[wid] = b

        self._chart_canvas = tk.Canvas(
            chart_card, height=82, bg=t.bg_card, highlightthickness=0, bd=0
        )
        self._chart_canvas.pack(fill="both", expand=True, pady=(4, 0))
        self._chart_canvas.bind("<Configure>", lambda _e: self._draw_chart())
        self._chart_canvas.bind("<Motion>", self._on_chart_hover)
        self._chart_tooltip = HoverTooltip(self._chart_canvas, "", delay_ms=80, theme=t)

        # Tab bar
        tab_bar = tk.Frame(win, bg=t.bg_root, padx=16)
        tab_bar.pack(fill="x")
        self._tab_buttons.clear()
        for tab_id, label in (
            ("sessions", "By Session"),
            ("models", "By Models"),
            ("projects", "By Project"),
        ):
            btn = tk.Button(
                tab_bar,
                text=label,
                command=lambda t_id=tab_id: self._switch_tab(t_id),
                bd=0,
                padx=16,
                pady=7,
                cursor="hand2",
                font=font_spec(f, 0, "bold"),
            )
            btn.pack(side="left", padx=(0, 6))
            self._tab_buttons[tab_id] = btn

        # Main Table Container + Inspector Split
        body = tk.Frame(win, bg=t.bg_root, padx=16, pady=8)
        body.pack(fill="both", expand=True)

        table_area = tk.Frame(
            body, bg=t.bg_card, highlightbackground=t.border_subtle, highlightthickness=1
        )
        table_area.pack(fill="both", expand=True)

        self._trees.clear()
        self._tree_columns.clear()
        self._tree_frames.clear()
        self._build_tree(
            table_area,
            "sessions",
            t,
            columns=[
                ("status", "State", 68, "center"),
                ("title", "Session", 250, "w"),
                ("project", "Project", 135, "w"),
                ("models", "Models", 150, "w"),
                ("turns", "Turns", 62, "e"),
                ("total", "Total", 86, "e"),
                ("today", "Today", 86, "e"),
                ("last_x", "Last Xh", 86, "e"),
                ("cache_pct", "Cache %", 70, "e"),
            ],
        )
        self._build_tree(
            table_area,
            "models",
            t,
            columns=[
                ("name", "Model Name", 220, "w"),
                ("raw_id", "Model ID", 170, "w"),
                ("sessions", "Sessions", 72, "e"),
                ("turns", "Turns", 68, "e"),
                ("total", "Total", 86, "e"),
                ("today", "Today", 86, "e"),
                ("last_x", "Last Xh", 86, "e"),
                ("input", "Fresh In", 84, "e"),
                ("cache", "Cache Read", 90, "e"),
                ("output", "Output", 82, "e"),
                ("cache_pct", "Cache %", 70, "e"),
            ],
        )
        self._build_tree(
            table_area,
            "projects",
            t,
            columns=[
                ("name", "Project", 180, "w"),
                ("path", "Workspace / Location", 260, "w"),
                ("sources", "Sources", 105, "w"),
                ("sessions", "Sessions", 70, "e"),
                ("turns", "Turns", 68, "e"),
                ("total", "Total", 86, "e"),
                ("today", "Today", 86, "e"),
                ("last_x", "Last Xh", 86, "e"),
                ("output", "Output", 80, "e"),
            ],
        )

        # Bottom Inspector Panel
        inspector = tk.Frame(
            body,
            bg=t.bg_panel,
            highlightbackground=t.border_outer,
            highlightthickness=1,
            padx=12,
            pady=10,
        )
        inspector.pack(fill="x", pady=(8, 0))
        insp_hdr = tk.Frame(inspector, bg=t.bg_panel)
        insp_hdr.pack(fill="x")
        self._inspector_title = tk.Label(
            insp_hdr,
            text="Select any row above to inspect breakdown",
            bg=t.bg_panel,
            fg=t.text_primary,
            font=font_spec(f, 1, "bold"),
        )
        self._inspector_title.pack(side="left")
        self._inspector_subtitle = tk.Label(
            insp_hdr,
            text="",
            bg=t.bg_panel,
            fg=t.text_secondary,
            font=font_spec(f, -1),
        )
        self._inspector_subtitle.pack(side="right")

        self._inspector_body = tk.Frame(inspector, bg=t.bg_panel)
        self._inspector_body.pack(fill="x", pady=(8, 0))

        self._refresh_button_styles()

    def _build_tree(
        self,
        parent: tk.Frame,
        tab_id: str,
        t: ThemePalette,
        columns: List[Tuple[str, str, int, str]],
    ) -> None:
        frame = tk.Frame(parent, bg=t.bg_card)
        col_ids = [c[0] for c in columns]
        tree = ttk.Treeview(
            frame,
            columns=col_ids,
            show="headings",
            style="Dark.Treeview",
            selectmode="browse",
        )
        vsb = ttk.Scrollbar(
            frame, orient="vertical", command=tree.yview, style="Dark.Vertical.TScrollbar"
        )
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self._tree_columns[tab_id] = list(columns)
        for cid, heading, width, anchor in columns:
            tree.heading(
                cid,
                text=heading,
                anchor=anchor,
                command=lambda tb=tab_id, c=cid: self._sort_by(tb, c),
            )
            tree.column(
                cid,
                width=width,
                minwidth=44,
                anchor=anchor,
                stretch=False,
            )

        tree.bind(
            "<Configure>",
            lambda e, tb=tab_id: self._fit_tree_columns(tb, e.width),
            add="+",
        )

        tree.tag_configure("odd", background=t.bg_card)
        tree.tag_configure("even", background=t.bg_row_alt)
        tree.tag_configure("live", background=t.live_row_bg, foreground=t.accent_primary)
        tree.bind("<<TreeviewSelect>>", lambda _e, tb=tab_id: self._on_tree_select(tb))

        self._trees[tab_id] = tree
        self._tree_frames[tab_id] = frame

    def _fit_tree_columns(self, tab_id: str, total_width: int) -> None:
        tree = self._trees.get(tab_id)
        cols = self._tree_columns.get(tab_id)
        if tree is None or not cols or total_width < 120:
            return
        avail = max(100, total_width - 2)
        base_sum = sum(w for _, _, w, _ in cols) or 1
        allocated = 0
        widths: List[int] = []
        for idx, (_cid, _h, base_w, _anc) in enumerate(cols):
            if idx == len(cols) - 1:
                cw = max(44, avail - allocated)
            else:
                cw = max(44, int(round(avail * (base_w / base_sum))))
                allocated += cw
            widths.append(cw)
        for (cid, _h, _bw, _anc), cw in zip(cols, widths):
            tree.column(cid, width=cw)

    def _update_tree_headings(self, tab_id: str) -> None:
        tree = self._trees.get(tab_id)
        cols = self._tree_columns.get(tab_id)
        if tree is None or not cols:
            return
        hrs_lbl = self._format_hours(
            self.snapshot.last_hours if self.snapshot else self.config.last_hours
        )
        sort_col, sort_desc = self.sort_state[tab_id]
        arrow = " ▾" if sort_desc else " ▴"
        for cid, heading, _w, anchor in cols:
            base = f"Last {hrs_lbl}h" if cid == "last_x" else heading
            label = f"{base}{arrow}" if cid == sort_col else base
            tree.heading(cid, text=label, anchor=anchor)

    def _refresh_button_styles(self) -> None:
        if not self.is_open():
            return
        t = get_theme(self.config.theme)
        for tid, btn in self._tab_buttons.items():
            active = tid == self.active_tab
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_card,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
                activeforeground=t.text_primary,
            )
        for mid, btn in self._metric_buttons.items():
            active = mid == self.config.metric_mode
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
                activeforeground=t.text_primary,
            )
        for cid, btn in self._chart_buttons.items():
            active = cid == self.config.chart_type
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
                activeforeground=t.text_primary,
            )
        for sid, btn in self._scope_buttons.items():
            active = sid == self.config.chart_scope
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
            )
        for wid, btn in self._pie_win_buttons.items():
            active = wid == self.pie_window
            btn.configure(
                bg=t.bg_pill_active if active else t.bg_pill,
                fg=t.accent_primary if active else t.text_secondary,
                activebackground=t.bg_hover,
            )

        if self._pie_opts_frame is not None:
            if self.config.chart_type in ("pie", "donut"):
                if not self._pie_opts_frame.winfo_ismapped():
                    self._pie_opts_frame.pack(side="right")
            else:
                if self._pie_opts_frame.winfo_ismapped():
                    self._pie_opts_frame.pack_forget()

    def _switch_tab(self, tab_id: str) -> None:
        self.active_tab = tab_id
        for tid, frm in self._tree_frames.items():
            if tid == tab_id:
                frm.pack(fill="both", expand=True)
            else:
                frm.pack_forget()
        self._refresh_button_styles()
        self._render_inspector()

    def _set_chart_type(self, chart_type: str) -> None:
        self.config.chart_type = chart_type
        self.on_config_changed()
        self._refresh_button_styles()
        self._draw_chart()

    def _set_chart_scope(self, scope: str) -> None:
        self.config.chart_scope = scope
        self.on_config_changed()
        self._refresh_button_styles()
        self._draw_chart()

    def _set_pie_window(self, win_key: str) -> None:
        self.pie_window = win_key
        self._refresh_button_styles()
        self._draw_chart()

    def _set_metric_mode(self, mode: str) -> None:
        if mode != self.config.metric_mode:
            self.config.metric_mode = mode
            self.on_config_changed()
            self.on_refresh_requested()
        self._refresh_button_styles()

    def _apply_hours(self) -> None:
        try:
            val = float(self._hours_var.get().strip())
        except ValueError:
            self._hours_var.set(self._format_hours(self.config.last_hours))
            return
        val = max(0.25, min(720.0, val))
        self._hours_var.set(self._format_hours(val))
        if abs(val - self.config.last_hours) > 1e-6:
            self.config.last_hours = val
            self.on_config_changed()
            self.on_refresh_requested()

    def _toggle_subagents(self) -> None:
        self.config.group_subagents = bool(self._subagents_var.get())
        self.on_config_changed()
        self.on_refresh_requested()

    def _toggle_untagged(self) -> None:
        self.config.show_untagged = bool(self._untagged_var.get())
        self.on_config_changed()
        self.on_refresh_requested()

    def _sort_by(self, tab_id: str, col_id: str) -> None:
        cur_col, cur_desc = self.sort_state[tab_id]
        if cur_col == col_id:
            self.sort_state[tab_id] = (col_id, not cur_desc)
        else:
            self.sort_state[tab_id] = (col_id, col_id not in ("title", "name", "raw_id", "project", "path"))
        self._update_tree_headings(tab_id)
        self._render_tables()

    def update_snapshot(self, snapshot: UsageSnapshot) -> None:
        self.snapshot = snapshot
        if not self.is_open():
            return

        hrs_lbl = self._format_hours(snapshot.last_hours)
        if self._hours_var.get() != hrs_lbl and self.win.focus_get() is None:
            self._hours_var.set(hrs_lbl)
        self._subagents_var.set(self.config.group_subagents)
        self._untagged_var.set(self.config.show_untagged)
        self._refresh_button_styles()

        mode = snapshot.metric_mode
        local_ts = snapshot.generated_at.astimezone().strftime("%H:%M:%S")
        self._header_meta.configure(
            text=f"{len(snapshot.sessions)} sessions · {len(snapshot.models)} models · {len(snapshot.projects)} projects · Updated {local_ts}"
        )

        self._kpi_labels["last_x_title"].configure(text=f"LAST {hrs_lbl.upper()}H USAGE")
        for key, bucket in (
            ("total", snapshot.overall.total),
            ("today", snapshot.overall.today),
            ("last_x", snapshot.overall.last_x),
        ):
            self._kpi_labels[f"{key}_val"].configure(text=format_tokens(bucket.total(mode)))
            self._kpi_labels[f"{key}_sub"].configure(
                text=f"{bucket.turns:,} turns · {bucket.cache_hit_ratio:.0f}% cached"
            )

        for tid in ("sessions", "models", "projects"):
            self._update_tree_headings(tid)

        self._draw_chart()
        self._render_tables()
        self._render_inspector()

    def _draw_chart(self) -> None:
        canvas = self._chart_canvas
        snap = self.snapshot
        if canvas is None or snap is None or not self.is_open():
            return
        t = get_theme(self.config.theme)
        f = self.config.font_size
        ctype = self.config.chart_type

        if ctype in ("bar", "line"):
            buckets = snap.hourly_buckets
            max_val = max((b.total for b in buckets), default=0)
            if self._chart_title_lbl is not None:
                self._chart_title_lbl.configure(
                    text="HOURLY TOKEN ACTIVITY (LAST 24H BY MODEL)"
                    if ctype == "bar"
                    else "HOURLY TOKEN VELOCITY (LAST 24H TREND)"
                )
            if self._chart_peak_lbl is not None:
                self._chart_peak_lbl.configure(
                    text=f"Peak/hr: {format_tokens(max_val)}" if max_val > 0 else "No activity in 24h"
                )
            if ctype == "bar":
                self._chart_regions = draw_hourly_bar_chart(canvas, buckets, t, base_font=f)
            else:
                self._chart_regions = draw_hourly_line_chart(canvas, buckets, t, base_font=f)
            return

        # Pie or Donut chart (by Models or by Projects)
        mode = snap.metric_mode
        scope = self.config.chart_scope
        win_key = self.pie_window
        hrs_lbl = self._format_hours(snap.last_hours)
        win_title = {"total": "Total", "today": "Today", "last_x": f"Last {hrs_lbl}h"}[win_key]
        if self._chart_title_lbl is not None:
            self._chart_title_lbl.configure(
                text=f"SHARE BY {'MODEL' if scope == 'models' else 'PROJECT'} ({win_title.upper()})"
            )

        slices: List[Tuple[str, int, str]] = []
        if scope == "models":
            for m in snap.models:
                bucket = getattr(m.metrics, win_key)
                slices.append((m.display_name, bucket.total(mode), get_model_color(m.model_id, t)))
        else:
            proj_palette = [
                t.accent_primary,
                t.accent_secondary,
                t.accent_tertiary,
                t.accent_amber,
                t.accent_rose,
                "#38BDF8",
            ]
            for idx, p in enumerate(snap.projects):
                bucket = getattr(p.metrics, win_key)
                slices.append(
                    (p.project_name, bucket.total(mode), proj_palette[idx % len(proj_palette)])
                )

        tot = sum(v for _, v, _ in slices)
        if self._chart_peak_lbl is not None:
            self._chart_peak_lbl.configure(text=f"{win_title}: {format_tokens(tot)}")
        self._chart_regions = draw_pie_or_donut_chart(
            canvas,
            slices,
            t,
            donut=(ctype == "donut"),
            base_font=f,
            show_legend=True,
            center_label=format_tokens(tot),
        )

    def _on_chart_hover(self, event) -> None:
        if not self._chart_tooltip:
            return
        self._chart_tooltip.set_text(hit_test(self._chart_regions, event.x, event.y))

    def _render_tables(self) -> None:
        snap = self.snapshot
        if snap is None or not self.is_open():
            return
        query = self.search_var.get().strip().lower()
        mode = snap.metric_mode

        # 1. Sessions Tree
        s_tree = self._trees["sessions"]
        s_rows = []
        for s in snap.sessions:
            model_names = ", ".join(
                format_model_name(mid) for mid in s.models_used.keys()
            )
            if query and not any(
                query in text.lower()
                for text in (s.title, s.project_name, s.project_path, model_names, s.session_id)
            ):
                continue
            s_rows.append(s)

        scol, sdesc = self.sort_state["sessions"]
        s_key_map = {
            "status": lambda x: (1 if x.is_active else 0, x.last_seen.timestamp() if x.last_seen else 0.0),
            "title": lambda x: x.title.lower(),
            "project": lambda x: x.project_name.lower(),
            "models": lambda x: len(x.models_used),
            "turns": lambda x: x.metrics.total.turns,
            "total": lambda x: x.metrics.total.total(mode),
            "today": lambda x: x.metrics.today.total(mode),
            "last_x": lambda x: x.metrics.last_x.total(mode),
            "cache_pct": lambda x: x.metrics.total.cache_hit_ratio,
            "last_seen": lambda x: (1 if x.is_active else 0, x.last_seen.timestamp() if x.last_seen else 0.0),
        }
        s_rows.sort(key=s_key_map.get(scol, s_key_map["last_seen"]), reverse=sdesc)
        self._populate_tree(
            s_tree,
            "sessions",
            [
                (
                    s.session_id,
                    (
                        "● LIVE" if s.is_active else ("CLI" if s.source == "gemini-cli" else "Idle"),
                        f"{s.title}" + (f" (+{s.subagent_count} sub)" if s.subagent_count else ""),
                        s.project_name,
                        ", ".join(format_model_name(m) for m in list(s.models_used.keys())[:2])
                        + (f" +{len(s.models_used)-2}" if len(s.models_used) > 2 else ""),
                        f"{s.metrics.total.turns:,}",
                        format_tokens(s.metrics.total.total(mode)),
                        format_tokens(s.metrics.today.total(mode)),
                        format_tokens(s.metrics.last_x.total(mode)),
                        f"{s.metrics.total.cache_hit_ratio:.0f}%",
                    ),
                    "live" if s.is_active else None,
                )
                for s in s_rows
            ],
        )

        # 2. Models Tree
        m_tree = self._trees["models"]
        m_rows = [
            m
            for m in snap.models
            if not query or query in m.display_name.lower() or query in m.model_id.lower()
        ]
        mcol, mdesc = self.sort_state["models"]
        m_key_map = {
            "name": lambda x: x.display_name.lower(),
            "raw_id": lambda x: x.model_id.lower(),
            "sessions": lambda x: len(x.session_ids),
            "turns": lambda x: x.metrics.total.turns,
            "total": lambda x: x.metrics.total.total(mode),
            "today": lambda x: x.metrics.today.total(mode),
            "last_x": lambda x: x.metrics.last_x.total(mode),
            "input": lambda x: x.metrics.total.input_tokens,
            "cache": lambda x: x.metrics.total.cache_read_tokens,
            "output": lambda x: x.metrics.total.output_tokens,
            "cache_pct": lambda x: x.metrics.total.cache_hit_ratio,
        }
        m_rows.sort(key=m_key_map.get(mcol, m_key_map["today"]), reverse=mdesc)
        self._populate_tree(
            m_tree,
            "models",
            [
                (
                    m.model_id,
                    (
                        m.display_name,
                        m.model_id,
                        f"{len(m.session_ids):,}",
                        f"{m.metrics.total.turns:,}",
                        format_tokens(m.metrics.total.total(mode)),
                        format_tokens(m.metrics.today.total(mode)),
                        format_tokens(m.metrics.last_x.total(mode)),
                        format_tokens(m.metrics.total.input_tokens),
                        format_tokens(m.metrics.total.cache_read_tokens),
                        format_tokens(m.metrics.total.output_tokens),
                        f"{m.metrics.total.cache_hit_ratio:.0f}%",
                    ),
                    None,
                )
                for m in m_rows
            ],
        )

        # 3. Projects Tree
        p_tree = self._trees["projects"]
        p_rows = [
            p
            for p in snap.projects
            if not query
            or query in p.project_name.lower()
            or query in p.project_path.lower()
        ]
        pcol, pdesc = self.sort_state["projects"]
        p_key_map = {
            "name": lambda x: x.project_name.lower(),
            "path": lambda x: x.project_path.lower(),
            "sources": lambda x: ",".join(sorted(x.source_types)),
            "sessions": lambda x: len(x.session_ids),
            "turns": lambda x: x.metrics.total.turns,
            "total": lambda x: x.metrics.total.total(mode),
            "today": lambda x: x.metrics.today.total(mode),
            "last_x": lambda x: x.metrics.last_x.total(mode),
            "output": lambda x: x.metrics.total.output_tokens,
        }
        p_rows.sort(key=p_key_map.get(pcol, p_key_map["total"]), reverse=pdesc)
        self._populate_tree(
            p_tree,
            "projects",
            [
                (
                    p.project_key,
                    (
                        p.project_name,
                        p.project_path,
                        ", ".join(sorted(p.source_types)),
                        f"{len(p.session_ids):,}",
                        f"{p.metrics.total.turns:,}",
                        format_tokens(p.metrics.total.total(mode)),
                        format_tokens(p.metrics.today.total(mode)),
                        format_tokens(p.metrics.last_x.total(mode)),
                        format_tokens(p.metrics.total.output_tokens),
                    ),
                    None,
                )
                for p in p_rows
            ],
        )

    def _populate_tree(
        self,
        tree: ttk.Treeview,
        tab_id: str,
        rows: List[Tuple[str, Tuple[str, ...], Optional[str]]],
    ) -> None:
        tree.delete(*tree.get_children())
        wanted_sel = self._selected_keys.get(tab_id)
        for idx, (iid, vals, override_tag) in enumerate(rows):
            tag = override_tag or ("even" if idx % 2 == 0 else "odd")
            tree.insert("", "end", iid=iid, values=vals, tags=(tag,))
        if wanted_sel and tree.exists(wanted_sel):
            tree.selection_set(wanted_sel)
            tree.see(wanted_sel)
        elif rows:
            first_iid = rows[0][0]
            tree.selection_set(first_iid)
            self._selected_keys[tab_id] = first_iid

    def _on_tree_select(self, tab_id: str) -> None:
        tree = self._trees.get(tab_id)
        if tree is None:
            return
        sel = tree.selection()
        if sel:
            self._selected_keys[tab_id] = sel[0]
            if tab_id == self.active_tab:
                self._render_inspector()

    def _render_inspector(self) -> None:
        if not self.is_open() or self._inspector_body is None:
            return
        for child in self._inspector_body.winfo_children():
            child.destroy()

        snap = self.snapshot
        if snap is None:
            return
        t = get_theme(self.config.theme)
        f = self.config.font_size
        mode = snap.metric_mode
        sel_key = self._selected_keys.get(self.active_tab)

        if self.active_tab == "sessions":
            session = next((s for s in snap.sessions if s.session_id == sel_key), None)
            if session is None:
                self._inspector_title.configure(text="No matching session selected")
                self._inspector_subtitle.configure(text="")
                return
            self._inspector_title.configure(text=f"Session: {session.title}")
            last_str = (
                session.last_seen.astimezone().strftime("%Y-%m-%d %H:%M:%S")
                if session.last_seen
                else "—"
            )
            self._inspector_subtitle.configure(
                text=f"ID: {session.session_id[:12]}… · Project: {session.project_name} · Last: {last_str}"
            )
            self._render_breakdown_chips(
                self._inspector_body,
                t,
                f,
                "Models Used in Session",
                [
                    (format_model_name(k), get_model_color(k, t), v)
                    for k, v in session.models_used.items()
                ],
                mode,
            )
            if len(session.subagent_breakdown) > 1:
                self._render_breakdown_chips(
                    self._inspector_body,
                    t,
                    f,
                    "Agent / Subagent Split",
                    [
                        (k, t.accent_primary if k == "Main Agent" else t.accent_amber, v)
                        for k, v in session.subagent_breakdown.items()
                    ],
                    mode,
                )

        elif self.active_tab == "models":
            model = next((m for m in snap.models if m.model_id == sel_key), None)
            if model is None:
                self._inspector_title.configure(text="No matching model selected")
                self._inspector_subtitle.configure(text="")
                return
            self._inspector_title.configure(text=f"Model: {model.display_name}")
            self._inspector_subtitle.configure(
                text=f"Raw ID: {model.model_id} · Used in {len(model.session_ids)} sessions across {len(model.project_names)} projects"
            )
            b = model.metrics.total
            self._render_exact_kv_row(
                self._inspector_body,
                t,
                f,
                [
                    ("Fresh Input", format_exact(b.input_tokens), t.accent_secondary),
                    ("Cache Read", format_exact(b.cache_read_tokens), t.accent_primary),
                    ("Output", format_exact(b.output_tokens), t.accent_amber),
                    ("Cache Hit Rate", f"{b.cache_hit_ratio:.1f}%", t.accent_tertiary),
                    ("Total Turns", f"{b.turns:,}", t.text_primary),
                ],
            )
            top_sessions = [
                (s.title, get_model_color(model.model_id, t), s.models_used[model.model_id])
                for s in snap.sessions
                if model.model_id in s.models_used
            ][:6]
            self._render_breakdown_chips(
                self._inspector_body, t, f, "Top Sessions Using This Model", top_sessions, mode
            )

        elif self.active_tab == "projects":
            proj = next((p for p in snap.projects if p.project_key == sel_key), None)
            if proj is None:
                self._inspector_title.configure(text="No matching project selected")
                self._inspector_subtitle.configure(text="")
                return
            self._inspector_title.configure(text=f"Project: {proj.project_name}")
            self._inspector_subtitle.configure(
                text=f"Location: {proj.project_path} · {len(proj.session_ids)} sessions"
            )
            self._render_breakdown_chips(
                self._inspector_body,
                t,
                f,
                "Models Used in Project",
                [
                    (format_model_name(k), get_model_color(k, t), v)
                    for k, v in proj.models_used.items()
                ],
                mode,
            )
            proj_sessions = [
                (s.title, t.accent_primary if s.is_active else t.accent_secondary, s.metrics)
                for s in snap.sessions
                if s.session_id in proj.session_ids
            ][:6]
            self._render_breakdown_chips(
                self._inspector_body, t, f, "Recent Sessions in Project", proj_sessions, mode
            )

    def _render_exact_kv_row(
        self,
        parent: tk.Frame,
        t: ThemePalette,
        f: int,
        items: List[Tuple[str, str, str]],
    ) -> None:
        row = tk.Frame(parent, bg=t.bg_panel)
        row.pack(fill="x", pady=(0, 6))
        for label, val, color in items:
            pill = tk.Frame(row, bg=t.bg_elevated, padx=10, pady=4)
            pill.pack(side="left", padx=(0, 8))
            tk.Label(
                pill, text=label, bg=t.bg_elevated, fg=t.text_muted, font=font_spec(f, -1)
            ).pack(side="left", padx=(0, 6))
            tk.Label(
                pill, text=val, bg=t.bg_elevated, fg=color, font=font_spec(f, 0, "bold", mono=True)
            ).pack(side="left")

    def _render_breakdown_chips(
        self,
        parent: tk.Frame,
        t: ThemePalette,
        f: int,
        heading: str,
        items: List[Tuple[str, str, WindowedMetrics]],
        mode: str,
    ) -> None:
        if not items:
            return
        wrap = tk.Frame(parent, bg=t.bg_panel)
        wrap.pack(fill="x", pady=(0, 4))
        tk.Label(
            wrap, text=heading, bg=t.bg_panel, fg=t.text_muted, font=font_spec(f, -1, "bold")
        ).pack(anchor="w", pady=(0, 3))

        chips_row = tk.Frame(wrap, bg=t.bg_panel)
        chips_row.pack(fill="x")
        items_sorted = sorted(items, key=lambda x: x[2].total.total(mode), reverse=True)
        for label, color, wm in items_sorted[:5]:
            chip = tk.Frame(
                chips_row,
                bg=t.bg_card,
                highlightbackground=t.border_subtle,
                highlightthickness=1,
                padx=9,
                pady=4,
            )
            chip.pack(side="left", padx=(0, 6))
            dot = tk.Label(chip, text="●", bg=t.bg_card, fg=color, font=font_spec(f, -1))
            dot.pack(side="left", padx=(0, 4))
            short = (label[:28] + "…") if len(label) > 29 else label
            name_lbl = tk.Label(chip, text=short, bg=t.bg_card, fg=t.text_primary, font=font_spec(f, -1))
            name_lbl.pack(side="left", padx=(0, 6))
            val_lbl = tk.Label(
                chip,
                text=f"{format_tokens(wm.total.total(mode))} (Today {format_tokens(wm.today.total(mode))})",
                bg=t.bg_card,
                fg=t.text_secondary,
                font=font_spec(f, -1, mono=True),
            )
            val_lbl.pack(side="left")
            tip = HoverTooltip(
                chip,
                f"{label}\n"
                f"Total: {format_exact(wm.total.total(mode))} ({wm.total.turns:,} turns)\n"
                f"Today: {format_exact(wm.today.total(mode))}\n"
                f"Last Xh: {format_exact(wm.last_x.total(mode))}\n"
                f"In: {format_exact(wm.total.input_tokens)} | Cache: {format_exact(wm.total.cache_read_tokens)} | Out: {format_exact(wm.total.output_tokens)}",
                theme=t,
            )
            for child in (dot, name_lbl, val_lbl):
                tip.attach(child)
