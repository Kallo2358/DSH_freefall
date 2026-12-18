"""DSH stdio entry. Extend the stock Freefall server with Windows desktop control."""
import asyncio
import ctypes
import io
import json
import secrets
import time

from freefall._win32 import ensure_dpi_aware
ensure_dpi_aware()
import win32gui as gui
import win32process
from PIL import ImageGrab
from mcp.server.fastmcp import Image
from freefall.mcp import build
from freefall.act.executor import Executor
from freefall.act.events import OSEvent
from freefall.act.interrupt import UserInputMonitor
from freefall.act.windows import WindowsBackend
from freefall.clock import SessionClock
from freefall.commands import Command, parse_line, format_command
from freefall.safety import KillSwitch, SafetyGate
from freefall.types import DisplayGeometry, Frame

from hud import hud
from agent_loop import (
    ACTION_TITLES,
    SUPPORTED_INPUT_VERBS,
    describe_command_zh,
    draw_cursor_on_image,
    is_high_risk_confirm,
    run_autonomous_task,
)

server = build()
lock = asyncio.Lock()
ticket = None
gate = SafetyGate()
clock = SessionClock()
confirm = hud.confirm
grant_until = 0.0
GRANT_TTL_S = 120.0


def window(hwnd):
    if not gui.IsWindowVisible(hwnd) or gui.IsIconic(hwnd):
        raise ValueError("窗口不可用")
    return (hwnd, win32process.GetWindowThreadProcessId(hwnd), gui.GetWindowRect(hwnd))


def root_at(x, y):
    hwnd = gui.WindowFromPoint((x, y))
    root = gui.GetAncestor(hwnd, 2) if hwnd else 0
    if hud.is_own_window(hwnd) or hud.is_own_window(root):
        return gui.GetForegroundWindow()
    return root


def visible_windows():
    result = {}

    def collect(h, _):
        if hud.is_own_window(h):
            return
        try:
            result[h] = window(h)
        except (ValueError, gui.error):
            pass

    gui.EnumWindows(collect, None)
    return result


def _revoke_grant():
    global grant_until
    grant_until = 0.0


@server.tool()
async def freefall_desktop_task(task: str, max_steps: int = 25, dry_run: bool = False, blueprint: str = ""):
    """完整桌面操控任务（首选主力入口）。只需任务开始前一次中文确认，随后开启整屏发光边框与系统水滴光标，在本机先学透完整操作蓝图再流式连贯执行真实鼠键操作（仅高风险不可逆步骤再确认；你动鼠标/键盘时自动礼让，停手后自动继续；双击 Esc 或点停止按钮彻底结束）。
    对于 Blender 建模、设计或陌生软件等复杂任务，可先用 web_search/web_fetch 搜教程学透纯图形界面步骤，再将完整分阶段鼠键操作方案传入 blueprint 参数，让 Freefall 按蓝图一口气连贯执行（若不传 blueprint，Freefall 也会在动手前自动先搜教程并编译完整分阶段蓝图）。完成后返回执行摘要、蓝图与最终验证截图。"""
    global ticket
    async with lock:
        ticket = None
        _revoke_grant()
        result = await run_autonomous_task(
            task,
            hud=hud,
            gate=gate,
            clock=clock,
            confirm_task_fn=hud.confirm_task,
            confirm_risk_fn=confirm,
            max_steps=max_steps,
            dry_run=dry_run,
            blueprint=blueprint,
        )
        payload = json.dumps(result.to_dict(), ensure_ascii=False)
        if result.final_frame is not None and result.final_frame.jpeg:
            return [payload, Image(data=result.final_frame.jpeg, format="jpeg")]
        return [payload]


@server.tool()
async def freefall_window(title: str = ""):
    """观察当前桌面或指定窗口截图。空标题观察整个主屏，指定标题只看匹配的前台窗口。若要执行多步桌面任务请直接调用 freefall_desktop_task；仅查看画面或精细单步控制时使用本工具。"""
    global ticket
    async with lock:
        return await observe_stable(title)


async def observe_stable(title, after=False):
    for attempt in range(3):
        try:
            return capture(title, after)
        except (ValueError, gui.error) as error:
            if attempt == 2:
                return [
                    json.dumps(
                        {
                            "stop": True,
                            "reason": str(error),
                            "next": "停止并提示用户将目标窗口置前，不搜索源码，不执行命令。",
                        },
                        ensure_ascii=False,
                    )
                ]
            await asyncio.sleep(0.12)


def capture(title, after):
    global ticket
    ticket = None
    h = gui.GetForegroundWindow()
    if not h:
        raise ValueError("未找到活动窗口，请稍后重试。")
    target = window(h)
    desktop = None
    if title.strip():
        if title.strip().casefold() not in gui.GetWindowText(h).casefold():
            raise ValueError("前台窗口标题不匹配。桌面任务请用空标题观察主屏，禁止改用命令行。")
        x, y, r, b = target[2]
    else:
        desktop = visible_windows()
        x, y, r, b = 0, 0, ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
    shot = ImageGrab.grab(bbox=(x, y, r, b), all_screens=True)
    if title.strip() and (window(h) != target or h != gui.GetForegroundWindow()):
        raise ValueError("窗口已变化，请重新观察")
    shot.thumbnail((1440, 1440))
    display = DisplayGeometry(0, x, y, r - x, b - y, 1)
    shot = draw_cursor_on_image(shot, display)
    buf = io.BytesIO()
    shot.save(buf, "JPEG", quality=85)
    frame = Frame(buf.getvalue(), *shot.size, clock.now(), display=display)
    token = secrets.token_hex(12)
    hud.reset()
    ticket = (token, target, frame, time.monotonic(), desktop)
    cur_xy = None
    try:
        cx, cy = gui.GetCursorPos()
        if display.width_pt > 0 and display.height_pt > 0:
            cur_xy = [round((cx - display.x) * shot.width / display.width_pt), round((cy - display.y) * shot.height / display.height_pt)]
    except Exception:
        pass
    fg_title = ""
    try:
        fg_title = (gui.GetWindowText(h) or gui.GetClassName(h) or "").strip()
    except Exception:
        pass
    return [
        json.dumps(
            dict(
                token=token,
                width=shot.width,
                height=shot.height,
                cursor=cur_xy,
                foreground=fg_title,
                injected=after,
                next="多步桌面操作请直接调用 freefall_desktop_task（自带全屏刻度、局部放大、UI控件树与自动纠偏），不要长期手动单步调用 freefall_input。",
            ),
            ensure_ascii=False,
        ),
        Image(data=frame.jpeg, format="jpeg"),
    ]


async def execute(target, frame, line, desktop=None):
    global grant_until
    h, _, (x, y, r, b) = target
    cmd = parse_line(line, width=frame.width, height=frame.height)
    if not isinstance(cmd, Command) or cmd.verb not in SUPPORTED_INPUT_VERBS:
        raise ValueError("操作无效或暂不支持")

    if cmd.verb == "wait":
        ms = max(50, min(int(cmd.args.get("ms", 300)), 5000))
        await asyncio.sleep(ms / 1000.0)
        return {"injected": True, "error": None}

    verdict = gate.ordered_verdict(cmd, await gate.assess(cmd, frame))
    if verdict.action == "deny":
        raise ValueError(verdict.reason)

    scoped = desktop is None
    destination = target
    px = py = None
    d = frame.display
    if "x" in cmd.args:
        px = int(d.x + (cmd.args["x"] + 0.5) * d.width_pt / frame.width)
        py = int(d.y + (cmd.args["y"] + 0.5) * d.height_pt / frame.height)
    elif "x1" in cmd.args:
        px = int(d.x + (cmd.args["x1"] + 0.5) * d.width_pt / frame.width)
        py = int(d.y + (cmd.args["y1"] + 0.5) * d.height_pt / frame.height)

    if px is not None and py is not None:
        if not (d.x <= px <= d.x + d.width_pt and d.y <= py <= d.y + d.height_pt):
            raise ValueError("目标坐标超出当前画面范围，请重新观察")
        if not scoped:
            hit_hwnd = root_at(px, py)
            if hit_hwnd:
                try:
                    destination = window(hit_hwnd)
                except (ValueError, gui.error):
                    destination = target

    def validate():
        if hud.stopped:
            raise ValueError("用户已停止")
        if scoped:
            if window(h) != target or gui.GetForegroundWindow() != h:
                raise ValueError("焦点已变化，请重新观察")
            if px is not None and py is not None:
                if root_at(px, py) != destination[0] or window(destination[0]) != destination:
                    raise ValueError("目标已移动或被遮挡，请重新观察")
        else:
            if cmd.verb in ("type", "press") and not gui.GetForegroundWindow():
                raise ValueError("当前无活动前台窗口，请先点击目标窗口")

    validate()
    formatted = format_command(cmd)
    if len(formatted) > 300 or any(ord(c) < 32 or 0x202A <= ord(c) <= 0x202E for c in formatted):
        raise ValueError("请使用简短、可显示的操作")
    action = describe_command_zh(cmd)
    hud.point = (px, py) if px is not None else None

    now_t = time.monotonic()
    using_real_hud = (confirm == hud.confirm)
    needs_confirm = (
        not using_real_hud
        or is_high_risk_confirm(verdict)
        or scoped
        or now_t > grant_until
    )
    if needs_confirm:
        dest_title = "桌面"
        try:
            dest_title = gui.GetWindowText(destination[0]) or gui.GetClassName(destination[0]) or "桌面"
        except gui.error:
            pass
        if not await asyncio.to_thread(confirm, dest_title, action):
            _revoke_grant()
            return {"injected": False, "reason": "已取消或确认超时"}
        if using_real_hud and not scoped:
            grant_until = time.monotonic() + GRANT_TTL_S
        await asyncio.sleep(0.35)
    else:
        grant_until = time.monotonic() + GRANT_TTL_S

    validate()
    stop = KillSwitch()
    hud.kill = stop
    hud.send("Working", label=f"操作中 · {action}", banner=action)
    monitor = UserInputMonitor(stop).start()
    executor = Executor(WindowsBackend(), clock, stop, live=True)
    try:
        if monitor.error:
            raise ValueError(monitor.error)
        validate()
        if px is not None and py is not None:
            sx, sy = gui.GetCursorPos()
            for step in range(1, 9):
                if stop.stopped or hud.stopped:
                    _revoke_grant()
                    return {"injected": False, "reason": stop.reason or "用户已停止"}
                validate()
                t = step / 8
                t = t * t * (3 - 2 * t)
                executor.backend.post(OSEvent("mouse_move", sx + (px - sx) * t, sy + (py - sy) * t))
                await asyncio.sleep(0.008)
            validate()
        result = await executor.execute(cmd, frame)
        if result.injected:
            gate.track_line(cmd)
        return {"injected": result.injected, "error": result.error}
    finally:
        executor.release_all()
        monitor.stop()
        hud.kill = None


@server.tool()
async def freefall_input(token: str, line: str, then: str = ""):
    """精细单步/短批次真实桌面输入。line 如 click 100 80、press win、type "文字"。then 可传 1 条或多条（换行分隔，最多 4 条）连续动作。主屏模式下一次确认后在当前任务窗口内免重复确认（高风险动作仍会二次确认），随时动鼠标或双击 Esc 停止。完整多步任务请优先使用 freefall_desktop_task。"""
    global ticket
    async with lock:
        if not ticket or token != ticket[0]:
            return {"injected": False, "completed": 0, "reason": "令牌不匹配，请按原范围重新观察，勿搜索源码。"}
        _, target, frame, created, desktop = ticket
        ticket = None
        if hud.stopped:
            _revoke_grant()
            return {"injected": False, "completed": 0, "reason": "用户已停止"}
        if time.monotonic() - created > 60:
            msg = "截图已过期，未执行。请按新画面重新判断。"
            if desktop is None:
                return {"injected": False, "completed": 0, "reason": msg}
            fresh = await observe_stable("")
            fresh[0] = json.dumps({**json.loads(fresh[0]), "completed": 0, "reason": msg}, ensure_ascii=False)
            return fresh
        actions = [line]
        if then:
            extras = [s.strip() for s in then.splitlines() if s.strip()][:4]
            for raw in extras:
                parsed = parse_line(raw, width=frame.width, height=frame.height)
                if not isinstance(parsed, Command) or parsed.verb not in SUPPORTED_INPUT_VERBS:
                    return {"injected": False, "completed": 0, "reason": f"后续动作无效：{raw}"}
                actions.append(raw)
        count = 0
        result = {"injected": False}
        try:
            for action in actions:
                if count:
                    await asyncio.sleep(0.18)
                    if hud.stopped:
                        _revoke_grant()
                        hud.send("Paused", label="已停止", banner="用户已停止")
                        return {"completed": count, "reason": "用户已停止，后续操作未执行。"}
                    if desktop is None and (gui.GetForegroundWindow() != target[0] or window(target[0]) != target):
                        hud.send("Paused", label="目标窗口变化", banner="目标窗口已变化")
                        return {"completed": count, "reason": "目标窗口变化，后续操作未执行。"}
                result = await execute(target, frame, action, desktop)
                if not result.get("injected"):
                    _revoke_grant()
                    hud.send("Paused", label="已暂停", banner=result.get("reason") or "已暂停")
                    return {**result, "completed": count}
                count += 1
                is_click = action.strip().lower().startswith(("click ", "double "))
                hud.send("Working", label=f"操作中 · {action[:32]}", banner=f"任务进行中 · {action[:42]}", ripple=is_click)
        except (ValueError, gui.error) as exc:
            hud.send("Error", label="操作中断", banner=str(exc))
            return {"completed": count, "reason": str(exc), "next": "按原范围重新观察，不要重复已完成步骤。"}
        finally:
            if count < len(actions) and hud.kill:
                hud.kill.trigger("中断")
        if desktop is not None:
            await asyncio.sleep(0.22)
            fresh = await observe_stable("", after=True)
            hud.send("Thinking", label="等待下一步", banner="任务进行中 · 等待下一步指令（双击 Esc 停止）")
            fresh[0] = json.dumps({**json.loads(fresh[0]), "completed": count}, ensure_ascii=False)
            return fresh
        hud.send("Thinking", label="等待下一步", banner="任务进行中 · 等待下一步指令（双击 Esc 停止）")
        return {**result, "completed": count}


if __name__ == "__main__":
    server.run()
