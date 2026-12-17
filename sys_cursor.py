"""Replace the Windows system mouse cursor with the Freefall droplet during active control,
and guarantee clean restoration via SPI_SETCURSORS on task completion, cancel, or exit.
"""
from __future__ import annotations

import atexit
import ctypes
from ctypes import wintypes

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QImage, QPainter

SPI_SETCURSORS = 0x0057
SM_CXCURSOR = 13
BI_BITFIELDS = 3
DIB_RGB_COLORS = 0

# Standard Windows cursor IDs replaced while Freefall controls the desktop
TARGET_CURSORS = (
    32512,  # OCR_NORMAL (arrow)
    32513,  # OCR_IBEAM (text)
    32514,  # OCR_WAIT
    32649,  # OCR_HAND (pointer)
    32650,  # OCR_APPSTARTING
)


class BITMAPV5HEADER(ctypes.Structure):
    _fields_ = [
        ("bV5Size", wintypes.DWORD),
        ("bV5Width", wintypes.LONG),
        ("bV5Height", wintypes.LONG),
        ("bV5Planes", wintypes.WORD),
        ("bV5BitCount", wintypes.WORD),
        ("bV5Compression", wintypes.DWORD),
        ("bV5SizeImage", wintypes.DWORD),
        ("bV5XPelsPerMeter", wintypes.LONG),
        ("bV5YPelsPerMeter", wintypes.LONG),
        ("bV5ClrUsed", wintypes.DWORD),
        ("bV5ClrImportant", wintypes.DWORD),
        ("bV5RedMask", wintypes.DWORD),
        ("bV5GreenMask", wintypes.DWORD),
        ("bV5BlueMask", wintypes.DWORD),
        ("bV5AlphaMask", wintypes.DWORD),
        ("bV5CSType", wintypes.DWORD),
        ("bV5Endpoints", ctypes.c_byte * 36),
        ("bV5GammaRed", wintypes.DWORD),
        ("bV5GammaGreen", wintypes.DWORD),
        ("bV5GammaBlue", wintypes.DWORD),
        ("bV5Intent", wintypes.DWORD),
        ("bV5ProfileData", wintypes.DWORD),
        ("bV5ProfileSize", wintypes.DWORD),
        ("bV5Reserved", wintypes.DWORD),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

_user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
_user32.CreateIconIndirect.restype = wintypes.HANDLE
_user32.CopyIcon.argtypes = [wintypes.HANDLE]
_user32.CopyIcon.restype = wintypes.HANDLE
_user32.DestroyIcon.argtypes = [wintypes.HANDLE]
_user32.DestroyIcon.restype = wintypes.BOOL
_user32.SetSystemCursor.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_user32.SetSystemCursor.restype = wintypes.BOOL
_user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
_user32.SystemParametersInfoW.restype = wintypes.BOOL

_gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC,
    ctypes.c_void_p,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p),
    wintypes.HANDLE,
    wintypes.DWORD,
]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
_gdi32.CreateBitmap.restype = wintypes.HBITMAP
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteObject.restype = wintypes.BOOL


def qimage_to_hcursor(image: QImage, hot_x: int, hot_y: int) -> int:
    """Convert a QImage (ARGB32) into a 32-bit alpha-blended Win32 HCURSOR."""
    img = image.convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()

    hdr = BITMAPV5HEADER()
    hdr.bV5Size = ctypes.sizeof(BITMAPV5HEADER)
    hdr.bV5Width = w
    hdr.bV5Height = -h  # top-down DIB
    hdr.bV5Planes = 1
    hdr.bV5BitCount = 32
    hdr.bV5Compression = BI_BITFIELDS
    hdr.bV5RedMask = 0x00FF0000
    hdr.bV5GreenMask = 0x0000FF00
    hdr.bV5BlueMask = 0x000000FF
    hdr.bV5AlphaMask = 0xFF000000

    bits = ctypes.c_void_p()
    hcolor = _gdi32.CreateDIBSection(None, ctypes.byref(hdr), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    if not hcolor or not bits.value:
        raise OSError(ctypes.get_last_error(), "CreateDIBSection failed")

    hmask = _gdi32.CreateBitmap(w, h, 1, 1, None)
    if not hmask:
        _gdi32.DeleteObject(hcolor)
        raise OSError(ctypes.get_last_error(), "CreateBitmap failed")

    try:
        nbytes = w * h * 4
        raw = bytes(img.constBits())[:nbytes]
        ctypes.memmove(bits.value, raw, nbytes)
        ii = ICONINFO(fIcon=False, xHotspot=hot_x, yHotspot=hot_y, hbmMask=hmask, hbmColor=hcolor)
        hcur = _user32.CreateIconIndirect(ctypes.byref(ii))
        if not hcur:
            raise OSError(ctypes.get_last_error(), "CreateIconIndirect failed")
        return int(hcur)
    finally:
        _gdi32.DeleteObject(hcolor)
        _gdi32.DeleteObject(hmask)


def restore_system_cursor() -> None:
    """Reload the user's normal Windows cursors immediately."""
    try:
        _user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, 0)
    except Exception:
        pass


class DropletCursorManager:
    """Applies the Freefall droplet as the real Windows system cursor and restores it cleanly."""

    def __init__(self, draw_buddy_fn):
        self._draw_buddy = draw_buddy_fn
        self.active_state: str | None = None
        self.is_applied = False
        atexit.register(self.restore)

    def _canonical_state(self, state: str) -> str:
        if state in ("Confirm", "Paused", "Yield"):
            return "Paused"
        if state == "Done":
            return "Done"
        if state == "Error":
            return "Error"
        return "Working"

    def apply(self, state: str) -> bool:
        canon = self._canonical_state(state)
        if self.is_applied and self.active_state == canon:
            return True
        size = max(32, min(64, int(_user32.GetSystemMetrics(SM_CXCURSOR) or 32)))
        scale = size / 36.0
        img = QImage(size, size, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(scale, scale)
        p.translate(1.5, 1.5)
        self._draw_buddy(p, canon, 0.25)
        p.end()

        hot_x = max(0, min(size - 1, round(4.5 * scale)))
        hot_y = max(0, min(size - 1, round(4.5 * scale)))
        hcur = 0
        try:
            hcur = qimage_to_hcursor(img, hot_x, hot_y)
            applied_any = False
            for ocr_id in TARGET_CURSORS:
                dup = _user32.CopyIcon(hcur)
                if dup:
                    if _user32.SetSystemCursor(dup, ocr_id):
                        applied_any = True
                    else:
                        _user32.DestroyIcon(dup)
            if applied_any:
                self.active_state = canon
                self.is_applied = True
                return True
        except Exception:
            pass
        finally:
            if hcur:
                _user32.DestroyIcon(hcur)
        return False

    def restore(self) -> None:
        if self.is_applied:
            self.is_applied = False
            self.active_state = None
            restore_system_cursor()
