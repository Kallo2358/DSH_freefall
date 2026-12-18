"""Direct Claude-Computer-Use-style persistent Windows desktop session for DSH + Freefall.

Instead of delegating control to a separate crippled sub-agent loop, this module lets
DSH's OWN full LLM brain (with full reasoning, web research, and multimodal context)
drive Windows directly through fluent multi-action batches (`freefall_computer`):

- One task-level Chinese confirmation pill at the start of a session; zero mid-task popups.
- Persistent full-screen orange glow border + top live status bar + native Windows
  droplet cursor (`SetSystemCursor`) + background `UserInputMonitor` across turns.
- Smooth user-yield on mouse/keyboard movement (auto-resumes after 1.2s idle);
  instant hard-stop + guaranteed system cursor restore on double-Esc, Stop button,
  `done="..."`, or `freefall_stop()`.
- Rich fast primitives: `focus`, `open`, `ime`, `#N` UIA element clicks/typing,
  smooth cursor glides, middle-mouse drag (Blender orbit), Numpad keys, `scroll`,
  and on-demand 2.5x `zoom` crops on a crisp `1000px` 0-1000 annotated grid.
"""
from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
import json
import time
from typing import Any, Callable

import win32gui as gui

from freefall._win32 import OUR_TAG, ensure_dpi_aware
from freefall.act.events import OSEvent
from freefall.act.executor import Executor
from freefall.act.interrupt import UserInputMonitor
from freefall.act.windows import (
    BUTTON_DOWN,
    BUTTON_UP,
    EXTENDED_VKS,
    KEYEVENTF_EXTENDEDKEY,
    KEYEVENTF_KEYUP,
    WindowsBackend,
    _key_input,
    _mouse_input,
)
from freefall.clock import SessionClock
from freefall.commands import Command, parse_line
from freefall.safety import KillSwitch, SafetyGate
from freefall.types import DisplayGeometry, Frame

from agent_loop import (
    _bring_window_to_front,
    _cmd_target_point,
    _launch_os_target,
    _needs_auto_english_ime,
    annotate_frame_for_planner,
    build_zoom_crop,
    describe_command_zh,
    ensure_ime_mode,
    frame_diff_ratio,
    grab_primary_frame,
    is_blocked_shell_open,
    parse_extended_line,
    smooth_move_mouse,
)
from ui_tree import UIElement, foreground_info, inspect_screen_elements

ensure_dpi_aware()

# Extended virtual keys missing from upstream freefall WindowsBackend (e.g. Blender Numpad views!)
EXTRA_VKS = {
    "numpad0": 0x60,
    "num0": 0x60,
    "numpad1": 0x61,
    "num1": 0x61,
    "numpad2": 0x62,
    "num2": 0x62,
    "numpad3": 0x63,
    "num3": 0x63,
    "numpad4": 0x64,
    "num4": 0x64,
    "numpad5": 0x65,
    "num5": 0x65,
    "numpad6": 0x66,
    "num6": 0x66,
    "numpad7": 0x67,
    "num7": 0x67,
    "numpad8": 0x68,
    "num8": 0x68,
    "numpad9": 0x69,
    "num9": 0x69,
    "numpad.": 0x6E,
    "numpad_decimal": 0x6E,
    "num.": 0x6E,
    "numpad+": 0x6B,
    "numpad-": 0x6D,
    "numpad*": 0x6A,
    "numpad/": 0x6F,
    "insert": 0x2D,
    "printscreen": 0x2C,
}

MOD_VKS = {
    "ctrl": 0xA2,
    "control": 0xA2,
    "shift": 0xA0,
    "alt": 0xA4,
    "option": 0xA4,
    "win": 0x5B,
    "cmd": 0x5B,
    "super": 0x5B,
}

SESSION_IDLE_TTL_S = 600.0  # 10 minutes idle auto-expire


def _restore_system_cursors() -> None:
    try:
        ctypes.windll.user32.SystemParametersInfoW(0x0057, 0, None, 0)
    except Exception:
        pass


def _send_extra_key_chord(backend: WindowsBackend, keys_str: str) -> bool:
    """Handle key chords containing Numpad / extra keys not in upstream VK_NAMES."""
    parts = [p.strip().lower() for p in keys_str.split("+") if p.strip()]
    if not parts:
        return False
    if not any(p in EXTRA_VKS for p in parts):
        return False
    mods: list[int] = []
    main_vk: int | None = None
    for p in parts:
        if p in MOD_VKS:
            mods.append(MOD_VKS[p])
        elif p in EXTRA_VKS:
            main_vk = EXTRA_VKS[p]
        else:
            return False
    if main_vk is None:
        return False
    inputs = []
    for mv in mods:
        inputs += backend._vk_inputs(mv, up=False)
    inputs += backend._vk_inputs(main_vk, up=False)
    inputs += backend._vk_inputs(main_vk, up=True)
    for mv in reversed(mods):
        inputs += backend._vk_inputs(mv, up=True)
    backend._dispatch(inputs)
    return True


def _norm_to_px(x: float, y: float, display: DisplayGeometry) -> tuple[int, int]:
    cx = max(0.0, min(1000.0, float(x)))
    cy = max(0.0, min(1000.0, float(y)))
    px = int(display.x + (cx + 0.5) * display.width_pt / 1000.0)
    py = int(display.y + (cy + 0.5) * display.height_pt / 1000.0)
    return px, py


def _normalize_action_item(item: Any, ui_elems: list[UIElement]) -> dict[str, Any]:
    """Accept either a structured dict action or a concise DSL string command."""
    if isinstance(item, str):
        return {"_raw": item.strip()}
    if not isinstance(item, dict):
        return {"type": "invalid", "error": f"不支持的动作格式：{type(item).__name__}"}

    act = dict(item)
    t = str(act.get("type") or act.get("action") or "").strip().lower()
    # Normalize common Claude Computer Use aliases
    alias_map = {
        "left_click": "click",
        "single_click": "click",
        "mouse_move": "move",
        "hover": "move",
        "double": "double_click",
        "right": "right_click",
        "middle_click": "middle_click",
        "left_click_drag": "drag",
        "middle_drag": "drag",
        "press": "key",
        "hotkey": "key",
        "keypress": "key",
        "type_text": "type",
        "input": "type",
        "sleep": "wait",
    }
    if t == "middle_drag":
        act.setdefault("button", "middle")
    t = alias_map.get(t, t)
    act["type"] = t

    # Resolve UIA `#N` element ID if provided (`element: 5` or `element: "#5"`)
    el_ref = act.get("element")
    if el_ref is not None and str(el_ref).strip():
        try:
            idx = int(str(el_ref).strip().lstrip("#"))
        except ValueError:
            return {"type": "invalid", "error": f"无效的控件编号：{el_ref}"}
        match = next((e for e in ui_elems if e.idx == idx), None)
        if match is None:
            return {"type": "invalid", "error": f"控件 #{idx} 不在当前列表中，请改用坐标或重新观察"}
        act["x"] = match.cx
        act["y"] = match.cy
        act["_ui_name"] = f'#{match.idx} "{match.name}"'

    # Support Claude-style `coordinate: [x, y]`
    if "coordinate" in act and isinstance(act["coordinate"], (list, tuple)) and len(act["coordinate"]) >= 2:
        act.setdefault("x", act["coordinate"][0])
        act.setdefault("y", act["coordinate"][1])
    if "start_coordinate" in act and isinstance(act["start_coordinate"], (list, tuple)) and len(act["start_coordinate"]) >= 2:
        act.setdefault("x1", act["start_coordinate"][0])
        act.setdefault("y1", act["start_coordinate"][1])
    if "end_coordinate" in act and isinstance(act["end_coordinate"], (list, tuple)) and len(act["end_coordinate"]) >= 2:
        act.setdefault("x2", act["end_coordinate"][0])
        act.setdefault("y2", act["end_coordinate"][1])

    return act


class DesktopSession:
    """Manages one live, user-authorized Windows desktop control session driven directly by DSH."""

    def __init__(
        self,
        *,
        hud,
        gate: SafetyGate,
        clock: SessionClock,
        confirm_task_fn: Callable[[str], bool],
        capture_fn: Callable[[SessionClock, int], Frame] | None = None,
        backend: WindowsBackend | None = None,
        monitor_factory: Callable[..., object] | None = None,
        resume_idle_s: float = 1.2,
    ) -> None:
        self.hud = hud
        self.gate = gate
        self.clock = clock
        self.confirm_task_fn = confirm_task_fn
        self.grab = capture_fn or grab_primary_frame
        self.backend = backend or WindowsBackend()
        self.monitor_factory = monitor_factory
        self.resume_idle_s = resume_idle_s

        self.active = False
        self.goal = ""
        self.phase = ""
        self.last_activity_t = 0.0
        self.last_jpeg: bytes | None = None
        self.last_ui_elems: list[UIElement] = []
        self.last_fg = ""

        self.hard_stop = KillSwitch()
        self.step_stop = KillSwitch()
        self.user_yielded = False
        self.monitor = None
        self.executor = Executor(self.backend, self.clock, self.step_stop, live=True)

    def _on_user_input(self, kind, keycode, at) -> None:
        self.user_yielded = True
        self.step_stop.trigger("用户临时操作")

    def _on_hard_kill(self) -> None:
        self.step_stop.trigger("双击 Esc 停止")

    def _reset_step_executor(self) -> None:
        self.executor.release_all()
        self.user_yielded = False
        self.step_stop = KillSwitch()
        self.executor = Executor(self.backend, self.clock, self.step_stop, live=True)

    def _start_monitor(self) -> None:
        if self.monitor is None:
            factory = self.monitor_factory or UserInputMonitor
            self.monitor = factory(
                self.hard_stop,
                on_user_input=self._on_user_input,
                on_kill=self._on_hard_kill,
            ).start()
            if getattr(self.monitor, "error", None):
                raise RuntimeError(self.monitor.error)

    def _stop_monitor(self) -> None:
        if self.monitor is not None:
            try:
                self.monitor.stop()
            except Exception:
                pass
            self.monitor = None

    def close(self, *, state: str = "Paused", label: str = "已结束", banner: str = "已结束", ripple: bool = False) -> None:
        """Cleanly terminate the session, stop hooks, restore original system cursor, and update HUD."""
        try:
            self.executor.release_all()
        except Exception:
            pass
        self._stop_monitor()
        self.active = False
        self.user_yielded = False
        self.hud.kill = None
        if state:
            try:
                self.hud.send(state, label=label, banner=banner, ripple=ripple)
            except Exception:
                pass
        _restore_system_cursors()

    def _check_expired(self) -> None:
        if self.active and (time.monotonic() - self.last_activity_t > SESSION_IDLE_TTL_S):
            self.close(state="Paused", label="会话超时已释放", banner="长时间无操作，已自动释放桌面控制")

    async def _wait_for_user_idle(self) -> bool:
        """Yield politely while user operates mouse/keyboard; return False only if hard-stopped."""
        self.executor.release_all()
        self.hud.send(
            "Yield",
            label="已礼让，停手后自动继续",
            banner=f"检测到你在操作，已暂时礼让 · 停止操作 {self.resume_idle_s:.1f} 秒后自动继续（双击 Esc 停止）",
        )
        while True:
            if self.hard_stop.stopped or self.hud.stopped:
                return False
            idle = self.monitor.idle_for() if self.monitor is not None else self.resume_idle_s
            if idle >= self.resume_idle_s:
                self._reset_step_executor()
                return True
            await asyncio.sleep(0.08)

    async def _wait_for_window_change(self, prev_hwnd: int, timeout_s: float = 2.0) -> str:
        end_t = time.monotonic() + timeout_s
        while time.monotonic() < end_t:
            if self.hard_stop.stopped or self.hud.stopped or self.user_yielded:
                break
            cur_hwnd, cur_title, cur_proc = foreground_info()
            if cur_hwnd and cur_hwnd != prev_hwnd:
                await asyncio.sleep(0.16)
                return f"{cur_title} ({cur_proc})" if cur_proc else cur_title
            await asyncio.sleep(0.05)
        _, cur_title, cur_proc = foreground_info()
        return f"{cur_title} ({cur_proc})" if cur_proc else cur_title

    async def observe(
        self,
        *,
        zoom: list[int] | None = None,
        annotate: bool = True,
        dry_run: bool = False,
    ) -> tuple[dict[str, Any], bytes, bytes | None]:
        """Capture crisp 1000px full screen + UIA `#N` elements + optional 2.5x zoom crop in parallel."""
        u32 = ctypes.windll.user32
        probe_display = DisplayGeometry(0, 0, 0, u32.GetSystemMetrics(0), u32.GetSystemMetrics(1), 1)
        if not dry_run:
            frame, (fg_desc, ui_elems) = await asyncio.gather(
                asyncio.to_thread(self.grab, self.clock, 1000),
                asyncio.to_thread(
                    inspect_screen_elements,
                    probe_display,
                    exclude_hwnds=getattr(self.hud, "hwnds", ()),
                ),
            )
        else:
            frame = self.grab(self.clock, 1000)
            fg_desc, ui_elems = "DryRun", []

        try:
            cur_pt = gui.GetCursorPos()
        except Exception:
            cur_pt = None

        cur_norm = None
        if cur_pt is not None and frame.display and frame.display.width_pt > 0 and frame.display.height_pt > 0:
            d = frame.display
            cur_norm = [
                max(0, min(1000, round((cur_pt[0] - d.x) * 1000 / d.width_pt))),
                max(0, min(1000, round((cur_pt[1] - d.y) * 1000 / d.height_pt))),
            ]

        diff = frame_diff_ratio(self.last_jpeg, frame.jpeg) if self.last_jpeg is not None else 1.0
        self.last_jpeg = frame.jpeg
        self.last_ui_elems = ui_elems
        self.last_fg = fg_desc

        img_bytes = annotate_frame_for_planner(frame, cursor_pt=cur_pt) if annotate else frame.jpeg
        zoom_bytes = None
        if zoom and len(zoom) >= 4:
            zoom_bytes = build_zoom_crop(frame, int(zoom[0]), int(zoom[1]), int(zoom[2]), int(zoom[3]), cursor_pt=cur_pt)

        meta: dict[str, Any] = {
            "session_active": self.active,
            "coord_space": "0-1000",
            "foreground": fg_desc,
            "cursor": cur_norm,
            "screen_changed": diff >= 0.004,
            "ui_elements": [el.format_line() for el in ui_elems[:36]],
        }
        return meta, img_bytes, zoom_bytes

    async def _smooth_drag(self, x1: int, y1: int, x2: int, y2: int, button: str, display: DisplayGeometry) -> bool:
        p1 = _norm_to_px(x1, y1, display)
        p2 = _norm_to_px(x2, y2, display)
        moved = await smooth_move_mouse(
            self.executor,
            self.step_stop,
            lambda: self.hard_stop.stopped or self.hud.stopped or self.user_yielded,
            p1[0],
            p1[1],
        )
        if not moved:
            return False
        btn = button if button in BUTTON_DOWN else "left"
        self.backend.post(OSEvent("mouse_down", p1[0], p1[1], button=btn))
        await asyncio.sleep(0.03)
        try:
            steps = 10
            for i in range(1, steps + 1):
                if self.step_stop.stopped or self.hard_stop.stopped or self.hud.stopped or self.user_yielded:
                    return False
                t = i / steps
                t = t * t * (3 - 2 * t)
                nx = p1[0] + (p2[0] - p1[0]) * t
                ny = p1[1] + (p2[1] - p1[1]) * t
                self.backend.post(OSEvent("mouse_move", nx, ny))
                await asyncio.sleep(0.012)
            await asyncio.sleep(0.02)
            return True
        finally:
            self.backend.post(OSEvent("mouse_up", p2[0], p2[1], button=btn))

    async def _exec_command(self, cmd: Command, action_frame: Frame, dry_run: bool) -> tuple[bool, str]:
        verdict = self.gate.ordered_verdict(cmd, await self.gate.assess(cmd, action_frame))
        zh = describe_command_zh(cmd)
        if verdict.action == "deny":
            return False, f"安全拒绝({zh}): {verdict.reason}"
        if dry_run:
            return True, f"[预演]{zh}"
        if _needs_auto_english_ime(cmd):
            await asyncio.to_thread(ensure_ime_mode, "en")
        pt = _cmd_target_point(cmd, action_frame)
        if pt is not None:
            moved = await smooth_move_mouse(
                self.executor,
                self.step_stop,
                lambda: self.hard_stop.stopped or self.hud.stopped or self.user_yielded,
                pt[0],
                pt[1],
            )
            if not moved:
                return False, "已暂停"
            if cmd.verb in ("click", "double"):
                await asyncio.sleep(0.025)
        res = await self.executor.execute(cmd, action_frame)
        if self.user_yielded or self.hard_stop.stopped or self.hud.stopped:
            return False, "已暂停"
        if res.error:
            return False, f"失败({zh}): {res.error}"
        if res.injected:
            self.gate.track_line(cmd)
            if cmd.verb in ("click", "double"):
                prefix = f"[{self.phase}] " if self.phase else ""
                self.hud.send("Working", label=f"操作中 · {zh}", banner=f"{prefix}{zh}", ripple=True)
        return True, zh

    async def run_batch(
        self,
        *,
        actions: list[Any] | None = None,
        goal: str = "",
        phase: str = "",
        zoom: list[int] | None = None,
        done: str = "",
        dry_run: bool = False,
    ) -> tuple[dict[str, Any], bytes | None, bytes | None]:
        """Execute one Claude-Computer-Use turn: observe, act (batch), or finish."""
        self._check_expired()
        actions_list = list(actions or [])
        goal_clean = " ".join((goal or "").split()).strip()
        phase_clean = " ".join((phase or "").split()).strip()
        done_clean = " ".join((done or "").split()).strip()

        if goal_clean:
            self.goal = goal_clean
        if phase_clean:
            self.phase = phase_clean

        # 1. Explicit finish (`done="..."`)
        if done_clean and not actions_list:
            meta, img_bytes, zoom_bytes = await self.observe(zoom=zoom, annotate=False, dry_run=dry_run)
            self.close(state="Done", label="已完成", banner=done_clean[:70], ripple=True)
            meta.update({"status": "completed", "session_active": False, "summary": done_clean})
            return meta, img_bytes, zoom_bytes

        # 2. Observe-only (no actions)
        if not actions_list:
            if self.active and (self.hard_stop.stopped or self.hud.stopped):
                reason = self.hard_stop.reason or "用户已停止"
                self.close(state="Paused", label=reason, banner=reason)
                return {"status": "stopped_by_user", "session_active": False, "reason": reason}, None, None
            meta, img_bytes, zoom_bytes = await self.observe(zoom=zoom, annotate=True, dry_run=dry_run)
            meta["status"] = "ok"
            if self.active:
                self.last_activity_t = time.monotonic()
            return meta, img_bytes, zoom_bytes

        # 3. Check if user stopped an active session between turns
        if self.active and (self.hard_stop.stopped or self.hud.stopped):
            reason = self.hard_stop.reason or "用户已停止"
            self.close(state="Paused", label=reason, banner=reason)
            return {
                "status": "stopped_by_user",
                "session_active": False,
                "reason": f"{reason}。请立即停止操作并向用户汇报当前状态。",
            }, None, None

        # 4. One-time task confirmation when starting a new session
        if not self.active:
            self.hud.reset()
            self.hard_stop = KillSwitch()
            self.step_stop = KillSwitch()
            self.user_yielded = False
            self.executor = Executor(self.backend, self.clock, self.step_stop, live=not dry_run)
            if hasattr(self.gate, "typed_line"):
                self.gate.typed_line = ""
            if hasattr(self.gate, "typed_overflow"):
                self.gate.typed_overflow = False

            if not dry_run:
                label = self.goal or self.phase or "执行桌面操作"
                approved = await asyncio.to_thread(self.confirm_task_fn, label)
                if not approved:
                    self.hud.send("Paused", label="已取消任务", banner="已取消任务")
                    return {
                        "status": "cancelled",
                        "session_active": False,
                        "reason": "用户取消或确认超时，未执行任何操作。请停止并告知用户。",
                    }, None, None
                await asyncio.sleep(0.25)
                try:
                    self._start_monitor()
                except Exception as exc:
                    self.close(state="Error", label="无法启用中断监控", banner=str(exc))
                    return {"status": "error", "session_active": False, "reason": f"中断监控启动失败：{exc}"}, None, None
            self.hud.kill = self.hard_stop
            self.active = True

        # 5. If user moved mouse/typed since last batch, yield until idle
        if self.user_yielded:
            if not await self._wait_for_user_idle():
                reason = self.hard_stop.reason or "用户已停止"
                self.close(state="Paused", label=reason, banner=reason)
                return {
                    "status": "stopped_by_user",
                    "session_active": False,
                    "reason": f"{reason}。请立即停止操作并向用户汇报当前状态。",
                }, None, None

        self.last_activity_t = time.monotonic()
        u32 = ctypes.windll.user32
        display = DisplayGeometry(0, 0, 0, u32.GetSystemMetrics(0), u32.GetSystemMetrics(1), 1)
        action_frame = Frame(b"", 1000, 1000, self.clock.now(), display=display)

        executed: list[str] = []
        errors: list[str] = []
        before_hwnd = foreground_info()[0] if not dry_run else 0
        heavy_action = False
        yielded_mid_batch = False

        for raw_item in actions_list[:20]:
            if self.hard_stop.stopped or self.hud.stopped:
                break
            if self.user_yielded:
                yielded_mid_batch = True
                break

            act = _normalize_action_item(raw_item, self.last_ui_elems)
            prefix = f"[{self.phase}] " if self.phase else ""

            # Support concise DSL string items directly
            if "_raw" in act:
                directive = parse_extended_line(
                    act["_raw"], width=1000, height=1000, ui_elems=self.last_ui_elems
                )
                if directive is None:
                    errors.append(f"无法解析动作：{act['_raw']}")
                    continue
                if directive.kind == "error":
                    errors.append(directive.text)
                    continue
                if directive.kind == "focus":
                    act = {"type": "focus", "window": directive.text}
                elif directive.kind == "open":
                    act = {"type": "open", "target": directive.text}
                elif directive.kind == "ime":
                    act = {"type": "ime", "mode": directive.text}
                elif directive.kind == "cmd":
                    for c in directive.cmds:
                        if self.hard_stop.stopped or self.hud.stopped or self.user_yielded:
                            break
                        if c.verb == "wait":
                            ms = max(30, min(int(c.args.get("ms", 200)), 5000))
                            if not dry_run:
                                await asyncio.sleep(ms / 1000.0)
                            executed.append(f"wait {ms}ms")
                            continue
                        ok, desc = await self._exec_command(c, action_frame, dry_run)
                        if ok:
                            executed.append(desc)
                            if c.verb in ("click", "double"):
                                heavy_action = True
                        else:
                            if self.user_yielded:
                                yielded_mid_batch = True
                            else:
                                errors.append(desc)
                            break
                    continue
                else:
                    continue

            t = act.get("type", "")
            if t == "invalid":
                errors.append(str(act.get("error") or "无效动作"))
                continue

            if t == "focus":
                win = str(act.get("window") or act.get("target") or "").strip()
                zh = f'切换窗口 "{win}"'
                self.hud.send("Working", label=f"操作中 · {zh}", banner=f"{prefix}{zh}")
                if not dry_run:
                    ok, info = await asyncio.to_thread(
                        _bring_window_to_front, win, tuple(getattr(self.hud, "hwnds", ()) or ())
                    )
                    if not ok:
                        errors.append(f"{zh} 失败: {info}")
                        continue
                    await asyncio.sleep(0.12)
                    executed.append(f"{zh} -> {info}")
                else:
                    executed.append(f"[预演]{zh}")
                heavy_action = True
                continue

            if t == "open":
                target = str(act.get("target") or act.get("app") or act.get("url") or "").strip()
                if is_blocked_shell_open(target, self.goal):
                    errors.append(f"已阻止通过终端/脚本绕过界面操作（open {target}），请使用真实图形界面")
                    continue
                zh = f'打开 "{target}"'
                self.hud.send("Working", label=f"操作中 · {zh}", banner=f"{prefix}{zh}")
                if not dry_run:
                    prev_h = foreground_info()[0]
                    ok, info = await asyncio.to_thread(_launch_os_target, target)
                    if not ok:
                        errors.append(f"{zh} 失败: {info}")
                        continue
                    new_win = await self._wait_for_window_change(prev_h, timeout_s=2.0)
                    executed.append(f"{zh} -> {new_win}")
                else:
                    executed.append(f"[预演]{zh}")
                heavy_action = True
                continue

            if t == "ime":
                mode = "en" if str(act.get("mode") or "en").lower().startswith("e") else "zh"
                if not dry_run:
                    ok, info = await asyncio.to_thread(ensure_ime_mode, mode)
                    executed.append(f"输入法 -> {info}" if ok else f"输入法提示: {info}")
                else:
                    executed.append(f"[预演]输入法 {mode}")
                continue

            if t == "wait":
                ms = max(30, min(int(act.get("ms") or 200), 5000))
                if not dry_run:
                    end_t = time.monotonic() + ms / 1000.0
                    while time.monotonic() < end_t:
                        if self.hard_stop.stopped or self.hud.stopped or self.user_yielded:
                            break
                        await asyncio.sleep(0.04)
                executed.append(f"等待 {ms}ms")
                continue

            if t == "drag":
                x1, y1 = int(act.get("x1", 0)), int(act.get("y1", 0))
                x2, y2 = int(act.get("x2", 0)), int(act.get("y2", 0))
                btn = str(act.get("button") or "left").lower()
                zh = f"拖拽({btn}) ({x1},{y1})->({x2},{y2})"
                self.hud.send("Working", label=f"操作中 · {zh}", banner=f"{prefix}{zh}")
                if not dry_run:
                    ok = await self._smooth_drag(x1, y1, x2, y2, btn, display)
                    if not ok:
                        if self.user_yielded:
                            yielded_mid_batch = True
                        break
                executed.append(zh)
                heavy_action = True
                continue

            if t == "key":
                keys_str = str(act.get("keys") or act.get("key") or "").strip()
                if not keys_str:
                    continue
                zh = f"按键 {keys_str}"
                self.hud.send("Working", label=f"操作中 · {zh}", banner=f"{prefix}{zh}")
                if not dry_run:
                    # Check extra keys (Numpad0-9, Numpad., Insert, etc.) first
                    if any(p.strip().lower() in EXTRA_VKS for p in keys_str.split("+")):
                        ok = await asyncio.to_thread(_send_extra_key_chord, self.backend, keys_str)
                        if ok:
                            executed.append(zh)
                            continue
                cmd = parse_line(f"press {keys_str}", width=1000, height=1000)
                if not isinstance(cmd, Command):
                    errors.append(f"不支持的按键：{keys_str}")
                    continue
                ok, desc = await self._exec_command(cmd, action_frame, dry_run)
                if ok:
                    executed.append(desc)
                    if "return" in keys_str.lower() or "shift+a" in keys_str.lower():
                        heavy_action = True
                else:
                    if self.user_yielded:
                        yielded_mid_batch = True
                    else:
                        errors.append(desc)
                    break
                continue

            if t == "type":
                text = str(act.get("text") or "")
                # Optional click target before typing (from `element` or explicit `x`/`y`)
                if "x" in act and "y" in act:
                    c_click = parse_line(f"click {int(act['x'])} {int(act['y'])}", width=1000, height=1000)
                    if isinstance(c_click, Command):
                        ok, desc = await self._exec_command(c_click, action_frame, dry_run)
                        if not ok:
                            if self.user_yielded:
                                yielded_mid_batch = True
                            else:
                                errors.append(desc)
                            break
                        executed.append(desc + (f" ({act['_ui_name']})" if act.get("_ui_name") else ""))
                        if not dry_run:
                            await asyncio.sleep(0.05)
                # Split trailing `\n` cleanly into type + press return
                press_ret = False
                if text.endswith("\n") and "\n" not in text[:-1]:
                    text = text[:-1]
                    press_ret = True
                if text:
                    c_type = parse_line(f"type {json.dumps(text, ensure_ascii=False)}", width=1000, height=1000)
                    if isinstance(c_type, Command):
                        self.hud.send("Working", label=f'输入 "{text[:24]}"', banner=f'{prefix}输入 "{text[:30]}"')
                        ok, desc = await self._exec_command(c_type, action_frame, dry_run)
                        if not ok:
                            if self.user_yielded:
                                yielded_mid_batch = True
                            else:
                                errors.append(desc)
                            break
                        executed.append(desc)
                if press_ret:
                    c_ret = parse_line("press return", width=1000, height=1000)
                    if isinstance(c_ret, Command):
                        ok, desc = await self._exec_command(c_ret, action_frame, dry_run)
                        if ok:
                            executed.append(desc)
                        heavy_action = True
                continue

            if t in ("click", "double_click", "right_click", "middle_click", "move", "scroll"):
                x = int(act.get("x", 500))
                y = int(act.get("y", 500))
                if t == "click":
                    btn = str(act.get("button") or "left").lower()
                    line = f"click {x} {y}" + (f" {btn}" if btn != "left" else "")
                elif t == "right_click":
                    line = f"click {x} {y} right"
                elif t == "middle_click":
                    line = f"click {x} {y} middle"
                elif t == "double_click":
                    line = f"double {x} {y}"
                elif t == "move":
                    line = f"move {x} {y}"
                else:
                    dx = int(act.get("dx", 0))
                    dy = int(act.get("dy", -300))
                    line = f"scroll {x} {y} {dx} {dy}"
                cmd = parse_line(line, width=1000, height=1000)
                if not isinstance(cmd, Command):
                    errors.append(f"无效鼠标动作：{line}")
                    continue
                zh = describe_command_zh(cmd)
                self.hud.send("Working", label=f"操作中 · {zh}", banner=f"{prefix}{zh}")
                ok, desc = await self._exec_command(cmd, action_frame, dry_run)
                if ok:
                    executed.append(desc + (f" ({act['_ui_name']})" if act.get("_ui_name") else ""))
                    if t in ("click", "double_click", "right_click"):
                        heavy_action = True
                else:
                    if self.user_yielded:
                        yielded_mid_batch = True
                    else:
                        errors.append(desc)
                    break
                continue

            errors.append(f"未知动作类型：{t}")

        # 6. Handle hard-stop during batch
        if self.hard_stop.stopped or self.hud.stopped:
            reason = self.hard_stop.reason or "用户已停止"
            self.close(state="Paused", label=reason, banner=reason)
            return {
                "status": "stopped_by_user",
                "session_active": False,
                "executed": executed,
                "reason": f"{reason}。请立即停止操作并向用户汇报当前状态。",
            }, None, None

        # 7. Handle user yield during batch -> wait for idle then return fresh screenshot so DSH sees user's change!
        if yielded_mid_batch or self.user_yielded:
            if not await self._wait_for_user_idle():
                reason = self.hard_stop.reason or "用户已停止"
                self.close(state="Paused", label=reason, banner=reason)
                return {
                    "status": "stopped_by_user",
                    "session_active": False,
                    "executed": executed,
                    "reason": f"{reason}。请立即停止操作并向用户汇报当前状态。",
                }, None, None
            meta, img_bytes, zoom_bytes = await self.observe(zoom=zoom, annotate=True, dry_run=dry_run)
            self.hud.send("Thinking", label="用户已停手，继续中", banner=f"用户短暂操作已结束 · 等待下一步（双击 Esc 停止）")
            meta.update({
                "status": "yielded_and_resumed",
                "executed": executed,
                "errors": errors,
                "note": "用户在执行中途短暂移动了鼠标/按键，现已停手恢复控制；请基于这张最新截图继续。",
            })
            return meta, img_bytes, zoom_bytes

        # 8. If `done` was also passed alongside final actions, finish cleanly now!
        if done_clean:
            if not dry_run:
                await asyncio.sleep(0.15)
            meta, img_bytes, zoom_bytes = await self.observe(zoom=zoom, annotate=False, dry_run=dry_run)
            self.close(state="Done", label="已完成", banner=done_clean[:70], ripple=True)
            meta.update({"status": "completed", "session_active": False, "executed": executed, "errors": errors, "summary": done_clean})
            return meta, img_bytes, zoom_bytes

        # 9. Smart short settle wait -> fresh screenshot -> stay in Thinking (orange glow + droplet cursor stay live!)
        if not dry_run:
            await asyncio.sleep(0.10)
            if heavy_action and foreground_info()[0] == before_hwnd:
                end_t = time.monotonic() + 0.18
                while time.monotonic() < end_t:
                    if self.hard_stop.stopped or self.hud.stopped or self.user_yielded:
                        break
                    if foreground_info()[0] != before_hwnd:
                        await asyncio.sleep(0.06)
                        break
                    await asyncio.sleep(0.04)

        meta, img_bytes, zoom_bytes = await self.observe(zoom=zoom, annotate=True, dry_run=dry_run)
        banner_txt = f"[{self.phase}] 等待下一步（双击 Esc 停止）" if self.phase else "任务进行中 · 等待下一步（双击 Esc 停止）"
        self.hud.send("Thinking", label="等待下一步", banner=banner_txt)
        self.last_activity_t = time.monotonic()
        meta.update({"status": "ok", "executed": executed, "errors": errors})
        return meta, img_bytes, zoom_bytes
