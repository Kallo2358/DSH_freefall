"""Comprehensive unit, lifecycle, and live Windows GUI tests for `computer_session.DesktopSession`."""
import asyncio
import io
import time
from PIL import Image

from computer_session import DesktopSession, EXTRA_VKS, _normalize_action_item
from freefall.clock import SessionClock
from freefall.safety import SafetyGate
from freefall.types import DisplayGeometry, Frame
from ui_tree import UIElement


class DummyHud:
    def __init__(self):
        self.stopped = False
        self.kill = None
        self.point = None
        self.hwnds = set()
        self.events = []

    def reset(self):
        self.stopped = False

    def send(self, state, **kwargs):
        self.events.append((state, kwargs))


class FakeMonitor:
    def __init__(self, killswitch, on_user_input=None, on_kill=None):
        self.killswitch = killswitch
        self.on_user_input = on_user_input
        self.on_kill = on_kill
        self.last_input = None
        self.error = None
        self.stopped_called = False

    def start(self):
        return self

    def stop(self):
        self.stopped_called = True

    def trigger_user(self):
        self.last_input = time.monotonic()
        if self.on_user_input:
            self.on_user_input("mouse_move", None, self.last_input)

    def trigger_double_esc(self):
        now = time.monotonic()
        self.killswitch.on_escape(now)
        self.killswitch.on_escape(now + 0.1)
        if self.on_kill:
            self.on_kill()

    def idle_for(self):
        if self.last_input is None:
            return float("inf")
        return time.monotonic() - self.last_input


def fake_grab(clock, max_edge=1000):
    img = Image.new("RGB", (1000, 625), (36, 42, 54))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return Frame(buf.getvalue(), 1000, 625, clock.now(), display=DisplayGeometry(0, 0, 0, 2560, 1600, 1))


async def test_session_lifecycle():
    hud = DummyHud()
    clock = SessionClock()
    gate = SafetyGate()
    confirms = []
    monitors = []

    def make_mon(ks, on_user_input=None, on_kill=None):
        m = FakeMonitor(ks, on_user_input=on_user_input, on_kill=on_kill)
        monitors.append(m)
        return m

    sess = DesktopSession(
        hud=hud,
        gate=gate,
        clock=clock,
        confirm_task_fn=lambda g: (confirms.append(g), True)[1],
        capture_fn=fake_grab,
        monitor_factory=make_mon,
        resume_idle_s=0.15,
    )

    # 1. Observe only + zoom crop (no confirmation popup!)
    meta0, img0, zoom0 = await sess.run_batch(actions=[], zoom=[100, 100, 200, 200], dry_run=True)
    assert meta0["status"] == "ok" and meta0["session_active"] is False
    assert len(confirms) == 0
    assert img0 and img0.startswith(b"\xff\xd8")
    assert zoom0 and zoom0.startswith(b"\xff\xd8")
    print("1. observe + 2.5x zoom OK (0 confirms)")

    # 2. Batch 1 activates session; Batch 2 runs with ZERO extra confirmations (even delete / newline / numpad / drag!)
    sess.last_ui_elems = [UIElement(1, "按钮", "确定", 500, 500)]
    meta1, img1, _ = await sess.run_batch(
        goal="在 Blender 建模立体徽章",
        phase="1/3 清场并打开添加菜单",
        actions=[
            {"type": "focus", "window": "Blender"},
            {"type": "ime", "mode": "en"},
            {"type": "click", "x": 200, "y": 260},
            {"type": "key", "keys": "a"},
            {"type": "key", "keys": "x"},
            {"type": "key", "keys": "return"},
            {"type": "key", "keys": "shift+a"},
        ],
        dry_run=True,
    )
    assert meta1["status"] == "ok" and meta1["session_active"] is True
    assert len(meta1["executed"]) == 7, meta1
    assert not meta1["errors"], meta1

    # Batch 2: mixed dict + #N + middle drag + newline type + string shorthand + blocked shell open
    meta2, img2, _ = await sess.run_batch(
        phase="2/3 缩放底盘并旋转视角",
        actions=[
            {"type": "click", "element": 1},
            {"type": "type", "text": "0.18\n"},
            {"type": "key", "keys": "shift+delete"},
            {"type": "key", "keys": "numpad7"},
            {"type": "drag", "x1": 400, "y1": 400, "x2": 550, "y2": 360, "button": "middle"},
            {"type": "open", "target": "powershell"},  # must be blocked!
            'press ctrl+z',
        ],
        dry_run=True,
    )
    assert meta2["status"] == "ok" and meta2["session_active"] is True
    assert any("已阻止" in e for e in meta2["errors"]), meta2["errors"]
    assert any("按键 return" in x for x in meta2["executed"]), meta2["executed"]
    assert any("拖拽(middle)" in x for x in meta2["executed"]), meta2["executed"]
    print("2. multi-batch (0 mid-task popups, #N, numpad, middle-drag, shell-guard) OK")

    # 3. User yield & auto-resume
    sess.user_yielded = True
    sess.monitor = make_mon(sess.hard_stop, sess._on_user_input, sess._on_hard_kill)
    sess.monitor.last_input = time.monotonic()
    meta3, img3, _ = await sess.run_batch(actions=[{"type": "key", "keys": "s"}], dry_run=True)
    assert meta3["status"] == "ok" and meta3["session_active"] is True
    assert any(s == "Yield" for s, _ in hud.events)
    print("3. user yield & auto-resume OK")

    # 4. Clean finish with done="..."
    meta4, img4, _ = await sess.run_batch(done="徽章建模已完成", dry_run=True)
    assert meta4["status"] == "completed" and meta4["session_active"] is False
    assert any(s == "Done" for s, _ in hud.events)
    assert sess.monitor is None
    print("4. done completion & cleanup OK")

    # 5. Double-Esc hard-stop immediately terminates active session
    sess.active = True
    sess.hard_stop = sess.hard_stop
    sess.monitor = make_mon(sess.hard_stop, sess._on_user_input, sess._on_hard_kill)
    sess.monitor.trigger_double_esc()
    meta5, img5, _ = await sess.run_batch(actions=[{"type": "click", "x": 100, "y": 100}], dry_run=True)
    assert meta5["status"] == "stopped_by_user" and meta5["session_active"] is False
    assert sess.monitor is None
    print("5. double-Esc hard-stop OK")

    # 6. Action normalization check (Claude-style aliases & coordinate arrays)
    a1 = _normalize_action_item({"action": "left_click", "coordinate": [320, 480]}, [])
    assert a1["type"] == "click" and a1["x"] == 320 and a1["y"] == 480
    a2 = _normalize_action_item({"type": "middle_drag", "start_coordinate": [100, 100], "end_coordinate": [200, 200]}, [])
    assert a2["type"] == "drag" and a2["button"] == "middle" and a2["x2"] == 200
    assert "numpad7" in EXTRA_VKS and "numpad." in EXTRA_VKS
    print("6. Claude-style action normalization & Numpad VKs OK")


async def test_live_tk_gui():
    """Real live Windows GUI test on an isolated temporary Tkinter window (clicks, types Chinese, reads back)."""
    import threading
    import tkinter as tk
    import win32gui as gui

    ready = threading.Event()
    result_box = {"text": "", "clicked": False, "hwnd": 0, "rect": (0, 0, 0, 0), "btn_rect": (0, 0, 0, 0)}

    def run_tk():
        root = tk.Tk()
        root.title("FreefallLiveTestWindow")
        root.geometry("460x220+260+180")
        root.attributes("-topmost", True)
        entry = tk.Entry(root, font=("Microsoft YaHei", 14), width=26)
        entry.pack(pady=24)

        def on_click():
            result_box["clicked"] = True
            result_box["text"] = entry.get()

        btn = tk.Button(root, text="确认提交", font=("Microsoft YaHei", 13), width=16, command=on_click)
        btn.pack(pady=12)
        root.update()
        result_box["hwnd"] = int(root.winfo_id())
        result_box["rect"] = (
            entry.winfo_rootx(),
            entry.winfo_rooty(),
            entry.winfo_rootx() + entry.winfo_width(),
            entry.winfo_rooty() + entry.winfo_height(),
        )
        result_box["btn_rect"] = (
            btn.winfo_rootx(),
            btn.winfo_rooty(),
            btn.winfo_rootx() + btn.winfo_width(),
            btn.winfo_rooty() + btn.winfo_height(),
        )
        ready.set()
        root.after(6000, root.destroy)
        root.mainloop()

    th = threading.Thread(target=run_tk, daemon=True)
    th.start()
    assert ready.wait(4.0), "Tkinter test window failed to open"
    await asyncio.sleep(0.25)

    # Check if screen capture is available (may be locked if session desktop is inactive)
    import ctypes
    u32 = ctypes.windll.user32
    sw, sh = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
    try:
        from agent_loop import grab_primary_frame
        _ = grab_primary_frame(SessionClock(), max_edge=640)
    except OSError:
        print("7. live GUI test skipped (Windows desktop locked/inactive right now)")
        return

    ex1, ey1, ex2, ey2 = result_box["rect"]
    bx1, by1, bx2, by2 = result_box["btn_rect"]
    entry_nx = round(((ex1 + ex2) / 2) * 1000 / sw)
    entry_ny = round(((ey1 + ey2) / 2) * 1000 / sh)
    btn_nx = round(((bx1 + bx2) / 2) * 1000 / sw)
    btn_ny = round(((by1 + by2) / 2) * 1000 / sh)

    hud = DummyHud()
    sess = DesktopSession(
        hud=hud,
        gate=SafetyGate(),
        clock=SessionClock(),
        confirm_task_fn=lambda _: True,
    )
    t0 = time.monotonic()
    try:
        meta, img, _ = await sess.run_batch(
            goal="实时测试窗口输入与点击",
            phase="1/1 输入中文并点击确认",
            actions=[
                {"type": "focus", "window": "FreefallLiveTestWindow"},
                {"type": "click", "x": entry_nx, "y": entry_ny},
                {"type": "type", "text": "Freefall顺畅测试OK"},
                {"type": "click", "x": btn_nx, "y": btn_ny},
            ],
            done="实时测试完成",
            dry_run=False,
        )
        dt = time.monotonic() - t0
        await asyncio.sleep(0.2)
        print(f"7. LIVE WINDOWS GUI E2E: {dt:.2f}s | clicked={result_box['clicked']} | text={result_box['text']!r} | status={meta['status']}")
        assert result_box["clicked"] is True, f"Button not clicked! meta={meta}"
        assert result_box["text"] == "Freefall顺畅测试OK", f"Got {result_box['text']!r}"
        assert dt < 4.0, f"Batch took too long: {dt:.2f}s"
    finally:
        sess.close(state="")


async def main():
    await test_session_lifecycle()
    await test_live_tk_gui()
    print("ALL_COMPUTER_SESSION_TESTS_PASSED")


asyncio.run(main())
