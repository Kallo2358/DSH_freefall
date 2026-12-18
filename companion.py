"""Windows port of FreefallClient/UI/BuddyViews.swift, Theme.swift and full-screen overlay.
Copyright (c) 2026 Freefall contributors. See FREEFALL-LICENSE.txt.
"""
import ctypes
import json
import math
import os
import queue
import sys
import threading
import time
from PySide6.QtCore import Qt, QPointF, QRectF, QTimer
from PySide6.QtGui import (
    QPainter,
    QPainterPath,
    QPen,
    QCursor,
    QFont,
    QColor,
    QLinearGradient,
    QRadialGradient,
    QFontMetrics,
)
from PySide6.QtWidgets import QApplication, QWidget
from sys_cursor import DropletCursorManager, restore_system_cursor

from ctypes import wintypes
messages = queue.SimpleQueue()
now = time.monotonic
user = ctypes.windll.user32
user.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_uint,
]
user.SetWindowPos.restype = wintypes.BOOL
HWND_TOPMOST = ctypes.c_void_p(-1)
SWP_TOPMOST_FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0200  # NOSIZE | NOMOVE | NOACTIVATE | NOOWNERZORDER
center = Qt.AlignCenter
last_elevate = 0.0


def elevate_topmost():
    """Keep ScreenGlow < Drop < Pill strictly above Windows context menus & popups without activating."""
    if '--preview' in sys.argv:
        return
    for w in (glow, drop, pill):
        if w is not None and w.isVisible():
            try:
                user.SetWindowPos(ctypes.c_void_p(int(w.winId())), HWND_TOPMOST, 0, 0, 0, 0, SWP_TOPMOST_FLAGS)
            except Exception:
                pass


def read():
    try:
        for line in sys.stdin:
            messages.put(json.loads(line))
    finally:
        messages.put({"state": "quit"})


def panel(interactive):
    flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
    if not interactive:
        flags |= Qt.WindowTransparentForInput
    return flags


class Glass(QWidget):
    def __init__(self, interactive=False):
        super().__init__(None, panel(interactive))
        self.interactive = interactive
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if not interactive:
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
        if '--preview' not in sys.argv:
            hwnd = ctypes.c_void_p(int(self.winId()))
            style = user.GetWindowLongW(hwnd, -20)
            extra = 0x08000000  # WS_EX_NOACTIVATE
            if not interactive:
                extra |= 0x00000020  # WS_EX_TRANSPARENT
            user.SetWindowLongW(hwnd, -20, style | extra)

    def nativeEvent(self, kind, message):
        from ctypes.wintypes import MSG
        if MSG.from_address(int(message)).message == 0x21:
            return True, 3  # MA_NOACTIVATE
        return super().nativeEvent(kind, message)


def state_accent(st):
    if st in ('Paused', 'Confirm', 'Yield'):
        return QColor('#FFBB2E')
    if st == 'Done':
        return QColor('#38C98B')
    if st == 'Error':
        return QColor('#FF5577')
    return QColor('#FF7246')


def buddy(p, state, age):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    c = QPointF(16, 16)
    paused = state in ('Paused', 'Confirm', 'Yield')
    hi, lo = ('#FFBB2E', '#E8A010') if paused else ('#FF5577', '#E3365A') if state == 'Error' else ('#FF9C73', '#F0582B')
    glow = QRadialGradient(16, 20, 21)
    glow.setColorAt(0, QColor(hi))
    glow.setColorAt(1, Qt.transparent)
    p.setOpacity(.52)
    p.setBrush(glow)
    p.drawEllipse(QPointF(16, 20), 21, 21)
    p.setOpacity(1)
    if state == 'Done' and age < .6:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor('#38C98B'), 2))
        p.setOpacity(.5 * (1 - age / .6))
        r = 6.6 + 17.6 * age / .6
        p.drawEllipse(c, r, r)
        p.setOpacity(1)
    path = QPainterPath(QPointF(3, 3))
    path.lineTo(18.43, 7.34)
    path.arcTo(QRectF(7, 7, 18, 18), 74.32, -238.64)
    path.closeSubpath()
    grad = QLinearGradient(3, 3, 24, 25)
    grad.setColorAt(0, QColor(hi))
    if not paused and state != 'Error':
        grad.setColorAt(.6, QColor('#FF7246'))
    grad.setColorAt(1, QColor(lo))
    p.fillPath(path, grad)
    if state == 'Thinking':
        t = (age % 1.45) * 34 - 9
        band = QLinearGradient(t - 6, 0, t + 6, 6)
        for k, v in [(0, 0), (.5, 190), (1, 0)]:
            band.setColorAt(k, QColor(255, 255, 255, v))
        p.fillPath(path, band)
    p.strokePath(path, QPen(QColor(255, 255, 255, 245), 1.6))
    p.save()
    p.translate(12.5, 12.5)
    p.rotate(-45)
    p.setBrush(QColor(255, 255, 255, 90))
    p.setPen(Qt.NoPen)
    p.drawEllipse(QPointF(), 4.5, 3)
    p.restore()
    p.setBrush(Qt.white)
    p.setPen(Qt.NoPen)
    if paused:
        for x in [12.7, 17.1]:
            p.drawRoundedRect(QRectF(x, 12.5, 2.2, 7), .8, .8)
    if state == 'Done':
        p.setPen(QPen(Qt.white, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(13, 16), QPointF(15.5, 18.5))
        p.drawLine(QPointF(15.5, 18.5), QPointF(19, 13.5))
    if state == 'Error':
        p.setPen(Qt.white)
        p.drawText(QRectF(10, 9, 12, 14), center, '!')
    p.restore()


font = QFont('Microsoft YaHei UI')
font.setPixelSize(13)
font.setWeight(QFont.DemiBold)

banner_font = QFont('Microsoft YaHei UI')
banner_font.setPixelSize(12)
banner_font.setWeight(QFont.DemiBold)


class ScreenGlow(Glass):
    """Click-through full-screen glowing perimeter + top status bar."""

    def __init__(self):
        super().__init__(interactive=False)
        self.sync_screen()

    def sync_screen(self):
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.geometry()
            if self.geometry() != geo:
                self.setGeometry(geo)

    def paintEvent(self, event):
        if state == 'Hidden':
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        age = now() - start
        accent = state_accent(state)
        pulse = 0.72 + 0.28 * math.sin(age * 3.2) if state in ('Thinking', 'Working', 'Confirm', 'Yield') else max(0.0, 1.0 - age / 1.4)

        # Vivid layered inner perimeter glow around the entire screen
        p.setBrush(Qt.NoBrush)
        for layer, (inset, width, alpha) in enumerate([
            (2.0, 4.0, int(235 * pulse)),
            (6.0, 5.0, int(140 * pulse)),
            (11.5, 7.0, int(68 * pulse)),
            (18.0, 9.0, int(30 * pulse)),
        ]):
            col = QColor(accent)
            col.setAlpha(max(0, min(255, alpha)))
            p.setPen(QPen(col, width))
            p.drawRoundedRect(QRectF(inset, inset, w - 2 * inset, h - 2 * inset), 10, 10)

        # Compact top-center full-screen status banner
        if banner_text or state in ('Thinking', 'Working', 'Confirm', 'Yield', 'Paused', 'Done', 'Error'):
            p.setFont(banner_font)
            fm = QFontMetrics(banner_font)
            if state == 'Confirm':
                text = 'Freefall 请求授权操控桌面 · 请点击「立即执行」或按 Esc 取消'
            elif state == 'Yield':
                text = banner_text or '检测到你在操作，已暂时礼让 · 停止操作后自动继续（双击 Esc 彻底停止）'
            elif state == 'Done':
                text = f'Freefall 已完成 · {banner_text or label}'
            elif state == 'Paused':
                text = f'Freefall 已停止 · {banner_text or label}'
            elif state == 'Error':
                text = f'Freefall 已中断 · {banner_text or label}'
            else:
                detail = banner_text or label or '正在操控桌面'
                text = f'Freefall 正在操控桌面 · {detail} · 动鼠标暂让，双击 Esc 停止'
            max_w = min(w - 80, 760)
            elided = fm.elidedText(text, Qt.ElideRight, max_w - 36)
            bw = min(max_w, fm.horizontalAdvance(elided) + 38)
            bh = 28
            bx = (w - bw) / 2
            by = 10
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(22, 24, 32, 215))
            p.drawRoundedRect(QRectF(bx, by, bw, bh), 14, 14)
            border_col = QColor(accent)
            border_col.setAlpha(185)
            p.setPen(QPen(border_col, 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(bx, by, bw, bh), 14, 14)
            p.setPen(Qt.NoPen)
            p.setBrush(accent)
            p.drawEllipse(QPointF(bx + 14, by + bh / 2), 3.8, 3.8)
            p.setPen(QColor('#F5F6FA'))
            p.drawText(QRectF(bx + 24, by, bw - 32, bh), Qt.AlignVCenter | Qt.AlignLeft, elided)

        p.end()


class Drop(Glass):
    def __init__(self):
        super().__init__(interactive=False)
        self.resize(480, 360)
        self.trail = []

    def follow(self, pos):
        self.move(pos.x() - 240, pos.y() - 180)
        self.trail = [(t, q) for t, q in self.trail if now() - t < .22]
        if state == 'Working':
            self.trail.append((now(), pos))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for t, q in self.trail:
            k = max(0, 1 - (now() - t) / .22)
            p.setBrush(QColor(255, 114, 70, int(152 * k)))
            p.drawEllipse(QPointF(q - self.pos()), 4 * k, 4 * k)
        age = now() - start
        if state in ("Done", "Working") and ripple and age < .6:
            p.setPen(QPen(QColor(255, 114, 70, int(175 * (1 - age / .6))), 2))
            p.setBrush(Qt.NoBrush)
            radius = 6 + 40 * (1 - (1 - age / .6) ** 2)
            p.drawEllipse(QPointF(240, 180), radius, radius)
        if not (cursor_mgr is not None and cursor_mgr.is_applied):
            p.translate(237, 177)
            if state == 'Error' and age < .36:
                p.translate(4 * math.sin(35 * age), 0)
            if state == 'Thinking':
                p.translate(0, -1.5 * math.sin(age * 4))
            buddy(p, state, age)
        p.end()


class Pill(Glass):
    def __init__(self):
        super().__init__(interactive=True)
        self.setFont(font)
        self.setMouseTracking(True)
        self.buttons = {}
        self.down = None

    def place(self, pos):
        fm = QFontMetrics(font)
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        width = min(area.width() - 24, max(140, fm.horizontalAdvance(label) + (270 if state == 'Confirm' else 82)))
        self.resize(width, 66)
        if state == 'Confirm':
            x = max(area.left(), min(area.right() - width, pos.x() + 12 - width // 2))
            y = pos.y() + 27 if pos.y() + 97 < area.bottom() else pos.y() - 75
            if y < area.top() + 42:
                y = area.top() + 44
        else:
            # Dock non-confirm status/stop pill cleanly in bottom-left corner so it NEVER
            # covers dialogs, menus, or buttons near the cursor and never intercepts clicks!
            x = area.left() + 18
            y = area.bottom() - 72
        self.move(x, y)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(font)
        w = self.width()
        dark = QApplication.palette().window().color().lightness() < 128
        ink = QColor('#F3F4F7' if dark else '#15171C')
        muted = QColor('#A4A9B5' if dark else '#5A606C')
        orange = QColor('#FF7246' if dark else '#FF6233')
        p.setPen(Qt.NoPen)
        for n in range(12, 0, -1):
            p.setBrush(QColor(0, 0, 0, 2 + (12 - n)))
            p.drawRoundedRect(QRectF(14 - n, 20 - n, w - 28 + 2 * n, 34 + 2 * n), 17 + n, 17 + n)
        p.setPen(QPen(QColor(128, 128, 128, 55), 1))
        p.setBrush(QColor('#1E2028' if dark else '#FAFAFA'))
        p.drawRoundedRect(QRectF(14, 14, w - 28, 34), 17, 17)
        self.buttons = {}
        if state == 'Confirm':
            left, right = 48, w - 202
            n = max(0, 30 - (now() - start))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#F2A600'), 2.2))
            p.drawArc(QRectF(21, 20, 22, 22), 90 * 16, -int(5760 * n / 30))
            p.setPen(ink)
            p.drawText(QRectF(20, 19, 24, 24), center, str(math.ceil(n)))
            p.setPen(muted)
            p.drawText(QRectF(right, 14, 56, 34), center, f'{math.ceil(n)} 秒')
            p.setPen(QColor(128, 128, 128, 80))
            p.drawLine(w - 147, 22, w - 147, 40)
            for key, x, title in [('cancel', w - 139, '取消'), ('allow', w - 79, '立即执行')]:
                rect = QRectF(x, 19, 62, 24)
                self.buttons[key] = rect
                p.setPen(Qt.NoPen)
                if key == 'cancel' or rect.contains(self.mapFromGlobal(QCursor.pos())):
                    p.setBrush(QColor(128, 128, 128, 44))
                    p.drawRoundedRect(rect, 12, 12)
                p.setPen(ink if key == 'cancel' else orange)
                p.drawText(rect, center, title)
        else:
            left, right = 37, w - 44
            p.setPen(Qt.NoPen)
            p.setBrush(QColor({'Done': '#38C98B', 'Error': '#FF5577', 'Paused': '#FFBB2E', 'Yield': '#FFBB2E'}.get(state, '#FF7246')))
            p.drawEllipse(QPointF(27, 31), 3, 3)
            if state in ('Thinking', 'Working', 'Yield'):
                self.buttons['stop'] = QRectF(w - 42, 18, 25, 26)
                p.setBrush(QColor(128, 128, 128, 52))
                p.drawEllipse(QPointF(w - 30, 31), 10, 10)
                p.setBrush(ink)
                p.drawRoundedRect(QRectF(w - 34, 27, 8, 8), 2, 2)
        p.setPen(ink)
        avail = max(40, int(right - left))
        shown = QFontMetrics(font).elidedText(label, Qt.ElideRight, avail)
        p.drawText(QRectF(left, 14, avail, 34), Qt.AlignVCenter | Qt.AlignLeft, shown)
        p.end()

    def hit(self, e):
        return next((k for k, v in self.buttons.items() if v.contains(e.position())), None)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.down = self.hit(e)

    def mouseReleaseEvent(self, e):
        if self.down and self.down == self.hit(e) and e.button() == Qt.LeftButton:
            answer(self.down)
        self.down = None


state = 'Hidden'
ripple = False
start = now()
label = ''
banner_text = ''
ident = 0
anchor = QPointF(0, 0).toPoint()
glow = None
drop = None
pill = None
cursor_mgr = None
timer = None
app = None
esc_down_prev = False
last_esc_press = 0.0


def answer(key):
    global state
    if state == 'Confirm' and now() - start >= 30:
        key = 'cancel'
    print(json.dumps(dict(id=ident, key=key)), flush=True)
    state = 'Hidden'
    pill.hide()
    drop.hide()
    if glow is not None:
        glow.hide()
    if cursor_mgr is not None:
        cursor_mgr.restore()


def tick():
    global state, start, label, banner_text, ident, anchor, ripple, last_elevate, esc_down_prev, last_esc_press
    state_changed = False
    while not messages.empty():
        state_changed = True
        m = messages.get()
        state = m['state']
        if state == 'quit':
            if cursor_mgr is not None:
                cursor_mgr.restore()
            app.quit()
            return
        ident = m.get('id', 0)
        ripple = m.get('ripple', False)
        label = m.get('label', {'Thinking': '思考中', 'Working': '操作中', 'Yield': '已礼让，待你停手后继续', 'Paused': '已停止', 'Done': '已完成', 'Error': '操作失败'}.get(state, ''))
        banner_text = m.get('banner', label)
        start = now()
        anchor = QCursor.pos()
        if m.get('center_top'):
            screen = QApplication.primaryScreen()
            if screen:
                area = screen.availableGeometry()
                anchor = QPointF(area.center().x(), area.top() + 56).toPoint()
        elif 'point' in m:
            anchor = QPointF(*m['point']).toPoint()
            for screen in app.screens():
                origin = screen.geometry().topLeft()
                point = origin + ((anchor - origin) / screen.devicePixelRatio())
                if screen.geometry().contains(point):
                    anchor = point
                    break
        pill.down = None
        pill.buttons = {}
        pill.place(anchor)
        if state != 'Hidden':
            if cursor_mgr is not None and '--preview' not in sys.argv:
                cursor_mgr.apply(state)
            if glow is not None:
                glow.sync_screen()
                glow.show()
            drop.show()
            pill.show()
    age = now() - start
    esc_down = bool(user.GetAsyncKeyState(27) & 0x8000)
    esc_edge = esc_down and not esc_down_prev
    esc_down_prev = esc_down
    if state == 'Confirm' and (age >= 30 or esc_down):
        answer('cancel')
        return
    if state in ('Thinking', 'Working', 'Yield') and esc_edge:
        t_esc = now()
        if t_esc - last_esc_press <= 1.0:
            last_esc_press = 0.0
            answer('stop')
            return
        last_esc_press = t_esc
    if state in ('Done', 'Error', 'Paused') and age > 1.6 or state == 'Thinking' and age > 35:
        state = 'Hidden'
    if state == 'Hidden':
        timer.setInterval(100)
        pill.hide()
        drop.hide()
        if glow is not None:
            glow.hide()
        if cursor_mgr is not None:
            cursor_mgr.restore()
        return
    if timer.interval() != 16:
        timer.setInterval(16)
    pos = anchor if state == 'Confirm' else QCursor.pos()
    drop.follow(pos)
    pill.update()
    if glow is not None:
        glow.update()
    t_now = now()
    if state_changed or (t_now - last_elevate >= 0.12):
        last_elevate = t_now
        elevate_topmost()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    state = 'Hidden'
    ripple = False
    start = now()
    glow = ScreenGlow()
    drop = Drop()
    pill = Pill()
    if '--preview' in sys.argv:
        from PySide6.QtGui import QPixmap
        label = 'Freefall 桌面操控  ·  在桌面创建测试文本并写入内容'
        state = 'Confirm'
        pill.place(QCursor.pos())
        canvas = QPixmap(pill.width(), 120)
        canvas.fill(QColor('#CBD5E9'))
        p = QPainter(canvas)
        p.translate(canvas.width() / 2 - 28, 0)
        p.scale(2, 2)
        buddy(p, state, .2)
        p.resetTransform()
        pill.render(p, QPointF(0, 54).toPoint())
        p.end()
        canvas.save('preview.png')
    else:
        cursor_mgr = DropletCursorManager(buddy)
        hwnds = [int(glow.winId()), int(drop.winId()), int(pill.winId())]
        print(json.dumps(dict(ready=True, pid=os.getpid(), hwnds=hwnds)), flush=True)
        threading.Thread(target=read, daemon=True).start()
        timer = QTimer()
        timer.timeout.connect(tick)
        timer.start(16)
        try:
            sys.exit(app.exec())
        finally:
            cursor_mgr.restore()
