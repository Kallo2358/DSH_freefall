# DSH Freefall — Windows 桌面自主操控版（for DeepSeek Harness）

面向 **Windows 10 / 11 + DeepSeek Harness (DSH)** 的 Freefall 桌面自主操控适配版，基于 [`walidboulanouar/freefall`](https://github.com/walidboulanouar/freefall)（v0.3.0，MIT License）核心构建。

本仓库已精简移除上游 macOS / Linux / Rust 桌面端目录，仅保留运行与离线构建安装包所需的 Freefall Python 核心（`src/` + `pyproject.toml`）与完整的 Windows + DSH 集成层。

## 核心特性

1. **先完整规划，再流式连发执行（`freefall_desktop_task`）**
   - 直接对 DeepSeek Harness 说「操控我电脑……」，DSH 调用一次 `freefall_desktop_task` 派单。
   - 任务开始前在屏幕顶部中央弹出**一次**中文确认胶囊；授权后全程自主执行，不再每步弹窗；仅在 `SafetyGate` 检测到发送、删除、付款、密码等高风险不可逆操作时二次确认。
   - **完整多轮状态记忆 + 阶段规划**：第 1 轮先以 `high` 推理完整制定端到端 `plan`，跨轮保留对话与进度记忆，不再“想一步做一步”。
   - **真正流式边写边执行（SSE + 并发调度器）**：对齐上游 Freefall 核心机制，模型每吐出一条完整命令立刻分发执行，单轮支持最多 12 条连续动作。
   - **先学透教程再整阶段连发（Learn-First Blueprint）**：面对 Blender 建模、专业软件创作等复杂任务，支持先由 DSH 搜教程学透并传入 `blueprint`，或由 Freefall 在动手前自动搜教程并编译完整多阶段操作蓝图（`MasterBlueprint`）；确定性阶段一次性连发（最高 20 条指令/轮），仅在视觉校验点停下核对，彻底告别“做一步想一步”。
   - **原生直达命令与自动英文输入法护航**：内置 `open "应用/网址"`、`focus "窗口名"`（50ms 切窗）、`ime en`（Blender 等快捷键软件发送单键前自动切换英文输入法，杜绝中文候选框拦截快捷键）与全屏 UI Automation `#N` 控件直达（`click #N` / `type #N "..."`）；保留前后双图对比、`0–1000` 网格、光标渲染与 `inspect` 2.5 倍局部放大精确定位。

2. **整屏呼吸发光边框 + 中文水滴悬浮 UI（`companion.py` & `sys_cursor.py`）**
   - 操控期间全屏四周亮起暖橙色呼吸边框，顶部中央常驻中文状态横幅（鼠标穿透、不抢焦点）。
   - 自动将 Windows 系统光标切换为 Freefall 水滴光标，任务结束、取消或异常退出时通过 `SPI_SETCURSORS` 双重兜底恢复原系统光标。
   - **用户优先礼让**：用户随时动鼠标或敲键盘即自动礼让暂停，停手后自动继续；双击 `Esc` 或点击悬浮停止按钮可立即彻底终止。

3. **不干扰其他 MCP**
   - 配套的 `AGENTS.md` / `desktop-rule.md` 明确职责边界：仅在用户明确要求操控电脑界面时调用 Freefall；常规代码、文件或已有专用 MCP 的任务仍优先走专用工具。

4. **一键中文图形化安装与干净卸载**
   - 自动创建独立 Python 3.12 虚拟环境、安装 Freefall 依赖、备份并配置 `~/.dsh/profiles/desktop/cordis.patch.yml`、`~/.dsh/skills/freefall` 与 `~/.dsh/AGENTS.md`，并在 Windows「已安装的应用」中注册标准卸载入口。

## 快速安装

### 方式一：下载预构建安装包（推荐）

前往 [GitHub Releases](https://github.com/Kallo2358/DSH_freefall/releases) 下载：
- **`DSH-Freefall-Setup.exe`**：双击运行中文图形化安装向导，安装完成后从系统托盘彻底退出并重启 DeepSeek Harness 即可使用。
- **`DSH-Freefall-Portable.zip`**：解压后双击 `安装 DSH-Freefall.cmd`（卸载双击 `卸载 DSH-Freefall.cmd`）。

### 方式二：从源码自行打包安装程序

在 Windows 10 / 11 上执行（无需额外构建工具，使用系统自带 PowerShell 与 IExpress）：

```powershell
git clone https://github.com/Kallo2358/DSH_freefall.git
cd DSH_freefall
powershell -ExecutionPolicy Bypass -File .\build_installer.ps1
```

构建完成后将在 `dist\` 目录生成：
- `dist\DSH-Freefall-Setup.exe`
- `dist\DSH-Freefall-Portable.zip`

## 模型与接口自动发现

`agent_loop.py` 按以下优先级自动读取 OpenAI 兼容视觉模型配置：
1. 环境变量 `FREEFALL_PLANNER_BASE_URL` / `FREEFALL_PLANNER_API_KEY` / `FREEFALL_PLANNER_MODEL`
2. 程序目录或 `~/.dsh/freefall/planner.json`
3. DeepSeek Harness 配置 `~/.dsh/profiles/desktop/cordis.patch.yml` 中的默认模型或已配置 Provider
4. `~/.dsh/.credentials.yaml` 或环境变量 `DEEPSEEK_API_KEY`

## 目录说明

- `server.py`：Freefall MCP 服务器（提供 12 个 `freefall_*` 工具）
- `agent_loop.py`：自主视觉推理与连发操控循环
- `ui_tree.py`：全屏 Windows UI Automation / 弹出菜单 / 任务栏采集
- `companion.py` / `hud.py` / `sys_cursor.py`：整屏发光边框、中文水滴悬浮 UI 与原生系统光标接管
- `dsh_integrate.py` / `integrate.mjs`：DeepSeek Harness 自动配置与卸载还原
- `installer/setup_ui.ps1` / `installer/uninstall.ps1` / `build_installer.ps1`：图形化安装/卸载器与双形态打包脚本
- `.dsh/skills/freefall/`：DSH 技能定义与桥接脚本
- `src/` + `pyproject.toml`：上游 Freefall 0.3.0 Python 核心包

## 验证与卸载

```powershell
# 悬浮胶囊交互与超时验证
.dsh\skills\freefall\venv\Scripts\python.exe -X utf8 test_ui.py

# 单步观察 / 输入 / 令牌过期与批次验证
.dsh\skills\freefall\venv\Scripts\python.exe -X utf8 test_cycle.py

# 12 个 MCP 工具实测验证
$env:TEST_USER_SKILL="1"; node verify.mjs --live
```

卸载可通过以下任意方式完成（自动还原 DSH 配置并保留原备份）：
- Windows **设置 → 应用 → 已安装的应用 → DSH Freefall → 卸载**
- 运行安装目录下的 `uninstall.ps1`
- 或双击便携包中的 `卸载 DSH-Freefall.cmd`

## 反馈与交流

如遇到安装或使用问题、需要反馈 Bug 或提出功能建议，请直接通过 [GitHub Issues](https://github.com/Kallo2358/DSH_freefall/issues) 提交；也欢迎通过 Pull Request 参与改进。

## 致谢与许可

本项目基于 [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall) 构建，遵循 MIT 许可协议（详见 [LICENSE](LICENSE) 与 [FREEFALL-LICENSE.txt](FREEFALL-LICENSE.txt)）。
