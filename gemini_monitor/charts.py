"""Reusable Tkinter Canvas chart renderers (Bar, Line, Pie, Donut) with hit-testing."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from .models import HourlyBucket, format_exact, format_model_name, format_tokens
from .ui_theme import FONT_FAMILY, FONT_MONO, ThemePalette, font_spec, get_model_color

if TYPE_CHECKING:
    import tkinter as tk


@dataclass
class ChartHitRegion:
    """Interactive hit region for chart hover tooltips."""

    kind: str  # "rect" | "wedge"
    tooltip: str
    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0
    cx: float = 0.0
    cy: float = 0.0
    r_inner: float = 0.0
    r_outer: float = 0.0
    start_deg: float = 0.0
    extent_deg: float = 0.0

    def contains(self, x: float, y: float) -> bool:
        if self.kind == "rect":
            return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1
        dx = x - self.cx
        dy = self.cy - y  # screen Y inverted
        dist = math.hypot(dx, dy)
        if dist < self.r_inner or dist > self.r_outer:
            return False
        ang = (math.degrees(math.atan2(dy, dx)) + 360.0) % 360.0
        start = self.start_deg % 360.0
        end = start + self.extent_deg
        if end <= 360.0:
            return start <= ang <= end
        return ang >= start or ang <= (end - 360.0)


def hit_test(regions: List[ChartHitRegion], x: float, y: float) -> str:
    for r in regions:
        if r.contains(x, y):
            return r.tooltip
    return ""


def draw_hourly_bar_chart(
    canvas: tk.Canvas,
    buckets: List[HourlyBucket],
    theme: ThemePalette,
    base_font: int = 9,
    show_axis_labels: bool = True,
) -> List[ChartHitRegion]:
    """Render 24h stacked bar chart colored by model."""
    canvas.delete("all")
    regions: List[ChartHitRegion] = []
    if not buckets:
        return regions

    w = max(120, canvas.winfo_width() or int(canvas["width"]))
    h = max(36, canvas.winfo_height() or int(canvas["height"]))
    max_val = max((b.total for b in buckets), default=0)

    pad_l, pad_r, pad_t = 4, 4, 4
    pad_b = 15 if show_axis_labels else 3
    plot_w = max(20, w - pad_l - pad_r)
    plot_h = max(14, h - pad_t - pad_b)
    n = len(buckets)
    slot_w = plot_w / n
    bar_w = max(3.0, slot_w * 0.68)

    canvas.create_line(
        pad_l, pad_t + plot_h, w - pad_r, pad_t + plot_h, fill=theme.border_subtle
    )

    for idx, b in enumerate(buckets):
        x0 = pad_l + idx * slot_w + (slot_w - bar_w) / 2.0
        x1 = x0 + bar_w

        if max_val > 0 and b.total > 0:
            y_cursor = pad_t + plot_h
            for mid, val in sorted(b.by_model.items(), key=lambda kv: kv[1], reverse=True):
                seg_h = max(1.5, (val / max_val) * (plot_h - 2))
                y_top = max(pad_t, y_cursor - seg_h)
                canvas.create_rectangle(
                    x0, y_top, x1, y_cursor, fill=get_model_color(mid, theme), outline=""
                )
                y_cursor = y_top
        else:
            canvas.create_rectangle(
                x0, pad_t + plot_h - 2, x1, pad_t + plot_h, fill=theme.border_subtle, outline=""
            )

        lines = [f"{b.label} — Total: {format_exact(b.total)} tokens"]
        for mid, val in sorted(b.by_model.items(), key=lambda kv: kv[1], reverse=True)[:5]:
            lines.append(f"  • {format_model_name(mid)}: {format_exact(val)}")
        regions.append(
            ChartHitRegion(
                kind="rect",
                x0=x0 - 2,
                y0=pad_t,
                x1=x1 + 2,
                y1=pad_t + plot_h,
                tooltip="\n".join(lines),
            )
        )

        if show_axis_labels and (idx % 4 == 0 or idx == n - 1):
            canvas.create_text(
                (x0 + x1) / 2.0,
                h - 6,
                text=b.label[:2],
                fill=theme.text_muted,
                font=font_spec(base_font, -2, mono=True),
            )
    return regions


def draw_hourly_line_chart(
    canvas: tk.Canvas,
    buckets: List[HourlyBucket],
    theme: ThemePalette,
    base_font: int = 9,
    show_axis_labels: bool = True,
) -> List[ChartHitRegion]:
    """Render 24h smooth line + shaded area chart with interactive nodes."""
    canvas.delete("all")
    regions: List[ChartHitRegion] = []
    if not buckets:
        return regions

    w = max(120, canvas.winfo_width() or int(canvas["width"]))
    h = max(36, canvas.winfo_height() or int(canvas["height"]))
    max_val = max((b.total for b in buckets), default=0)

    pad_l, pad_r, pad_t = 6, 6, 6
    pad_b = 15 if show_axis_labels else 4
    plot_w = max(20, w - pad_l - pad_r)
    plot_h = max(14, h - pad_t - pad_b)
    n = len(buckets)
    step = plot_w / max(1, n - 1)
    y_base = pad_t + plot_h

    canvas.create_line(pad_l, y_base, w - pad_r, y_base, fill=theme.border_subtle)
    if max_val > 0:
        mid_y = pad_t + plot_h * 0.5
        canvas.create_line(
            pad_l, mid_y, w - pad_r, mid_y, fill=theme.border_subtle, dash=(2, 4)
        )

    pts: List[Tuple[float, float]] = []
    for idx, b in enumerate(buckets):
        px = pad_l + idx * step
        py = y_base if max_val == 0 else y_base - (b.total / max_val) * (plot_h - 3)
        pts.append((px, py))

    # Shaded polygon under curve
    if len(pts) >= 2 and max_val > 0:
        poly_coords: List[float] = [pts[0][0], y_base]
        for px, py in pts:
            poly_coords.extend([px, py])
        poly_coords.extend([pts[-1][0], y_base])
        canvas.create_polygon(
            poly_coords,
            fill=theme.bg_pill_active,
            outline="",
        )
        line_coords: List[float] = []
        for px, py in pts:
            line_coords.extend([px, py])
        canvas.create_line(
            line_coords,
            fill=theme.accent_primary,
            width=2,
            smooth=False,
        )

    for idx, (px, py) in enumerate(pts):
        b = buckets[idx]
        if b.total > 0:
            canvas.create_oval(
                px - 2.5,
                py - 2.5,
                px + 2.5,
                py + 2.5,
                fill=theme.accent_primary,
                outline=theme.bg_card,
                width=1,
            )
        lines = [f"{b.label} — Total: {format_exact(b.total)} tokens"]
        for mid, val in sorted(b.by_model.items(), key=lambda kv: kv[1], reverse=True)[:5]:
            lines.append(f"  • {format_model_name(mid)}: {format_exact(val)}")
        half_step = step * 0.5
        regions.append(
            ChartHitRegion(
                kind="rect",
                x0=px - half_step,
                y0=pad_t,
                x1=px + half_step,
                y1=y_base,
                tooltip="\n".join(lines),
            )
        )
        if show_axis_labels and (idx % 4 == 0 or idx == n - 1):
            canvas.create_text(
                px,
                h - 6,
                text=b.label[:2],
                fill=theme.text_muted,
                font=font_spec(base_font, -2, mono=True),
            )
    return regions


def draw_pie_or_donut_chart(
    canvas: tk.Canvas,
    slices: List[Tuple[str, int, str]],  # [(label, value, color)]
    theme: ThemePalette,
    donut: bool = False,
    base_font: int = 9,
    show_legend: bool = True,
    center_label: Optional[str] = None,
) -> List[ChartHitRegion]:
    """Render a crisp Pie or Donut chart with optional side legend and hover hit regions."""
    canvas.delete("all")
    regions: List[ChartHitRegion] = []

    w = max(80, canvas.winfo_width() or int(canvas["width"]))
    h = max(60, canvas.winfo_height() or int(canvas["height"]))

    clean_slices = [(lbl, val, col) for lbl, val, col in slices if val > 0]
    total = sum(v for _, v, _ in clean_slices)
    if total <= 0:
        canvas.create_text(
            w / 2.0,
            h / 2.0,
            text="No tokens in selected scope",
            fill=theme.text_muted,
            font=font_spec(base_font),
        )
        return regions

    # Group tiny tail beyond 6 slices into "Other" for crisp readability
    clean_slices.sort(key=lambda x: x[1], reverse=True)
    if len(clean_slices) > 6:
        head = clean_slices[:5]
        other_val = sum(v for _, v, _ in clean_slices[5:])
        head.append(("Other", other_val, theme.text_muted))
        clean_slices = head

    legend_w = min(220, int(w * 0.56)) if show_legend and w >= 180 else 0
    pie_area_w = w - legend_w
    diameter = max(28, min(pie_area_w - 12, h - 10))
    radius = diameter / 2.0
    cx = (pie_area_w / 2.0)
    cy = h / 2.0
    r_inner = radius * 0.54 if donut else 0.0

    start_deg = 90.0
    for lbl, val, col in clean_slices:
        pct = (val / total) * 100.0
        extent = (val / total) * 360.0
        if len(clean_slices) == 1:
            canvas.create_oval(
                cx - radius,
                cy - radius,
                cx + radius,
                cy + radius,
                fill=col,
                outline=theme.bg_card,
                width=1.5,
            )
            extent = 359.999
        else:
            canvas.create_arc(
                cx - radius,
                cy - radius,
                cx + radius,
                cy + radius,
                start=start_deg,
                extent=-extent,
                fill=col,
                outline=theme.bg_card,
                width=1.5,
                style="pieslice",
            )
        # Note: Tk arc with negative extent sweeps clockwise from start_deg
        ccw_start = (start_deg - extent) % 360.0
        regions.append(
            ChartHitRegion(
                kind="wedge",
                cx=cx,
                cy=cy,
                r_inner=r_inner,
                r_outer=radius,
                start_deg=ccw_start,
                extent_deg=extent,
                tooltip=f"{lbl}\n{format_exact(val)} tokens ({pct:.1f}%)",
            )
        )
        start_deg -= extent

    if donut:
        canvas.create_oval(
            cx - r_inner,
            cy - r_inner,
            cx + r_inner,
            cy + r_inner,
            fill=theme.bg_card,
            outline=theme.bg_card,
        )
        hole_txt = center_label if center_label is not None else format_tokens(total)
        canvas.create_text(
            cx,
            cy,
            text=hole_txt,
            fill=theme.text_primary,
            font=font_spec(base_font, -1 if radius < 36 else 0, "bold", mono=True),
        )

    if legend_w > 0:
        lx = pie_area_w + 6
        max_items = min(len(clean_slices), max(2, int((h - 8) / 14)))
        line_h = min(16, max(12, (h - 8) / max(1, max_items)))
        top_y = max(6.0, (h - max_items * line_h) / 2.0)
        for idx, (lbl, val, col) in enumerate(clean_slices[:max_items]):
            iy = top_y + idx * line_h + line_h * 0.5
            pct = (val / total) * 100.0
            canvas.create_rectangle(lx, iy - 4, lx + 8, iy + 4, fill=col, outline="")
            short_lbl = (lbl[:18] + "…") if len(lbl) > 19 else lbl
            canvas.create_text(
                lx + 13,
                iy,
                anchor="w",
                text=f"{short_lbl} ({pct:.0f}%)",
                fill=theme.text_secondary,
                font=font_spec(base_font, -2),
            )
    return regions
