"""Fast, time-bounded Windows UI Automation + Win32 menu element extractor.

Gives DeepSeek exact OS-measured 0-1000 center coordinates for visible popup menu
items, buttons, tabs, edit boxes, and list items in the foreground window, while
staying under a strict ~180ms time budget so slow/huge trees never stall the loop.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
import time
from typing import Iterable

import win32gui as gui
import win32process

from freefall.types import DisplayGeometry

ROLE_ZH = {
    "MenuItemControl": "菜单项",
    "ButtonControl": "按钮",
    "SplitButtonControl": "下拉按钮",
    "TabItemControl": "标签页",
    "EditControl": "输入框",
    "DocumentControl": "编辑区",
    "ListItemControl": "列表项",
    "TreeItemControl": "树节点",
    "HyperlinkControl": "链接",
    "CheckBoxControl": "复选框",
    "RadioButtonControl": "单选框",
    "ComboBoxControl": "下拉框",
}

POPUP_CLASSES = {
    "#32768",
    "Xaml_WindowedPopupClass",
    "Windows.UI.Core.CoreWindow",
    "DropDown",
    "SysShadow",
}


@dataclass
class UIElement:
    idx: int
    role: str
    name: str
    cx: int  # 0..1000
    cy: int  # 0..1000
    is_popup: bool = False
    is_focused: bool = False

    def format_line(self) -> str:
        tag = "[焦点]" if self.is_focused else ("[弹窗]" if self.is_popup else "")
        return f'[#{self.idx}] {tag}{self.role} "{self.name}" -> ({self.cx}, {self.cy})'


def foreground_info() -> tuple[int, str, str]:
    """Return (hwnd, window_title, process_name) for the active foreground window."""
    try:
        hwnd = gui.GetForegroundWindow()
        if not hwnd:
            return 0, "", ""
        title = (gui.GetWindowText(hwnd) or "").strip()
        cls = (gui.GetClassName(hwnd) or "").strip()
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        proc_name = ""
        try:
            k32 = ctypes.windll.kernel32
            hproc = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if hproc:
                try:
                    buf = ctypes.create_unicode_buffer(260)
                    size = wintypes.DWORD(260)
                    if k32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                        proc_name = os.path.basename(buf.value)
                finally:
                    k32.CloseHandle(hproc)
        except Exception:
            pass
        if not title and cls in ("Progman", "WorkerW"):
            title = "Windows 桌面"
        return hwnd, title or cls, proc_name
    except Exception:
        return 0, "", ""


def _to_norm(left: int, top: int, right: int, bottom: int, display: DisplayGeometry) -> tuple[int, int] | None:
    if right <= left or bottom <= top or display.width_pt <= 0 or display.height_pt <= 0:
        return None
    if (right - left) < 4 or (bottom - top) < 4:
        return None
    cx = round(((left + right) / 2 - display.x) * 1000 / display.width_pt)
    cy = round(((top + bottom) / 2 - display.y) * 1000 / display.height_pt)
    if 0 <= cx <= 1000 and 0 <= cy <= 1000:
        return cx, cy
    return None


def _win32_popup_menus(display: DisplayGeometry, seen: set, out: list[UIElement]) -> None:
    """Zero-overhead (<1ms) reader for classic Win32 #32768 context menus & submenus."""
    user32 = ctypes.windll.user32
    MN_GETHMENU = 0x01E1
    MF_BYPOSITION = 0x00000400

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    hwnds: list[int] = []

    def collect(h, _):
        try:
            if gui.IsWindowVisible(h) and gui.GetClassName(h) == "#32768":
                hwnds.append(h)
        except Exception:
            pass

    try:
        gui.EnumWindows(collect, None)
    except Exception:
        return

    buf = ctypes.create_unicode_buffer(128)
    for hwnd in hwnds[:3]:
        try:
            hmenu = user32.SendMessageW(hwnd, MN_GETHMENU, 0, 0)
            if not hmenu:
                continue
            count = user32.GetMenuItemCount(hmenu)
            for i in range(max(0, min(count, 40))):
                n = user32.GetMenuStringW(hmenu, i, buf, 128, MF_BYPOSITION)
                text = buf.value.replace("&", "").strip() if n > 0 else ""
                if not text:
                    continue
                rc = RECT()
                if user32.GetMenuItemRect(hwnd, hmenu, i, ctypes.byref(rc)):
                    pt = _to_norm(rc.left, rc.top, rc.right, rc.bottom, display)
                    if not pt:
                        continue
                    key = (text, pt[0] // 5, pt[1] // 5)
                    if key not in seen:
                        seen.add(key)
                        out.append(UIElement(len(out) + 1, "菜单项", text[:48], pt[0], pt[1], is_popup=True))
        except Exception:
            continue


def _collect_uia_from_hwnd(
    hwnd: int,
    display: DisplayGeometry,
    seen: set,
    out: list[UIElement],
    *,
    is_popup: bool,
    deadline: float,
    max_elements: int,
    max_depth: int,
) -> None:
    if not hwnd or time.monotonic() >= deadline or len(out) >= max_elements:
        return
    try:
        import uiautomation as auto
    except Exception:
        return

    try:
        root = auto.ControlFromHandle(hwnd)
        if not root:
            return
    except Exception:
        return

    queue: list[tuple[object, int]] = [(root, 0)]
    visited = 0
    while queue and visited < 260 and len(out) < max_elements and time.monotonic() < deadline:
        ctrl, depth = queue.pop(0)
        visited += 1
        try:
            ctype = ctrl.ControlTypeName
            role = ROLE_ZH.get(ctype)
            if role:
                name = " ".join((ctrl.Name or "").split()).strip()
                if name and not ctrl.IsOffscreen:
                    r = ctrl.BoundingRectangle
                    pt = _to_norm(r.left, r.top, r.right, r.bottom, display)
                    if pt:
                        key = (name, pt[0] // 6, pt[1] // 6)
                        if key not in seen:
                            seen.add(key)
                            out.append(UIElement(len(out) + 1, role, name[:48], pt[0], pt[1], is_popup=is_popup))
            if depth < max_depth:
                children = ctrl.GetChildren()
                if children:
                    limit = 90 if ctype == "ListControl" else 36
                    for child in children[:limit]:
                        queue.append((child, depth + 1))
        except Exception:
            continue


def list_visible_windows_summary(display: DisplayGeometry, exclude: set[int]) -> list[str]:
    """List visible top-level windows across the full screen with 0-1000 bounding boxes."""
    out: list[str] = []

    def collect(hwnd, _):
        if hwnd in exclude or len(out) >= 12:
            return
        try:
            if not gui.IsWindowVisible(hwnd) or gui.IsIconic(hwnd):
                return
            title = (gui.GetWindowText(hwnd) or "").strip()
            if not title:
                return
            l, t, r, b = gui.GetWindowRect(hwnd)
            if (r - l) < 80 or (b - t) < 50:
                return
            x1 = max(0, min(1000, round((l - display.x) * 1000 / display.width_pt)))
            y1 = max(0, min(1000, round((t - display.y) * 1000 / display.height_pt)))
            x2 = max(0, min(1000, round((r - display.x) * 1000 / display.width_pt)))
            y2 = max(0, min(1000, round((b - display.y) * 1000 / display.height_pt)))
            if x2 > x1 and y2 > y1:
                out.append(f'窗口 "{title[:40]}" 区域=({x1},{y1})-({x2},{y2})')
        except Exception:
            pass

    try:
        gui.EnumWindows(collect, None)
    except Exception:
        pass
    return out


def inspect_screen_elements(
    display: DisplayGeometry | None,
    *,
    exclude_hwnds: Iterable[int] = (),
    budget_ms: float = 135.0,
    max_elements: int = 48,
) -> tuple[str, list[UIElement]]:
    """Collect full-screen window summary + interactive UI elements (focused, popups, foreground, taskbar)."""
    fg_hwnd, fg_title, fg_proc = foreground_info()
    fg_desc = f"{fg_title} ({fg_proc})" if fg_proc else (fg_title or "未知窗口")
    if not display or display.width_pt <= 0 or display.height_pt <= 0:
        return fg_desc, []

    exclude = {int(h) for h in exclude_hwnds if h}
    win_lines = list_visible_windows_summary(display, exclude)
    if win_lines:
        fg_desc = fg_desc + "\nFull-screen visible windows:\n" + "\n".join(win_lines)

    seen: set = set()
    elements: list[UIElement] = []
    deadline = time.monotonic() + budget_ms / 1000.0

    # 1. Classic Win32 popup menus (#32768) — <1ms, 100% exact
    _win32_popup_menus(display, seen, elements)

    # 2. Windows 11 modern XAML popup menus / focused control / foreground window / taskbar via UIA
    try:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            # Priority 0: Currently focused control (e.g. inline desktop rename Edit box or newly created selected file!)
            try:
                foc = auto.GetFocusedControl()
                if foc and not foc.IsOffscreen:
                    r = foc.BoundingRectangle
                    pt = _to_norm(r.left, r.top, r.right, r.bottom, display)
                    if pt:
                        role = ROLE_ZH.get(foc.ControlTypeName, foc.ControlTypeName.replace("Control", ""))
                        fname = " ".join((foc.Name or "").split()).strip() or "(当前焦点控件)"
                        key = (fname, pt[0] // 6, pt[1] // 6)
                        if key not in seen:
                            seen.add(key)
                            elements.append(UIElement(len(elements) + 1, role, fname[:48], pt[0], pt[1], is_focused=True))
            except Exception:
                pass

            # Check top-level modern XAML popup menus first
            popup_hwnds: list[int] = []

            def find_popups(h, _):
                if h in exclude:
                    return
                try:
                    if gui.IsWindowVisible(h):
                        cls = gui.GetClassName(h)
                        if cls in ("Xaml_WindowedPopupClass", "PopupHost", "DropDown"):
                            popup_hwnds.append(h)
                except Exception:
                    pass

            try:
                gui.EnumWindows(find_popups, None)
            except Exception:
                pass

            for ph in popup_hwnds[:2]:
                _collect_uia_from_hwnd(
                    ph, display, seen, elements,
                    is_popup=True, deadline=deadline, max_elements=max_elements, max_depth=5,
                )

            if fg_hwnd and fg_hwnd not in exclude:
                _collect_uia_from_hwnd(
                    fg_hwnd, display, seen, elements,
                    is_popup=False, deadline=deadline, max_elements=max_elements - 12, max_depth=6,
                )

            # Priority 3: Windows Taskbar (Shell_TrayWnd) so switching open apps is always 1-click accurate!
            try:
                taskbar = gui.FindWindow("Shell_TrayWnd", None)
                if taskbar and taskbar != fg_hwnd and taskbar not in exclude:
                    _collect_uia_from_hwnd(
                        taskbar, display, seen, elements,
                        is_popup=False, deadline=deadline, max_elements=max_elements, max_depth=5,
                    )
            except Exception:
                pass
    except Exception:
        pass

    return fg_desc, elements
