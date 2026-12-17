"""Unit & dry-run verification for the local autonomous Windows desktop loop."""
import asyncio
import io
import json
from PIL import Image

import agent_loop
from freefall.clock import SessionClock
from freefall.safety import SafetyGate, Verdict
from freefall.types import DisplayGeometry, Frame


class DummyHud:
    def __init__(self):
        self.stopped = False
        self.kill = None
        self.point = None
        self.events = []

    def reset(self):
        self.stopped = False

    def send(self, state, **kwargs):
        self.events.append((state, kwargs))


def fake_frame(clock):
    img = Image.new("RGB", (640, 400), (30, 40, 55))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return Frame(buf.getvalue(), 640, 400, clock.now(), display=DisplayGeometry(0, 0, 0, 1920, 1080, 1))


async def main():
    # 1. Config loader reads wb2api without error
    cfg = agent_loop.load_planner_config()
    assert cfg.base_url.startswith("http://127.0.0.1:"), cfg.base_url
    assert cfg.model == "deepseek-v4.1-flash", cfg.model
    print("planner config OK:", cfg.base_url, cfg.model, cfg.reasoning_effort)

    # 2. Single confirmation -> multi-step batch -> done
    hud = DummyHud()
    clock = SessionClock()
    gate = SafetyGate()
    task_confirms = []
    risk_confirms = []
    turns_seen = []

    async def fake_planner(task, frame, history, turn, max_steps):
        turns_seen.append(turn)
        if turn == 1:
            return 'click 120 80\ntype "你好世界"\nwait 50', 0.4
        return 'done "已在桌面完成操作"', 0.3

    res = await agent_loop.run_autonomous_task(
        "测试打开记事本并输入你好世界",
        hud=hud,
        gate=gate,
        clock=clock,
        confirm_task_fn=lambda s: (task_confirms.append(s), True)[1],
        confirm_risk_fn=lambda t, a: (risk_confirms.append((t, a)), True)[1],
        dry_run=True,
        planner_fn=fake_planner,
        capture_fn=fake_frame,
    )
    assert res.status == "completed", res
    assert res.steps_executed == 2, res
    assert res.turns == 2, res
    assert res.final_frame is not None and res.final_frame.jpeg.startswith(b"\xff\xd8")
    assert any(s == "Done" for s, _ in hud.events)
    print("autonomous multi-step dry-run OK:", res.to_dict())

    # 3. Cancelled at single task confirmation (live path, zero input)
    hud2 = DummyHud()
    calls = 0

    def deny_task(_):
        nonlocal calls
        calls += 1
        return False

    res2 = await agent_loop.run_autonomous_task(
        "测试取消",
        hud=hud2,
        gate=gate,
        clock=clock,
        confirm_task_fn=deny_task,
        confirm_risk_fn=lambda *_: True,
        dry_run=False,
        planner_fn=fake_planner,
        capture_fn=fake_frame,
    )
    assert res2.status == "cancelled" and calls == 1 and res2.steps_executed == 0
    print("single-confirm cancel OK")

    # 4. say -> needs_input
    hud3 = DummyHud()

    async def ask_planner(task, frame, history, turn, max_steps):
        return 'say "桌面已存在 test.txt，是否覆盖？"', 0.2

    res3 = await agent_loop.run_autonomous_task(
        "创建 test.txt",
        hud=hud3,
        gate=gate,
        clock=clock,
        confirm_task_fn=lambda _: True,
        confirm_risk_fn=lambda *_: True,
        dry_run=True,
        planner_fn=ask_planner,
        capture_fn=fake_frame,
    )
    assert res3.status == "needs_input" and "覆盖" in res3.summary
    print("needs_input OK")

    # 4b. User temporary takeover yields and automatically resumes once user is idle!
    import time

    class FakeMonitor:
        def __init__(self, killswitch, on_user_input=None, on_kill=None):
            self.killswitch = killswitch
            self.on_user_input = on_user_input
            self.on_kill = on_kill
            self.last_input = None
            self.error = None

        def start(self):
            return self

        def stop(self):
            pass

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

    created_monitors = []

    def make_monitor(ks, on_user_input=None, on_kill=None):
        m = FakeMonitor(ks, on_user_input=on_user_input, on_kill=on_kill)
        created_monitors.append(m)
        return m

    hud_yield = DummyHud()
    yield_calls = 0

    async def yield_planner(task, frame, history, turn, max_steps):
        nonlocal yield_calls
        yield_calls += 1
        if yield_calls == 1:
            # Simulate user moving the mouse during turn 1
            created_monitors[-1].trigger_user()
            return 'click 100 100', 0.1
        return 'done "用户接管后已自动恢复并完成"', 0.1

    res_yield = await agent_loop.run_autonomous_task(
        "测试礼让后自动继续",
        hud=hud_yield,
        gate=gate,
        clock=clock,
        confirm_task_fn=lambda _: True,
        confirm_risk_fn=lambda *_: True,
        dry_run=True,
        planner_fn=yield_planner,
        capture_fn=fake_frame,
        resume_idle_s=0.15,
        monitor_factory=make_monitor,
    )
    assert res_yield.status == "completed", res_yield
    assert any(s == "Yield" for s, _ in hud_yield.events), hud_yield.events
    assert any("自动恢复" in t for t in res_yield.trace), res_yield.trace
    print("yield-and-auto-resume OK:", res_yield.to_dict())

    # 4c. Double-Esc still hard-stops immediately
    hud_esc = DummyHud()

    async def esc_planner(task, frame, history, turn, max_steps):
        created_monitors[-1].trigger_double_esc()
        return 'click 100 100', 0.1

    res_esc = await agent_loop.run_autonomous_task(
        "测试双击 Esc 彻底停止",
        hud=hud_esc,
        gate=gate,
        clock=clock,
        confirm_task_fn=lambda _: True,
        confirm_risk_fn=lambda *_: True,
        dry_run=True,
        planner_fn=esc_planner,
        capture_fn=fake_frame,
        resume_idle_s=0.15,
        monitor_factory=make_monitor,
    )
    assert res_esc.status == "interrupted", res_esc
    print("double-esc hard-stop OK")

    # 5. Live planner dry-run against local wb2api (no OS events injected!)
    if cfg.api_key:
        hud4 = DummyHud()
        res4 = await agent_loop.run_autonomous_task(
            "只观察当前画面，然后直接输出 done \"画面已确认\"",
            hud=hud4,
            gate=gate,
            clock=clock,
            confirm_task_fn=lambda _: True,
            confirm_risk_fn=lambda *_: True,
            max_steps=2,
            dry_run=True,
            capture_fn=fake_frame,
        )
        print("live wb2api dry-run:", res4.status, res4.elapsed_s, res4.summary)
        assert res4.status in ("completed", "needs_input", "max_steps"), res4


asyncio.run(main())
