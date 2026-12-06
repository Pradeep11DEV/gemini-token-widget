"""Windows 11 DWM visual styling, Z-order modes, DPI awareness, and native System Tray."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
from typing import Callable, List, Optional, Set


IS_WINDOWS = sys.platform == "win32"

# DWM constants
DWMWA_EXCLUDED_FROM_PEEK = 12
DWMWA_CLOAKED = 14
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWCP_ROUND = 2

# Win32 window style & Z-order constants
GWLP_WNDPROC = -4
GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8
GA_ROOT = 2

WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000

LWA_ALPHA = 0x00000002
SW_SHOWNOACTIVATE = 4

HWND_TOP = 0
HWND_BOTTOM = 1
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_HIDEWINDOW = 0x0080
SWP_NOCOPYBITS = 0x0100
SWP_NOOWNERZORDER = 0x0200

WM_SIZE = 0x0005
SIZE_MINIMIZED = 1
WM_SHOWWINDOW = 0x0018
WM_WINDOWPOSCHANGING = 0x0046
WM_WINDOWPOSCHANGED = 0x0047
WM_NCDESTROY = 0x0082
WM_SYSCOMMAND = 0x0112
SC_MINIMIZE = 0xF020
WM_APP = 0x8000
WM_DESKTOP_RESTORE = WM_APP + 77

# Tray constants
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 42
WM_DESTROY = 0x0002
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040

TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100

MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
MF_CHECKED = 0x0008
MF_UNCHECKED = 0x0000

CMD_SHOW = 1001
CMD_DETAIL = 1002
CMD_SETTINGS = 1003
CMD_REFRESH = 1004
CMD_MODE_DESKTOP = 1005
CMD_MODE_NORMAL = 1006
CMD_MODE_TOPMOST = 1007
CMD_AUTOSTART = 1008
CMD_RESET_POS = 1009
CMD_EXIT = 1010
CMD_HIDE = 1011

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "GeminiTokenMonitor"


def resolve_pythonw_executable(executable: Optional[str] = None) -> str:
    """Return pythonw.exe path for silent GUI launch when available."""
    exe = Path(executable or sys.executable)
    if exe.name.lower() == "python.exe":
        cand = exe.with_name("pythonw.exe")
        if cand.is_file():
            return str(cand)
    return str(exe)


def default_autostart_command(main_script: Optional[Path] = None) -> str:
    """Build the quoted startup command line for main.py."""
    script = main_script or (Path(__file__).resolve().parent.parent / "main.py")
    pyw = resolve_pythonw_executable()
    return f'"{pyw}" "{script}"'


def is_windows_autostart_enabled(
    reg_path: str = AUTOSTART_REG_PATH,
    value_name: str = AUTOSTART_VALUE_NAME,
) -> bool:
    """Check whether Windows HKCU Run entry is present."""
    if not IS_WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return bool(str(val).strip())
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_windows_autostart(
    enabled: bool,
    command: Optional[str] = None,
    reg_path: str = AUTOSTART_REG_PATH,
    value_name: str = AUTOSTART_VALUE_NAME,
) -> bool:
    """Enable or disable launching at Windows login via HKCU Run registry key."""
    if not IS_WINDOWS:
        return False
    import winreg

    try:
        if enabled:
            cmd = command or default_autostart_command()
            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, cmd)
            return True
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_SET_VALUE
            ) as key:
                try:
                    winreg.DeleteValue(key, value_name)
                except FileNotFoundError:
                    pass
        except FileNotFoundError:
            pass
        return True
    except OSError:
        return False


def enable_dpi_awareness() -> None:
    """Enable crisp Per-Monitor DPI scaling on Windows."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _ptr_mask() -> int:
    return (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1


def _ptr(value: int) -> int:
    return int(value) & _ptr_mask()


def _set_fn_sig(fn, argtypes: list, restype) -> None:
    """Attach ctypes argtypes/restype only on real ctypes functions (leaving test mocks untouched)."""
    if type(fn).__module__ == "ctypes":
        fn.argtypes = argtypes
        fn.restype = restype


def get_hwnd(tk_window) -> int:
    """Resolve native outer Win32 HWND for a Tk/Toplevel window."""
    if not IS_WINDOWS:
        return 0
    tk_window.update_idletasks()
    wid = int(tk_window.winfo_id())
    user32 = ctypes.windll.user32
    _set_fn_sig(user32.GetAncestor, [wintypes.HWND, wintypes.UINT], wintypes.HWND)
    root_hwnd = user32.GetAncestor(_ptr(wid), GA_ROOT)
    if root_hwnd:
        return int(root_hwnd)
    _set_fn_sig(user32.GetParent, [wintypes.HWND], wintypes.HWND)
    parent = user32.GetParent(_ptr(wid))
    return int(parent) if parent else wid


def apply_win11_style(
    tk_window,
    rounded: bool = True,
    dark_mode: bool = True,
    border_rgb: Optional[int] = None,
    exclude_from_peek: bool = False,
) -> None:
    """Apply Windows 11 rounded corners, dark/light caption, peek exclusion, and border."""
    if not IS_WINDOWS:
        return
    hwnd = get_hwnd(tk_window)
    if not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        _set_fn_sig(
            dwmapi.DwmSetWindowAttribute,
            [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD],
            ctypes.c_long,
        )
        val = ctypes.c_int(1 if dark_mode else 0)
        dwmapi.DwmSetWindowAttribute(
            _ptr(hwnd), DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(val), ctypes.sizeof(val)
        )
        if rounded:
            pref = ctypes.c_int(DWMWCP_ROUND)
            dwmapi.DwmSetWindowAttribute(
                _ptr(hwnd), DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref)
            )
        if border_rgb is not None:
            color = ctypes.c_int(border_rgb)
            dwmapi.DwmSetWindowAttribute(
                _ptr(hwnd), DWMWA_BORDER_COLOR, ctypes.byref(color), ctypes.sizeof(color)
            )
        if exclude_from_peek:
            peek_val = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(
                _ptr(hwnd), DWMWA_EXCLUDED_FROM_PEEK, ctypes.byref(peek_val), ctypes.sizeof(peek_val)
            )
    except Exception:
        pass


def _set_toolwindow_style(hwnd: int, toolwindow: bool) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        _set_fn_sig(user32.GetWindowLongW, [wintypes.HWND, ctypes.c_int], ctypes.c_long)
        _set_fn_sig(
            user32.SetWindowLongW,
            [wintypes.HWND, ctypes.c_int, ctypes.c_long],
            ctypes.c_long,
        )
        ex_style = int(user32.GetWindowLongW(_ptr(hwnd), GWL_EXSTYLE))
        if toolwindow:
            new_style = (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        else:
            new_style = (ex_style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        if new_style != ex_style:
            user32.SetWindowLongW(_ptr(hwnd), GWL_EXSTYLE, new_style)
            _set_win_pos(
                hwnd,
                0,
                SWP_NOMOVE
                | SWP_NOSIZE
                | SWP_NOZORDER
                | SWP_NOACTIVATE
                | SWP_NOOWNERZORDER
                | SWP_FRAMECHANGED,
            )
    except Exception:
        pass


def _set_win_pos(hwnd: int, insert_after: int, flags: int) -> None:
    """Call SetWindowPos with 64-bit-safe HWND pointer types."""
    if not IS_WINDOWS or not hwnd:
        return
    user32 = ctypes.windll.user32
    _set_fn_sig(
        user32.SetWindowPos,
        [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ],
        wintypes.BOOL,
    )
    user32.SetWindowPos(_ptr(hwnd), _ptr(insert_after), 0, 0, 0, 0, flags)


def _get_window_long_ptr(hwnd: int, index: int) -> int:
    if not IS_WINDOWS or not hwnd:
        return 0
    user32 = ctypes.windll.user32
    fn = user32.GetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user32.GetWindowLongW
    _set_fn_sig(fn, [wintypes.HWND, ctypes.c_int], ctypes.c_void_p)
    val = fn(_ptr(hwnd), index)
    return int(val or 0)


def _set_window_long_ptr(hwnd: int, index: int, value: int) -> int:
    if not IS_WINDOWS or not hwnd:
        return 0
    user32 = ctypes.windll.user32
    fn = user32.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p) == 8 else user32.SetWindowLongW
    _set_fn_sig(fn, [wintypes.HWND, ctypes.c_int, ctypes.c_void_p], ctypes.c_void_p)
    prev = fn(_ptr(hwnd), index, _ptr(value))
    return int(prev or 0)


def find_desktop_owner_hwnd() -> int:
    """Find the Windows shell host window (Progman or WorkerW holding SHELLDLL_DefView)."""
    if not IS_WINDOWS:
        return 0
    try:
        user32 = ctypes.windll.user32
        _set_fn_sig(user32.FindWindowW, [wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND)
        _set_fn_sig(
            user32.FindWindowExW,
            [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR],
            wintypes.HWND,
        )
        progman = user32.FindWindowW("Progman", None)
        if progman and user32.FindWindowExW(_ptr(progman), None, "SHELLDLL_DefView", None):
            return int(progman)
        worker = 0
        while True:
            worker = user32.FindWindowExW(None, _ptr(worker) if worker else None, "WorkerW", None)
            if not worker:
                break
            if user32.FindWindowExW(_ptr(worker), None, "SHELLDLL_DefView", None):
                return int(worker)
        return int(progman or 0)
    except Exception:
        return 0


def sync_desktop_owner(hwnd: int, attach: bool) -> None:
    """Attach or detach desktop owner (GWLP_HWNDPARENT) so Show Desktop keeps widget visible."""
    if not IS_WINDOWS or not hwnd:
        return
    try:
        target_owner = find_desktop_owner_hwnd() if attach else 0
        if attach and not target_owner:
            return
        cur_owner = _get_window_long_ptr(hwnd, GWLP_HWNDPARENT)
        if cur_owner != target_owner:
            _set_window_long_ptr(hwnd, GWLP_HWNDPARENT, target_owner)
    except Exception:
        pass


class WINDOWPOS(ctypes.Structure):
    """Win32 WINDOWPOS structure for WM_WINDOWPOSCHANGING inspection."""

    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("hwndInsertAfter", wintypes.HWND),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("cx", ctypes.c_int),
        ("cy", ctypes.c_int),
        ("flags", wintypes.UINT),
    ]


class DesktopWindowGuard:
    """Subclass widget WndProc to block OS Show-Desktop minimize/hide/bottom drops in desktop mode."""

    def __init__(
        self,
        is_guard_active_fn: Callable[[], bool],
        on_desktop_restored: Optional[Callable[[], None]] = None,
    ) -> None:
        self.is_guard_active_fn = is_guard_active_fn
        self.on_desktop_restored = on_desktop_restored
        self._hwnd = 0
        self._prev_wndproc = 0
        self._wndproc_ref = None
        self._restore_posted = False

    def attach(self, hwnd: int) -> None:
        if not IS_WINDOWS or not hwnd:
            return
        if self._hwnd == hwnd and self._prev_wndproc:
            return
        if self._hwnd and self._hwnd != hwnd:
            self.detach()
        try:
            user32 = ctypes.windll.user32
            lresult_t = ctypes.c_ssize_t
            wndproc_t = ctypes.WINFUNCTYPE(
                lresult_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            )
            _set_fn_sig(
                user32.CallWindowProcW,
                [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM],
                lresult_t,
            )
            _set_fn_sig(user32.IsIconic, [wintypes.HWND], wintypes.BOOL)
            _set_fn_sig(user32.ShowWindow, [wintypes.HWND, ctypes.c_int], wintypes.BOOL)
            _set_fn_sig(
                user32.PostMessageW,
                [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM],
                wintypes.BOOL,
            )

            def _proc(h, msg, wp, lp):
                try:
                    if msg == WM_NCDESTROY:
                        prev = self._prev_wndproc
                        self._hwnd = 0
                        self._prev_wndproc = 0
                        if prev:
                            _set_window_long_ptr(int(h), GWLP_WNDPROC, prev)
                            return user32.CallWindowProcW(_ptr(prev), h, msg, wp, lp)
                        return 0

                    if msg == WM_DESKTOP_RESTORE:
                        self._restore_posted = False
                        if self.is_guard_active_fn():
                            if user32.IsIconic(h):
                                user32.ShowWindow(h, SW_SHOWNOACTIVATE)
                            if self.on_desktop_restored is not None:
                                self.on_desktop_restored()
                        return 0

                    if self.is_guard_active_fn():
                        if msg == WM_SYSCOMMAND and (int(wp) & 0xFFF0) == SC_MINIMIZE:
                            return 0
                        if msg == WM_SHOWWINDOW and int(wp) == 0:
                            return 0
                        if msg == WM_WINDOWPOSCHANGING and lp:
                            pos = WINDOWPOS.from_address(lp)
                            if pos.x <= -30000 or pos.y <= -30000:
                                pos.flags |= SWP_NOMOVE | SWP_NOSIZE
                            if pos.flags & SWP_HIDEWINDOW:
                                pos.flags &= ~SWP_HIDEWINDOW
                            pos.flags |= SWP_NOOWNERZORDER
                            if not (pos.flags & SWP_NOZORDER) and int(pos.hwndInsertAfter or 0) == HWND_BOTTOM:
                                pos.flags |= SWP_NOZORDER
                except Exception:
                    pass

                prev = self._prev_wndproc
                res = user32.CallWindowProcW(_ptr(prev), h, msg, wp, lp) if prev else 0
                try:
                    if (
                        msg == WM_WINDOWPOSCHANGED
                        and not self._restore_posted
                        and self.is_guard_active_fn()
                        and user32.IsIconic(h)
                    ):
                        self._restore_posted = True
                        user32.PostMessageW(h, WM_DESKTOP_RESTORE, 0, 0)
                except Exception:
                    pass
                return res

            self._wndproc_ref = wndproc_t(_proc)
            cb_ptr = ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value or 0
            if cb_ptr:
                prev = _set_window_long_ptr(hwnd, GWLP_WNDPROC, cb_ptr)
                if prev:
                    self._hwnd = hwnd
                    self._prev_wndproc = prev
        except Exception:
            pass

    def detach(self) -> None:
        if not IS_WINDOWS or not self._hwnd or not self._prev_wndproc:
            self._hwnd = 0
            self._prev_wndproc = 0
            return
        try:
            _set_window_long_ptr(self._hwnd, GWLP_WNDPROC, self._prev_wndproc)
        except Exception:
            pass
        self._hwnd = 0
        self._prev_wndproc = 0
        self._wndproc_ref = None


@dataclass(frozen=True)
class WindowZEntry:
    """Snapshot of one top-level window in EnumWindows Z-order."""

    hwnd: int
    class_name: str
    is_visible: bool
    is_minimized: bool
    is_cloaked: bool
    is_topmost: bool
    has_shell_defview: bool
    width: int
    height: int
    is_toolwindow: bool = False
    is_noactivate: bool = False
    is_transparent: bool = False
    is_zero_alpha: bool = False


_TRAY_AND_SHELL_IGNORE = {
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "TopLevelWindowForOverflowXamlIsland",
    "Windows.UI.Core.CoreWindow",
    "Windows.UI.Input.InputSite.WindowClass",
    "Windows.UI.Composition.DesktopWindowContentBridge",
    "Xaml_WindowedPopupClass",
    "XamlExplorerHostIslandWindow",
    "DesktopWindowXamlSource",
    "Shell_InputSwitchTopLevelWindow",
    "ForegroundStaging",
    "ApplicationManager_DesktopShellWindow",
    "DummyDWMListenerWindow",
    "EdgeUiInputTopWndClass",
    "EdgeUiInputWndClass",
    "TaskListThumbnailWnd",
    "MultitaskingViewFrame",
    "ImmersiveSwitchList",
    "SearchHost",
    "StartMenuExperienceHost",
    "Shell_Dim",
    "SysShadow",
    "tooltips_class32",
    "PseudoConsoleWindow",
    "#32768",
    "Progman",
    "WorkerW",
    "SHELLDLL_DefView",
}


def _is_desktop_background(entry: WindowZEntry) -> bool:
    if entry.class_name == "Progman":
        return entry.is_visible and not entry.is_cloaked
    if entry.class_name == "WorkerW":
        return (
            entry.is_visible
            and not entry.is_cloaked
            and (entry.has_shell_defview or (entry.width >= 800 and entry.height >= 500))
        )
    return False


def compute_desktop_insert_after(
    entries: List[WindowZEntry],
    widget_hwnd: int,
    own_hwnds: Optional[Set[int]] = None,
) -> Optional[int]:
    """Compute target hWndInsertAfter so widget sits BELOW normal apps and ABOVE desktop wallpaper.

    Returns:
        int HWND to insert directly after, 0 (HWND_TOP) to lift above desktop when no
        normal apps are above desktop, or None if widget is already in the correct Z-order slot.
    """
    own = own_hwnds or {widget_hwnd}
    last_normal_before_desktop = 0
    widget_idx: Optional[int] = None
    desktop_idx: Optional[int] = None
    last_normal_idx: Optional[int] = None

    for idx, entry in enumerate(entries):
        if entry.hwnd == widget_hwnd:
            widget_idx = idx
            continue
        if _is_desktop_background(entry):
            if desktop_idx is None:
                desktop_idx = idx
            continue
        if desktop_idx is not None:
            # Everything below the desktop wallpaper is ignored
            continue
        if entry.hwnd in own:
            continue
        if (
            not entry.is_visible
            or entry.is_minimized
            or entry.is_cloaked
            or entry.is_topmost
            or entry.is_toolwindow
            or entry.is_noactivate
            or entry.is_transparent
            or entry.is_zero_alpha
        ):
            continue
        if entry.class_name in _TRAY_AND_SHELL_IGNORE:
            continue
        if entry.width < 50 or entry.height < 50:
            continue
        last_normal_before_desktop = entry.hwnd
        last_normal_idx = idx

    # Case 1: Desktop background is above any normal apps (e.g. Win+D or all apps minimized)
    if last_normal_before_desktop == 0:
        if widget_idx is None or (desktop_idx is not None and widget_idx > desktop_idx):
            return HWND_TOP
        # Already above desktop with no normal apps above desktop
        return None

    # Case 2: Normal apps exist above desktop; widget must be AFTER last_normal and BEFORE desktop
    assert last_normal_idx is not None
    if widget_idx is not None:
        above_desktop = desktop_idx is None or widget_idx < desktop_idx
        below_last_normal = widget_idx > last_normal_idx
        if above_desktop and below_last_normal:
            return None
    return last_normal_before_desktop


def _enumerate_windows_z() -> List[WindowZEntry]:
    if not IS_WINDOWS:
        return []
    user32 = ctypes.windll.user32
    dwm = ctypes.windll.dwmapi
    _set_fn_sig(user32.IsWindowVisible, [wintypes.HWND], wintypes.BOOL)
    _set_fn_sig(user32.IsIconic, [wintypes.HWND], wintypes.BOOL)
    _set_fn_sig(user32.GetClassNameW, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int)
    _set_fn_sig(user32.GetWindowRect, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL)
    _set_fn_sig(user32.GetWindowLongW, [wintypes.HWND, ctypes.c_int], ctypes.c_long)
    _set_fn_sig(
        user32.FindWindowExW,
        [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR],
        wintypes.HWND,
    )
    _set_fn_sig(
        user32.GetLayeredWindowAttributes,
        [wintypes.HWND, ctypes.POINTER(wintypes.COLORREF), ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(wintypes.DWORD)],
        wintypes.BOOL,
    )
    _set_fn_sig(
        dwm.DwmGetWindowAttribute,
        [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD],
        ctypes.c_long,
    )
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    entries: List[WindowZEntry] = []

    def cb(hwnd, _lparam):
        try:
            hp = _ptr(int(hwnd))
            vis = bool(user32.IsWindowVisible(hp))
            cls_buf = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hp, cls_buf, 128)
            cls = cls_buf.value
            cloaked = ctypes.c_int(0)
            try:
                dwm.DwmGetWindowAttribute(hp, DWMWA_CLOAKED, ctypes.byref(cloaked), 4)
            except Exception:
                pass
            rect = wintypes.RECT()
            user32.GetWindowRect(hp, ctypes.byref(rect))
            ex_style = int(user32.GetWindowLongW(hp, GWL_EXSTYLE))
            zero_alpha = False
            if (ex_style & WS_EX_LAYERED) and vis:
                try:
                    cr_key = wintypes.COLORREF()
                    alpha = ctypes.c_ubyte(255)
                    lwa_flags = wintypes.DWORD(0)
                    if user32.GetLayeredWindowAttributes(
                        hp, ctypes.byref(cr_key), ctypes.byref(alpha), ctypes.byref(lwa_flags)
                    ):
                        if (lwa_flags.value & LWA_ALPHA) and alpha.value == 0:
                            zero_alpha = True
                except Exception:
                    pass
            has_shell = False
            if cls == "WorkerW" and vis:
                try:
                    has_shell = bool(user32.FindWindowExW(hp, None, "SHELLDLL_DefView", None))
                except Exception:
                    has_shell = False
            entries.append(
                WindowZEntry(
                    hwnd=int(hwnd),
                    class_name=cls,
                    is_visible=vis,
                    is_minimized=bool(user32.IsIconic(hp)),
                    is_cloaked=bool(cloaked.value),
                    is_topmost=bool(ex_style & WS_EX_TOPMOST),
                    has_shell_defview=has_shell,
                    width=max(0, rect.right - rect.left),
                    height=max(0, rect.bottom - rect.top),
                    is_toolwindow=bool(ex_style & WS_EX_TOOLWINDOW),
                    is_noactivate=bool(ex_style & WS_EX_NOACTIVATE),
                    is_transparent=bool(ex_style & WS_EX_TRANSPARENT),
                    is_zero_alpha=zero_alpha,
                )
            )
        except Exception:
            pass
        return True

    proc = WNDENUMPROC(cb)
    _set_fn_sig(user32.EnumWindows, [WNDENUMPROC, wintypes.LPARAM], wintypes.BOOL)
    ok = user32.EnumWindows(proc, 0)
    return entries if ok else []


def _get_own_process_hwnds(entries: List[WindowZEntry]) -> Set[int]:
    if not IS_WINDOWS:
        return set()
    user32 = ctypes.windll.user32
    _set_fn_sig(
        user32.GetWindowThreadProcessId,
        [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)],
        wintypes.DWORD,
    )
    my_pid = os.getpid()
    own: Set[int] = set()
    pid = wintypes.DWORD()
    for e in entries:
        user32.GetWindowThreadProcessId(_ptr(e.hwnd), ctypes.byref(pid))
        if pid.value == my_pid:
            own.add(e.hwnd)
    return own


def apply_window_mode(
    tk_window, mode: str, allow_while_own_focus: bool = True
) -> None:
    """Apply Z-order placement: 'desktop' (above wallpaper, below apps), 'normal', or 'topmost'.

    Always keeps WS_EX_TOOLWINDOW enabled on the desktop widget so it stays in the
    System Tray without spawning a separate Windows Taskbar icon.
    """
    if IS_WINDOWS:
        hwnd = get_hwnd(tk_window)
        _set_toolwindow_style(hwnd, True)
    else:
        hwnd = 0

    if mode == "topmost":
        if IS_WINDOWS and hwnd:
            sync_desktop_owner(hwnd, False)
        tk_window.attributes("-topmost", True)
        if IS_WINDOWS and hwnd:
            _set_win_pos(
                hwnd, HWND_TOPMOST, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER
            )
    elif mode == "normal":
        if IS_WINDOWS and hwnd:
            sync_desktop_owner(hwnd, False)
        tk_window.attributes("-topmost", False)
        if IS_WINDOWS and hwnd:
            _set_win_pos(
                hwnd, HWND_NOTOPMOST, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER
            )
            _set_win_pos(
                hwnd, HWND_TOP, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER
            )
    else:  # "desktop"
        tk_window.attributes("-topmost", False)
        if IS_WINDOWS and hwnd:
            sync_desktop_owner(hwnd, True)
            _set_win_pos(
                hwnd,
                HWND_NOTOPMOST,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOCOPYBITS,
            )
            place_widget_on_desktop(tk_window, allow_while_own_focus=allow_while_own_focus)


def ensure_window_not_minimized(tk_window) -> None:
    """Restore widget without stealing focus if Windows minimized it during Show Desktop."""
    if not IS_WINDOWS:
        return
    try:
        hwnd = get_hwnd(tk_window)
        if hwnd:
            user32 = ctypes.windll.user32
            _set_fn_sig(user32.IsIconic, [wintypes.HWND], wintypes.BOOL)
            _set_fn_sig(user32.ShowWindow, [wintypes.HWND, ctypes.c_int], wintypes.BOOL)
            if user32.IsIconic(_ptr(hwnd)):
                user32.ShowWindow(_ptr(hwnd), SW_SHOWNOACTIVATE)
    except Exception:
        pass


def is_desktop_or_own_foreground() -> bool:
    """Return True if Windows foreground belongs to desktop shell or our own process."""
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        _set_fn_sig(user32.GetForegroundWindow, [], wintypes.HWND)
        _set_fn_sig(
            user32.GetWindowThreadProcessId,
            [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)],
            wintypes.DWORD,
        )
        _set_fn_sig(user32.GetClassNameW, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int)
        fg = user32.GetForegroundWindow()
        if not fg:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(_ptr(fg), ctypes.byref(pid))
        if pid.value == os.getpid():
            return True
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(_ptr(fg), cls_buf, 128)
        return cls_buf.value in ("Progman", "WorkerW", "Shell_TrayWnd")
    except Exception:
        return False


def is_own_process_foreground() -> bool:
    """Return True only when one of our own app windows holds foreground focus."""
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        _set_fn_sig(user32.GetForegroundWindow, [], wintypes.HWND)
        _set_fn_sig(
            user32.GetWindowThreadProcessId,
            [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)],
            wintypes.DWORD,
        )
        fg = user32.GetForegroundWindow()
        if not fg:
            return False
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(_ptr(fg), ctypes.byref(pid))
        return pid.value == os.getpid()
    except Exception:
        return False


def place_widget_on_desktop(tk_window, allow_while_own_focus: bool = True) -> None:
    """Place a desktop-mode widget directly above desktop wallpaper and below normal app windows."""
    if not IS_WINDOWS:
        return
    try:
        if not allow_while_own_focus and is_own_process_foreground():
            return
        hwnd = get_hwnd(tk_window)
        if not hwnd:
            return
        sync_desktop_owner(hwnd, True)
        entries = _enumerate_windows_z()
        if not entries:
            return
        own = _get_own_process_hwnds(entries)
        target_after = compute_desktop_insert_after(entries, hwnd, own)
        if target_after is not None:
            _set_win_pos(
                hwnd,
                target_after,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_NOCOPYBITS,
            )
    except Exception:
        pass


def bring_widget_to_front(tk_window) -> None:
    """Temporarily raise widget above normal apps without adding a taskbar button."""
    if not IS_WINDOWS:
        return
    try:
        hwnd = get_hwnd(tk_window)
        if hwnd:
            user32 = ctypes.windll.user32
            _set_fn_sig(user32.IsIconic, [wintypes.HWND], wintypes.BOOL)
            _set_fn_sig(user32.ShowWindow, [wintypes.HWND, ctypes.c_int], wintypes.BOOL)
            _set_fn_sig(user32.SetForegroundWindow, [wintypes.HWND], wintypes.BOOL)
            sync_desktop_owner(hwnd, False)
            _set_toolwindow_style(hwnd, True)
            if user32.IsIconic(_ptr(hwnd)):
                user32.ShowWindow(_ptr(hwnd), SW_SHOWNOACTIVATE)
            _set_win_pos(
                hwnd,
                HWND_TOP,
                SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW | SWP_NOOWNERZORDER | SWP_NOCOPYBITS,
            )
            user32.SetForegroundWindow(_ptr(hwnd))
    except Exception:
        pass


def get_virtual_screen_bounds(tk_window) -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) across all active monitors."""
    if IS_WINDOWS:
        try:
            u = ctypes.windll.user32
            left = u.GetSystemMetrics(SM_XVIRTUALSCREEN)
            top = u.GetSystemMetrics(SM_YVIRTUALSCREEN)
            vw = u.GetSystemMetrics(SM_CXVIRTUALSCREEN)
            vh = u.GetSystemMetrics(SM_CYVIRTUALSCREEN)
            if vw > 0 and vh > 0:
                return left, top, left + vw, top + vh
        except Exception:
            pass
    return 0, 0, tk_window.winfo_screenwidth(), tk_window.winfo_screenheight()


def send_window_to_bottom(tk_window) -> None:
    """Backward-compatible wrapper: keep widget strictly above desktop & below normal windows."""
    place_widget_on_desktop(tk_window, allow_while_own_focus=False)


def _write_fallback_ico(path: Path) -> Path:
    """Write a minimal valid 16x16 RGBA .ico file when Pillow is not installed."""
    w, h = 16, 16
    and_mask = b"\x00" * (h * 4)
    pixels = bytearray()
    for y in range(h):
        for x in range(w):
            dx = x - 7.5
            dy = y - 7.5
            dist = (dx * dx + dy * dy) ** 0.5
            if abs(dx) + abs(dy) <= 4.5:
                # Cyan diamond center (BGRA)
                pixels.extend((255, 229, 0, 255))
            elif dist <= 7.2:
                # Obsidian circle
                pixels.extend((23, 15, 11, 255))
            else:
                pixels.extend((0, 0, 0, 0))
    bih = struct.pack("<IIIHHIIIIII", 40, w, h * 2, 1, 32, 0, len(pixels) + len(and_mask), 0, 0, 0, 0)
    img_data = bih + bytes(pixels) + and_mask
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(img_data), 6 + 16)
    path.write_bytes(header + entry + img_data)
    return path


def create_tray_icon_file(target_path: Optional[Path] = None) -> Path:
    """Render a crisp Gemini diamond gauge icon and write it as a .ico file."""
    path = target_path or (Path(tempfile.gettempdir()) / "gemini_token_widget.ico")
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return _write_fallback_ico(path)

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    draw.ellipse((2, 2, 61, 61), fill=(11, 15, 23, 255), outline=(0, 229, 255, 255), width=4)
    pts = [
        (32, 12),
        (38, 26),
        (52, 32),
        (38, 38),
        (32, 52),
        (26, 38),
        (12, 32),
        (26, 26),
    ]
    draw.polygon(pts, fill=(0, 229, 255, 255))
    draw.ellipse((26, 26, 38, 38), fill=(167, 139, 250, 255))

    img.save(path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])
    return path


if IS_WINDOWS:
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", ctypes.c_byte * 16),
            ("hBalloonIcon", wintypes.HICON),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SystemTrayManager:
    """Lightweight Windows system tray icon with native context menu."""

    def __init__(
        self,
        tooltip: str,
        on_toggle_widget: Callable[[], None],
        on_open_detail: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_refresh: Callable[[], None],
        on_set_window_mode: Callable[[str], None],
        on_reset_pos: Callable[[], None],
        on_exit: Callable[[], None],
        get_window_mode_fn: Callable[[], str],
        on_toggle_autostart: Optional[Callable[[], None]] = None,
        is_autostart_fn: Optional[Callable[[], bool]] = None,
        on_show_widget: Optional[Callable[[], None]] = None,
        on_hide_widget: Optional[Callable[[], None]] = None,
        icon_path: Optional[Path] = None,
    ) -> None:
        self.tooltip = tooltip[:120]
        self.on_toggle_widget = on_toggle_widget
        self.on_open_detail = on_open_detail
        self.on_open_settings = on_open_settings
        self.on_refresh = on_refresh
        self.on_set_window_mode = on_set_window_mode
        self.on_reset_pos = on_reset_pos
        self.on_exit = on_exit
        self.get_window_mode_fn = get_window_mode_fn
        self.on_toggle_autostart = on_toggle_autostart
        self.is_autostart_fn = is_autostart_fn
        self.on_show_widget = on_show_widget
        self.on_hide_widget = on_hide_widget
        self.icon_path = icon_path
        self._hwnd = 0
        self._hicon = 0
        self._thread: Optional[threading.Thread] = None
        self._wndproc_ref = None
        self._nid = None

    def start(self) -> None:
        if not IS_WINDOWS or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="TrayThread")
        self._thread.start()

    def stop(self) -> None:
        if not IS_WINDOWS or not self._hwnd:
            return
        try:
            if self._nid is not None:
                ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            ctypes.windll.user32.PostMessageW(self._hwnd, WM_DESTROY, 0, 0)
        except Exception:
            pass

    def _show_menu(self, hwnd: int) -> None:
        user32 = ctypes.windll.user32
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        try:
            cur_mode = self.get_window_mode_fn()
            user32.AppendMenuW(menu, MF_STRING, CMD_SHOW, "Show / Bring to Front")
            if self.on_hide_widget is not None:
                user32.AppendMenuW(menu, MF_STRING, CMD_HIDE, "Hide to Tray")
            user32.AppendMenuW(menu, MF_STRING, CMD_DETAIL, "Open Detailed Analytics")
            user32.AppendMenuW(menu, MF_STRING, CMD_SETTINGS, "Customize / Settings…")
            user32.AppendMenuW(menu, MF_STRING, CMD_REFRESH, "Refresh Now")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if cur_mode == "desktop" else MF_UNCHECKED),
                CMD_MODE_DESKTOP,
                "Mode: Desktop Only",
            )
            user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if cur_mode == "normal" else MF_UNCHECKED),
                CMD_MODE_NORMAL,
                "Mode: Normal Window",
            )
            user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if cur_mode == "topmost" else MF_UNCHECKED),
                CMD_MODE_TOPMOST,
                "Mode: Always on Top",
            )
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            if self.on_toggle_autostart is not None:
                auto_on = self.is_autostart_fn() if self.is_autostart_fn else False
                user32.AppendMenuW(
                    menu,
                    MF_STRING | (MF_CHECKED if auto_on else MF_UNCHECKED),
                    CMD_AUTOSTART,
                    "Start with Windows",
                )
            user32.AppendMenuW(menu, MF_STRING, CMD_RESET_POS, "Reset Widget Position")
            user32.AppendMenuW(menu, MF_STRING, CMD_EXIT, "Quit Monitor")

            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(
                menu,
                TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON | TPM_RETURNCMD,
                pt.x,
                pt.y,
                0,
                hwnd,
                None,
            )
            if cmd == CMD_SHOW:
                if self.on_show_widget is not None:
                    self.on_show_widget()
                else:
                    self.on_toggle_widget()
            elif cmd == CMD_HIDE and self.on_hide_widget is not None:
                self.on_hide_widget()
            elif cmd == CMD_DETAIL:
                self.on_open_detail()
            elif cmd == CMD_SETTINGS:
                self.on_open_settings()
            elif cmd == CMD_REFRESH:
                self.on_refresh()
            elif cmd == CMD_MODE_DESKTOP:
                self.on_set_window_mode("desktop")
            elif cmd == CMD_MODE_NORMAL:
                self.on_set_window_mode("normal")
            elif cmd == CMD_MODE_TOPMOST:
                self.on_set_window_mode("topmost")
            elif cmd == CMD_AUTOSTART and self.on_toggle_autostart is not None:
                self.on_toggle_autostart()
            elif cmd == CMD_RESET_POS:
                self.on_reset_pos()
            elif cmd == CMD_EXIT:
                self.on_exit()
        finally:
            user32.DestroyMenu(menu)

    def _run_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        shell32 = ctypes.windll.shell32

        user32.DefWindowProcW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
        ]
        user32.DefWindowProcW.restype = LRESULT

        hinst = kernel32.GetModuleHandleW(None)
        class_name = "GeminiTokenMonitorTrayClass"

        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAYICON:
                ev = lparam & 0xFFFF
                if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self.on_toggle_widget()
                elif ev == WM_RBUTTONUP:
                    self._show_menu(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wnd_proc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        self._hwnd = user32.CreateWindowExW(
            0, class_name, "GeminiTokenTray", 0, 0, 0, 0, 0, 0, 0, hinst, None
        )
        if not self._hwnd:
            return

        ico_file = create_tray_icon_file(self.icon_path)
        self._hicon = user32.LoadImageW(
            None, str(ico_file), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
        )

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = self.tooltip
        self._nid = nid
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
