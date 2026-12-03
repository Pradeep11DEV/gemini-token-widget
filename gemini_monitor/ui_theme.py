"""Multi-theme palettes, dynamic font scaling, and dark/light tooltips."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, Optional, Tuple

if TYPE_CHECKING:
    import tkinter as tk


FONT_FAMILY = "Segoe UI"
FONT_MONO = "Consolas"


@dataclass(frozen=True)
class ThemePalette:
    key: str
    label: str
    is_dark: bool
    bg_root: str
    bg_card: str
    bg_panel: str
    bg_elevated: str
    bg_hover: str
    bg_row_alt: str
    bg_pill: str
    bg_pill_active: str
    border_outer: str
    border_subtle: str
    text_primary: str
    text_secondary: str
    text_muted: str
    accent_primary: str
    accent_secondary: str
    accent_tertiary: str
    accent_amber: str
    accent_rose: str
    live_row_bg: str


THEMES: Dict[str, ThemePalette] = {
    "obsidian": ThemePalette(
        key="obsidian",
        label="Obsidian Cyan",
        is_dark=True,
        bg_root="#0B0F17",
        bg_card="#111827",
        bg_panel="#151E2E",
        bg_elevated="#1A2538",
        bg_hover="#213049",
        bg_row_alt="#0E1420",
        bg_pill="#162235",
        bg_pill_active="#0E3A4D",
        border_outer="#24324A",
        border_subtle="#1E293B",
        text_primary="#F1F5F9",
        text_secondary="#94A3B8",
        text_muted="#64748B",
        accent_primary="#00E5FF",
        accent_secondary="#A78BFA",
        accent_tertiary="#10B981",
        accent_amber="#F59E0B",
        accent_rose="#FB7185",
        live_row_bg="#0D262B",
    ),
    "midnight": ThemePalette(
        key="midnight",
        label="Midnight Violet",
        is_dark=True,
        bg_root="#090A14",
        bg_card="#121324",
        bg_panel="#181A30",
        bg_elevated="#202340",
        bg_hover="#292D52",
        bg_row_alt="#0F101E",
        bg_pill="#1B1E38",
        bg_pill_active="#31245C",
        border_outer="#323561",
        border_subtle="#232645",
        text_primary="#F5F3FF",
        text_secondary="#A5B4FC",
        text_muted="#6E75A8",
        accent_primary="#C084FC",
        accent_secondary="#38BDF8",
        accent_tertiary="#34D399",
        accent_amber="#FBBF24",
        accent_rose="#F472B6",
        live_row_bg="#241942",
    ),
    "emerald": ThemePalette(
        key="emerald",
        label="Emerald Matrix",
        is_dark=True,
        bg_root="#07100E",
        bg_card="#0D1916",
        bg_panel="#12221E",
        bg_elevated="#172C27",
        bg_hover="#1E3A33",
        bg_row_alt="#0A1412",
        bg_pill="#12241F",
        bg_pill_active="#0D4232",
        border_outer="#1F4238",
        border_subtle="#162E27",
        text_primary="#ECFDF5",
        text_secondary="#9CA3AF",
        text_muted="#5C7A70",
        accent_primary="#10B981",
        accent_secondary="#22D3EE",
        accent_tertiary="#34D399",
        accent_amber="#F59E0B",
        accent_rose="#FB7185",
        live_row_bg="#0C3025",
    ),
    "slate": ThemePalette(
        key="slate",
        label="Solarized Slate",
        is_dark=True,
        bg_root="#0F172A",
        bg_card="#1E293B",
        bg_panel="#243247",
        bg_elevated="#2C3D55",
        bg_hover="#334766",
        bg_row_alt="#182234",
        bg_pill="#243247",
        bg_pill_active="#1E4466",
        border_outer="#3B4E6B",
        border_subtle="#2B3B54",
        text_primary="#F8FAFC",
        text_secondary="#CBD5E1",
        text_muted="#7D8FA8",
        accent_primary="#38BDF8",
        accent_secondary="#F59E0B",
        accent_tertiary="#2DD4BF",
        accent_amber="#FBBF24",
        accent_rose="#FB7185",
        live_row_bg="#16344A",
    ),
    "light": ThemePalette(
        key="light",
        label="Light Frost",
        is_dark=False,
        bg_root="#EEF2F6",
        bg_card="#FFFFFF",
        bg_panel="#F8FAFC",
        bg_elevated="#E2E8F0",
        bg_hover="#E8EEF5",
        bg_row_alt="#F6F8FB",
        bg_pill="#E2E8F0",
        bg_pill_active="#D1ECFA",
        border_outer="#CBD5E1",
        border_subtle="#E2E8F0",
        text_primary="#0F172A",
        text_secondary="#475569",
        text_muted="#64748B",
        accent_primary="#0284C7",
        accent_secondary="#7C3AED",
        accent_tertiary="#059669",
        accent_amber="#D97706",
        accent_rose="#E11D48",
        live_row_bg="#DCFCE7",
    ),
}


def get_theme(name: str) -> ThemePalette:
    return THEMES.get(name, THEMES["obsidian"])


def font_spec(
    base_size: int,
    delta: int = 0,
    weight: str = "",
    mono: bool = False,
) -> Tuple[str, ...]:
    """Return a Tkinter font tuple scaled relative to base_size."""
    family = FONT_MONO if mono else FONT_FAMILY
    size = max(6, int(base_size) + int(delta))
    if weight:
        return (family, size, weight)
    return (family, size)


def get_model_color(model_id: str, theme: Optional[ThemePalette] = None) -> str:
    """Return a distinct consistent accent color for a Gemini model."""
    low = (model_id or "").lower()
    is_light = theme is not None and not theme.is_dark
    if "hydrogen" in low:
        if "tiered" in low:
            return "#9333EA" if is_light else "#C084FC"
        return "#7C3AED" if is_light else "#A78BFA"
    if "ultra" in low:
        return "#D97706" if is_light else "#F59E0B"
    if "pro" in low:
        return "#059669" if is_light else "#10B981"
    if "flash" in low:
        if "high" in low:
            return "#0284C7" if is_light else "#38BDF8"
        if "tiered" in low:
            return "#0891B2" if is_light else "#22D3EE"
        return "#0EA5E9" if is_light else "#00E5FF"
    if "lite" in low:
        return "#0D9488" if is_light else "#2DD4BF"
    if "untagged" in low or "legacy" in low:
        return "#64748B"
    palette = (
        ["#0284C7", "#7C3AED", "#059669", "#D97706", "#E11D48", "#0D9488"]
        if is_light
        else ["#00E5FF", "#A78BFA", "#10B981", "#38BDF8", "#F59E0B", "#FB7185"]
    )
    idx = sum(ord(ch) for ch in low) % len(palette)
    return palette[idx]


class HoverTooltip:
    """Crisp floating tooltip attached to any Tk widget, supporting theme changes."""

    def __init__(
        self,
        widget: tk.Widget,
        text: str = "",
        delay_ms: int = 320,
        theme: Optional[ThemePalette] = None,
    ) -> None:
        import tkinter as tk

        self._tk = tk
        self.widget = widget
        self.text = text
        self.delay_ms = delay_ms
        self.theme = theme or get_theme("obsidian")
        self._after_id: Optional[str] = None
        self._hide_after_id: Optional[str] = None
        self._tip_win: Optional[tk.Toplevel] = None
        self._tip_label: Optional[tk.Label] = None
        self.attach(widget)

    def attach(self, widget: tk.Widget) -> None:
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._schedule_hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def set_theme(self, theme: ThemePalette) -> None:
        self.theme = theme

    def set_text(self, text: str) -> None:
        if text == self.text:
            return
        self.text = text
        if not text:
            self._hide()
            return
        if self._tip_win is not None and self._tip_label is not None:
            try:
                self._tip_label.configure(text=text)
                self._reposition()
            except self._tk.TclError:
                pass

    def _reposition(self) -> None:
        if self._tip_win is None:
            return
        x = self.widget.winfo_pointerx() + 14
        y = self.widget.winfo_pointery() + 18
        self._tip_win.update_idletasks()
        sw = self._tip_win.winfo_screenwidth()
        sh = self._tip_win.winfo_screenheight()
        w = self._tip_win.winfo_reqwidth()
        h = self._tip_win.winfo_reqheight()
        x = min(x, max(8, sw - w - 12))
        y = min(y, max(8, sh - h - 12))
        self._tip_win.wm_geometry(f"+{x}+{y}")

    def _schedule(self, _event=None) -> None:
        if self._hide_after_id is not None:
            try:
                self.widget.after_cancel(self._hide_after_id)
            except self._tk.TclError:
                pass
            self._hide_after_id = None
        if self._tip_win is not None:
            return
        self._cancel()
        if not self.text:
            return
        self._after_id = self.widget.after(self.delay_ms, self._show)

    def _schedule_hide(self, _event=None) -> None:
        self._cancel()
        if self._hide_after_id is not None:
            try:
                self.widget.after_cancel(self._hide_after_id)
            except self._tk.TclError:
                pass
        self._hide_after_id = self.widget.after(40, self._hide)

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except self._tk.TclError:
                pass
            self._after_id = None

    def _show(self) -> None:
        if not self.text or self._tip_win is not None:
            return
        tk = self._tk
        try:
            _ = self.widget.winfo_pointerx()
        except tk.TclError:
            return
        t = self.theme
        tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_attributes("-topmost", True)
        tw.configure(bg=t.border_outer, padx=1, pady=1)
        frame = tk.Frame(tw, bg=t.bg_panel, padx=10, pady=6)
        frame.pack(fill="both", expand=True)
        lbl = tk.Label(
            frame,
            text=self.text,
            justify="left",
            bg=t.bg_panel,
            fg=t.text_primary,
            font=(FONT_FAMILY, 9),
        )
        lbl.pack()
        self._tip_win = tw
        self._tip_label = lbl
        self._reposition()

    def _hide(self, _event=None) -> None:
        self._cancel()
        if self._hide_after_id is not None:
            try:
                self.widget.after_cancel(self._hide_after_id)
            except self._tk.TclError:
                pass
            self._hide_after_id = None
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except self._tk.TclError:
                pass
            self._tip_win = None
            self._tip_label = None
