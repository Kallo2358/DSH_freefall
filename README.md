# DSH Freefall — Windows 桌面自主操控版（for DeepSeek Harness）

面向 **Windows 10 / 11 + DeepSeek Harness (DSH)** 的 Freefall 桌面自主操控适配版，基于 [`walidboulanouar/freefall`](https://github.com/walidboulanouar/freefall)（v0.3.0，MIT License）核心构建。

本仓库已精简移除上游 macOS / Linux / Rust 桌面端目录，仅保留运行与离线构建安装包所需的 Freefall Python 核心（`src/` + `pyproject.toml`）与完整的 Windows + DSH 集成层。

## 核心特性

1. **Claude Computer Use 风格直接操控（`freefall_computer`，首选主力）**
   - 直接对 DeepSeek Harness 说「操控我电脑……」，由 **DSH 当前主模型本人**（完整推理、完整上下文、完整搜索能力，无中间小模型降智，无需额外配置外部 API Key）直接通过 `freefall_computer` 看屏并批量操作真实图形界面。
   - **一次授权，全程顺畅连贯**：首次操作顶部弹出**一次**中文确认胶囊；授权后整屏亮起暖橙色呼吸边框、顶部状态条与 Freefall 系统水滴光标，全程**不再弹中途确认框**；单次可流畅连发 1–20 条动作（约 0.3–1 秒返回最新高清截图与全屏 `#N` UIA 控件列表）。
   - **原生提速与精准定位原语**：支持 `focus "窗口名"`（50ms 切窗）、`open "应用/网址"`、`ime en`（Blender 等快捷键软件自动切英文输入法）、`#N` 控件直达、中键拖拽旋转（Blender 视角）、小键盘 `numpad1/3/7/.`、`zoom=[x,y,w,h]` 2.5 倍局部放大，以及贴合 DSH 视觉预算的 `1000px` 0–1000 刻度网格与实时光标渲染。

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
