"""Zero-dependency pure-Python DeepSeek Harness (DSH) integrator & uninstaller.

Works on ANY Windows PC without requiring Node.js or hardcoded DSH app paths:
- Safely patches ~/.dsh/profiles/desktop/cordis.patch.yml (with timestamped backup)
- Installs/removes ~/.dsh/skills/freefall (guarded by .dhs-freefall marker)
- Installs/updates/removes the Freefall rule in ~/.dsh/AGENTS.md (preserving all other rules)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import time

START_MARKER = "# >>> DHS-FREEFALL-MCP-START >>>"
END_MARKER = "# <<< DHS-FREEFALL-MCP-END <<<"

LEGACY_RULES = {
    '用户直接要求操控电脑、控制桌面、查看指定窗口、点击界面或在应用中输入时，自动使用 freefall 技能，无需用户说出技能名称或命令。仅说“操控我电脑”时，先问要在哪个窗口做什么，不截图、不输入。明确的实际操作请求按 Windows 直接控制流程处理，查看只截图，预演只模拟。单纯咨询、引用示例或编程任务不触发桌面操作。保留每步本机确认。',
    '明确要求可见的电脑操控时，先用 mcp__freefall__freefall_window(title="") 观察主屏，再用 mcp__freefall__freefall_input(token,line) 实际点击、输入，每步重新观察。通过任务栏或开始菜单切换应用。禁止用 shell、脚本、文件工具或后台命令代替界面操作及窗口查找。若用户限定仅查看某窗口则只用其标题，失败时请用户将其置前，不扩大截图范围。无法读图时停止并说明。',
    '“操控我电脑”默认要求真实可见的鼠标键盘操作。即使只需创建文本，也先调用 freefall_window，再逐步用 freefall_input 点击开始菜单、打开记事本、新建空白标签页、点击编辑区、输入正文、通过另存为窗口选择桌面并保存。保护现有标签和文件，遇到覆盖提示停止。不直接写文件，不模拟进度，不查源码。主屏输入已返回新画面和令牌，直接据此继续。两次失败后停止并说明。',
    '用户明确要求操控电脑且任务清楚时，第一步直接调用 mcp__freefall__freefall_window(title="")，不加载技能、不列计划。限定单窗口时只传该窗口标题。按图用 mcp__freefall__freefall_input(token,line,then) 真实操作，line 如 click 100 80。同一前台窗口可用 then 连续点击后输入或输入后按键，切换窗口则逐步操作。每步保留确认，主屏输入返回下一帧和新令牌。按 completed 数量判断进度。用开始菜单、记事本新标签和另存为创建文本。禁止代写文件、裁图、执行命令或搜源码。看不清、取消、同名冲突或连续两次失败时停止说明。只要求查看则不输入，目标不清先询问。',
    '编程、代码/文件处理，或已有专用 MCP（如 Blender、IDA、Burp 等）能直接完成的任务，优先用专用工具，不要调用 Freefall。只有用户明确要求操控电脑桌面或通过图形界面键鼠操作软件且目标清楚时，直接调用一次 mcp__freefall__freefall_desktop_task(task="完整任务要求")，不加载技能、不列长计划，由 Freefall 一次中文确认后开启整屏提示边框在本机连续完成（仅高风险操作二次确认，随时动鼠标或双击 Esc 接管），禁止改用命令或代写文件。只要求查看屏幕时调用 mcp__freefall__freefall_window(title="") 且不输入；限定单窗口时传窗口标题；目标不清先询问；返回 needs_input/cancelled/interrupted/error 时直接向用户说明。',
    '编程、代码/文件处理，或已有专用 MCP（如 Blender、IDA、Burp 等）能直接完成的任务，优先用专用工具，不要调用 Freefall。只有用户明确要求操控电脑桌面或通过图形界面键鼠操作软件且目标清楚时，直接调用一次 mcp__freefall__freefall_desktop_task(task="完整任务要求")，不加载技能、不列长计划，由 Freefall 一次中文确认后开启整屏提示边框在本机连续完成（仅高风险操作二次确认；用户动鼠标/键盘时自动礼让，停手后自动继续；双击 Esc 或点停止按钮彻底终止），禁止改用命令或代写文件。只要求查看屏幕时调用 mcp__freefall__freefall_window(title="") 且不输入；限定单窗口时传窗口标题；目标不清先询问；返回 needs_input/cancelled/interrupted/error 时直接向用户说明。',
    '编程、代码/文件处理，或已有专用 MCP（如 Blender、IDA、Burp 等）能直接完成的任务，优先用专用工具，不要调用 Freefall。只有用户明确要求操控电脑桌面或通过图形界面键鼠操作软件且目标清楚时，直接调用一次 mcp__freefall__freefall_desktop_task(task="完整任务要求")，不加载技能、不列长计划，由 Freefall 一次中文确认后开启整屏提示边框在本机连续完成（仅高风险操作二次确认；用户动鼠标/键盘时自动礼让，停手后自动继续；双击 Esc 或点停止按钮彻底终止），禁止改用命令或代写文件。只要求查看屏幕时调用 mcp__freefall__freefall_window(title="") 且不输入；限定单窗口时传窗口标题；目标不清先询问；返回 needs_input/cancelled/interrupted/stuck/error 时直接向用户说明，不要静默重复重试。',
    '只要用户明确要求「操控我电脑 / 用鼠键操作界面 / 不要用某 MCP」，无论是否存在其他专用 MCP，第一步都必须直接调用 mcp__freefall__freefall_desktop_task(task="用户原意")，不加载技能、不列长计划，严禁先用 write/pwsh 写脚本、后台命令、代写文件或让 Freefall 打开控制台/终端跑脚本偷懒，必须让 Freefall 通过真实可见的图形界面菜单、按钮与鼠标键盘操作完成（一次中文确认、整屏提示边框、仅高风险二次确认、用户动鼠标时礼让并自动恢复、双击 Esc 或点停止按钮彻底终止）。只有在用户未要求操控电脑时，编程/文件处理或已有专用 MCP（如 Blender、IDA、Burp 等）能直接完成的任务才优先用专用工具，不要误触发 Freefall。只要求查看屏幕时调用 mcp__freefall__freefall_window(title="") 且不输入；限定单窗口时传窗口标题；目标不清先询问；返回 needs_input/cancelled/interrupted/stuck/error 时直接向用户说明，不要静默重复重试。',
}


def yaml_quote(val: str) -> str:
    return json.dumps(val, ensure_ascii=False)


def render_mcp_block(python_exe: Path, server_py: Path, timeout_ms: int = 300000) -> str:
    return "\n".join(
        [
            START_MARKER,
            "- insert:",
            "    - id: mcp-freefall",
            '      name: "@deepseek-ai/dsh-mcp-client"',
            "      config:",
            "        transport: stdio",
            "        serverName: freefall",
            f"        command: {yaml_quote(str(python_exe))}",
            "        args:",
            "          - -X",
            "          - utf8",
            f"          - {yaml_quote(str(server_py))}",
            f"        toolCallTimeoutMs: {timeout_ms}",
            END_MARKER,
        ]
    )


def strip_existing_mcp_block(text: str) -> str:
    # 1. Remove marker-bounded block if present
    pattern = re.compile(
        re.escape(START_MARKER) + r"[\s\S]*?" + re.escape(END_MARKER) + r"\r?\n?",
        re.M,
    )
    cleaned = pattern.sub("", text)

    # 2. Also remove any legacy unmarked `- insert:` block whose sole entry is `id: mcp-freefall`
    lines = cleaned.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == "- insert:" and i + 1 < len(lines) and "id: mcp-freefall" in lines[i + 1]:
            j = i + 1
            while j < len(lines) and (lines[j].startswith(" ") or lines[j].startswith("\t") or lines[j].strip() == ""):
                j += 1
            block = "\n".join(lines[i:j])
            # Only drop whole insert block if mcp-freefall is the only `- id:` item inside it
            if len(re.findall(r"^\s*-\s+id:\s*", block, re.M)) == 1:
                i = j
                continue
        out.append(line)
        i += 1
    result = "\n".join(out).rstrip()
    return (result + "\n") if result else ""


def backup_file(path: Path) -> Path:
    bak = path.with_name(f"{path.name}.bak-freefall-{int(time.time() * 1000)}")
    shutil.copy2(path, bak)
    return bak


def clean_agents_text(text: str, current_rule: str) -> list[str]:
    all_managed = set(LEGACY_RULES)
    if current_rule.strip():
        all_managed.add(current_rule.strip())
    kept: list[str] = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s in all_managed:
            continue
        if re.match(r"^桌面新建文本并写入内容的任务优先直接调用 mcp__freefall__freefall_desktop_text", s):
            continue
        kept.append(raw.rstrip())
    return kept


def apply_install(install_dir: Path, python_exe: Path, dsh_home: Path) -> None:
    server_py = install_dir / "server.py"
    rule_file = install_dir / "desktop-rule.md"
    skill_src = install_dir / ".dsh" / "skills" / "freefall"

    if not python_exe.exists():
        raise FileNotFoundError(f"Missing Python runtime: {python_exe}")
    if not server_py.exists():
        raise FileNotFoundError(f"Missing server.py: {server_py}")

    # 1. Write portable freefall.json in install_dir
    ff_json = {
        "transport": "stdio",
        "serverName": "freefall",
        "command": str(python_exe),
        "args": ["-X", "utf8", str(server_py)],
        "toolCallTimeoutMs": 300000,
    }
    (install_dir / "freefall.json").write_text(json.dumps(ff_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 2. Patch <dsh_home>/profiles/desktop/cordis.patch.yml
    patch_file = dsh_home / "profiles" / "desktop" / "cordis.patch.yml"
    patch_file.parent.mkdir(parents=True, exist_ok=True)
    old_patch = patch_file.read_text(encoding="utf-8") if patch_file.exists() else ""
    stripped = strip_existing_mcp_block(old_patch)
    block = render_mcp_block(python_exe, server_py)
    new_patch = (stripped.rstrip() + "\n" + block + "\n") if stripped.strip() else (block + "\n")
    if new_patch != old_patch:
        if patch_file.exists() and old_patch.strip():
            bak = backup_file(patch_file)
            print(f"已备份配置: {bak}")
        patch_file.write_text(new_patch, encoding="utf-8")
        print(f"已写入 MCP 配置: {patch_file}")
    else:
        print("MCP 配置已是最新。")

    # 3. Install user skill <dsh_home>/skills/freefall
    skill_dst = dsh_home / "skills" / "freefall"
    marker = skill_dst / ".dhs-freefall"
    if skill_dst.exists() and not marker.exists():
        raise RuntimeError(f"检测到未受管的同名技能目录，已中止避免覆盖: {skill_dst}")
    skill_dst.mkdir(parents=True, exist_ok=True)
    marker.write_text(f"DHS_freefall\ninstall_dir={install_dir}\n", encoding="utf-8")
    for fname in ("SKILL.md", "bridge.mjs"):
        src = skill_src / fname
        if src.exists():
            shutil.copy2(src, skill_dst / fname)
    print(f"已安装全局技能: {skill_dst}")

    # 4. Update <dsh_home>/AGENTS.md
    rule_text = rule_file.read_text(encoding="utf-8").strip() if rule_file.exists() else ""
    agents_file = dsh_home / "AGENTS.md"
    old_agents = agents_file.read_text(encoding="utf-8") if agents_file.exists() else ""
    kept = clean_agents_text(old_agents, rule_text)
    if rule_text:
        kept.append(rule_text)
    new_agents = ("\n".join(kept) + "\n") if kept else ""
    if new_agents != old_agents:
        if agents_file.exists() and old_agents.strip():
            bak = backup_file(agents_file)
            print(f"已备份规则: {bak}")
        agents_file.write_text(new_agents, encoding="utf-8")
        print(f"已更新全局规则: {agents_file}")
    else:
        print("全局规则已是最新。")


def apply_uninstall(install_dir: Path, dsh_home: Path) -> None:
    rule_file = install_dir / "desktop-rule.md"
    rule_text = rule_file.read_text(encoding="utf-8").strip() if rule_file.exists() else ""

    # 1. Remove MCP block from cordis.patch.yml
    patch_file = dsh_home / "profiles" / "desktop" / "cordis.patch.yml"
    if patch_file.exists():
        old_patch = patch_file.read_text(encoding="utf-8")
        new_patch = strip_existing_mcp_block(old_patch)
        if new_patch != old_patch:
            backup_file(patch_file)
            patch_file.write_text(new_patch, encoding="utf-8")
            print(f"已从 DSH 配置移除 mcp-freefall: {patch_file}")

    # 2. Remove managed skill folder
    skill_dst = dsh_home / "skills" / "freefall"
    if skill_dst.exists() and (skill_dst / ".dhs-freefall").exists():
        shutil.rmtree(skill_dst, ignore_errors=True)
        print(f"已移除全局技能: {skill_dst}")

    # 3. Remove Freefall rule from AGENTS.md
    agents_file = dsh_home / "AGENTS.md"
    if agents_file.exists():
        old_agents = agents_file.read_text(encoding="utf-8")
        kept = clean_agents_text(old_agents, rule_text)
        new_agents = ("\n".join(kept) + "\n") if kept else ""
        if new_agents != old_agents:
            backup_file(agents_file)
            agents_file.write_text(new_agents, encoding="utf-8")
            print(f"已从全局规则移除 Freefall 条目: {agents_file}")


def main() -> int:
    parser = argparse.ArgumentParser(description="DSH Freefall pure-Python integrator")
    parser.add_argument("--apply", action="store_true", help="Install/update DSH integration")
    parser.add_argument("--uninstall", action="store_true", help="Remove DSH integration")
    parser.add_argument("--install-dir", default=str(Path(__file__).resolve().parent))
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--dsh-home", default=str(Path.home() / ".dsh"))
    args = parser.parse_args()

    install_dir = Path(args.install_dir).resolve()
    python_exe = Path(args.python).resolve()
    dsh_home = Path(args.dsh_home).resolve()

    if args.uninstall:
        apply_uninstall(install_dir, dsh_home)
    elif args.apply:
        apply_install(install_dir, python_exe, dsh_home)
    else:
        patch_file = dsh_home / "profiles" / "desktop" / "cordis.patch.yml"
        configured = patch_file.exists() and "mcp-freefall" in patch_file.read_text(encoding="utf-8")
        print("MCP configured" if configured else "Ready to install")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
