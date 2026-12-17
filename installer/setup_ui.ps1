param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "DHS-Freefall"),
    [string]$DshHome = (Join-Path $env:USERPROFILE ".dsh"),
    [string]$BaseUrl = "",
    [string]$ApiKey = "",
    [string]$Model = "",
    [switch]$Silent,
    [switch]$SkipRegistry,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$PayloadRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
if (Test-Path (Join-Path $PayloadRoot "payload")) {
    $SourceRoot = Join-Path $PayloadRoot "payload"
} else {
    $SourceRoot = $PayloadRoot
}

function Invoke-Native([string]$Exe, [string[]]$ArgList, [string]$StdinText = $null) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($null -ne $StdinText) {
            $out = $StdinText | & $Exe @ArgList 2>&1
        } else {
            $out = & $Exe @ArgList 2>&1
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    return [PSCustomObject]@{
        ExitCode = $code
        Output   = @($out | ForEach-Object { $_.ToString() })
    }
}

function Find-UvExe {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        (Join-Path $env:USERPROFILE ".local\bin\uv.exe"),
        (Join-Path $env:USERPROFILE ".cargo\bin\uv.exe"),
        (Join-Path $env:LOCALAPPDATA "uv\uv.exe")
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    $wingetDir = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path $wingetDir) {
        $hit = Get-ChildItem -Path $wingetDir -Filter "uv.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}

function Ensure-UvExe([scriptblock]$Log) {
    $uv = Find-UvExe
    if ($uv) {
        [void](& $Log "已检测到 uv：$uv")
        return $uv
    }
    [void](& $Log "未检测到 uv，正在自动安装 Astral uv（用于自动准备 Python 3.12 环境）...")
    $env:UV_UNMANAGED_INSTALL = Join-Path $env:LOCALAPPDATA "uv"
    Invoke-RestMethod "https://astral.sh/uv/install.ps1" | Invoke-Expression | Out-Null
    $uv = Find-UvExe
    if (-not $uv) {
        throw "自动安装 uv 失败，请检查网络连接或手动安装 uv (https://docs.astral.sh/uv/)。"
    }
    [void](& $Log "uv 安装成功：$uv")
    return $uv
}

function Remove-DshConfigFallback([string]$TargetDshHome, [scriptblock]$Log) {
    # Pure PowerShell cleanup fallback in case .venv was already deleted or installed elsewhere
    $patchFile = Join-Path $TargetDshHome "profiles\desktop\cordis.patch.yml"
    if (Test-Path $patchFile) {
        $text = [System.IO.File]::ReadAllText($patchFile, [System.Text.UTF8Encoding]::new($false))
        $cleaned = [regex]::Replace($text, '(?ms)# >>> DHS-FREEFALL-MCP-START >>>.*?# <<< DHS-FREEFALL-MCP-END <<<\r?\n?', '')
        $cleaned = [regex]::Replace($cleaned, '(?ms)^- insert:\r?\n[ \t]+- id: mcp-freefall\r?\n(?:[ \t]+.*\r?\n?)*', '')
        if ($cleaned -ne $text) {
            Copy-Item $patchFile ($patchFile + ".bak-freefall-" + [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()) -Force
            [System.IO.File]::WriteAllText($patchFile, ($cleaned.TrimEnd() + "`n"), [System.Text.UTF8Encoding]::new($false))
            & $Log "  已从 DSH 配置移除 mcp-freefall：$patchFile"
        }
    }
    $skillDir = Join-Path $TargetDshHome "skills\freefall"
    if ((Test-Path $skillDir) -and (Test-Path (Join-Path $skillDir ".dhs-freefall"))) {
        Remove-Item -Path $skillDir -Recurse -Force -ErrorAction SilentlyContinue
        & $Log "  已移除全局技能：$skillDir"
    }
    $agentsFile = Join-Path $TargetDshHome "AGENTS.md"
    if (Test-Path $agentsFile) {
        $lines = [System.IO.File]::ReadAllLines($agentsFile, [System.Text.UTF8Encoding]::new($false))
        $kept = @($lines | Where-Object { $_ -notmatch 'mcp__freefall__' -and $_ -notmatch '自动使用 freefall 技能' })
        if ($kept.Count -ne $lines.Count) {
            Copy-Item $agentsFile ($agentsFile + ".bak-freefall-" + [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()) -Force
            $next = if ($kept.Count -gt 0) { ($kept -join "`n") + "`n" } else { "" }
            [System.IO.File]::WriteAllText($agentsFile, $next, [System.Text.UTF8Encoding]::new($false))
            & $Log "  已从全局规则移除 Freefall 条目：$agentsFile"
        }
    }
}

function Invoke-UninstallCore([string]$TargetDir, [string]$TargetDshHome, [bool]$NoReg, [scriptblock]$Log) {
    & $Log "正在恢复系统默认鼠标指针..."
    try {
        Add-Type -Namespace FreefallNative -Name CursorRestore -MemberDefinition '[DllImport("user32.dll")] public static extern bool SystemParametersInfoW(uint uiAction, uint uiParam, IntPtr pvParam, uint fWinIni);' -ErrorAction SilentlyContinue
        [FreefallNative.CursorRestore]::SystemParametersInfoW(0x0057, 0, [IntPtr]::Zero, 0) | Out-Null
    } catch {}

    # Also check registered InstallLocation if TargetDir is missing
    $regPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\DHS-Freefall"
    if ((-not (Test-Path $TargetDir)) -and (Test-Path $regPath)) {
        $regLoc = (Get-ItemProperty -Path $regPath -Name "InstallLocation" -ErrorAction SilentlyContinue).InstallLocation
        if ($regLoc -and (Test-Path $regLoc)) { $TargetDir = $regLoc }
    }

    $py = Join-Path $TargetDir ".venv\Scripts\python.exe"
    $integrator = Join-Path $TargetDir "dsh_integrate.py"
    if ((Test-Path $py) -and (Test-Path $integrator)) {
        & $Log "正在从 DeepSeek Harness 移除 Freefall 配置、技能与全局规则..."
        $res = Invoke-Native $py @("-X", "utf8", $integrator, "--uninstall", "--install-dir", $TargetDir, "--dsh-home", $TargetDshHome)
        foreach ($line in $res.Output) { & $Log "  $line" }
    } else {
        & $Log "正在清理 DeepSeek Harness 中的 Freefall 配置、技能与全局规则..."
        Remove-DshConfigFallback $TargetDshHome $Log
    }

    if (-not $NoReg) {
        if (Test-Path $regPath) {
            Remove-Item -Path $regPath -Recurse -Force -ErrorAction SilentlyContinue
            & $Log "已移除 Windows 应用卸载注册项。"
        }
    }

    if (Test-Path $TargetDir) {
        & $Log "正在清理安装目录：$TargetDir"
        Remove-Item -Path $TargetDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    & $Log "卸载完成！请重启 DeepSeek Harness 生效。"
}

function Invoke-InstallCore(
    [string]$TargetDir,
    [string]$TargetDshHome,
    [string]$CustomBaseUrl,
    [string]$CustomApiKey,
    [string]$CustomModel,
    [bool]$NoReg,
    [scriptblock]$Log,
    [scriptblock]$Progress
) {
    & $Progress 8
    & $Log "=== 开始安装 DSH Freefall 桌面操控插件 ==="
    & $Log "安装目录：$TargetDir"
    & $Log "DSH 配置目录：$TargetDshHome"

    if (-not (Test-Path $TargetDir)) {
        New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    }

    & $Progress 18
    & $Log "[1/6] 正在复制核心程序与 Freefall 引擎文件..."
    $copyItems = @(
        "server.py", "agent_loop.py", "ui_tree.py", "companion.py", "hud.py",
        "sys_cursor.py", "dsh_integrate.py", "desktop-rule.md", "AGENTS.md",
        "FREEFALL-LICENSE.txt", "README.md", "uninstall.ps1"
    )
    foreach ($item in $copyItems) {
        $src = Join-Path $SourceRoot $item
        if (Test-Path $src) {
            Copy-Item -Path $src -Destination (Join-Path $TargetDir $item) -Force
        }
    }
    foreach ($dir in @(".dsh", "upstream")) {
        $srcDir = Join-Path $SourceRoot $dir
        $dstDir = Join-Path $TargetDir $dir
        if (Test-Path $srcDir) {
            if (Test-Path $dstDir) { Remove-Item -Path $dstDir -Recurse -Force }
            Copy-Item -Path $srcDir -Destination $dstDir -Recurse -Force
        }
    }

    $uninstCmd = "@echo off`r`nchcp 65001 >nul`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `"%~dp0uninstall.ps1`"`r`n"
    [System.IO.File]::WriteAllText((Join-Path $TargetDir "卸载 DSH-Freefall.cmd"), $uninstCmd, [System.Text.UTF8Encoding]::new($false))

    if ($CustomBaseUrl.Trim() -or $CustomApiKey.Trim() -or $CustomModel.Trim()) {
        $plannerObj = @{}
        if ($CustomBaseUrl.Trim()) { $plannerObj["base_url"] = $CustomBaseUrl.Trim() }
        if ($CustomApiKey.Trim())  { $plannerObj["api_key"]  = $CustomApiKey.Trim() }
        if ($CustomModel.Trim())   { $plannerObj["model"]    = $CustomModel.Trim() }
        $plannerJson = ($plannerObj | ConvertTo-Json -Depth 3)
        [System.IO.File]::WriteAllText((Join-Path $TargetDir "planner.json"), $plannerJson, [System.Text.UTF8Encoding]::new($false))
        & $Log "已写入自定义规划模型配置 planner.json。"
    }

    & $Progress 32
    & $Log "[2/6] 正在准备独立 Python 3.12 运行环境..."
    $uv = Ensure-UvExe $Log
    $venvDir = Join-Path $TargetDir ".venv"
    $pyExe = Join-Path $venvDir "Scripts\python.exe"
    if (-not (Test-Path $pyExe)) {
        $venvRes = Invoke-Native $uv @("venv", "--python", "3.12", $venvDir)
        if ($venvRes.ExitCode -ne 0) {
            throw "创建 Python 3.12 虚拟环境失败：`n$($venvRes.Output -join "`n")"
        }
    } else {
        & $Log "检测到已有虚拟环境，直接复用：$venvDir"
    }

    & $Progress 55
    & $Log "[3/6] 正在安装 Freefall、PySide6 悬浮界面与 Windows UI Automation 依赖（首次约 30~60 秒）..."
    $upstreamDir = Join-Path $TargetDir "upstream"
    $pipRes = Invoke-Native $uv @("pip", "install", "--python", $pyExe, $upstreamDir, "PySide6-Essentials==6.12.1", "uiautomation==2.0.29")
    if ($pipRes.ExitCode -ne 0) {
        & $Log "默认源安装失败，正在自动切换清华 PyPI 镜像重试..."
        $pipRes = Invoke-Native $uv @("pip", "install", "--python", $pyExe, "--default-index", "https://pypi.tuna.tsinghua.edu.cn/simple", $upstreamDir, "PySide6-Essentials==6.12.1", "uiautomation==2.0.29")
        if ($pipRes.ExitCode -ne 0) {
            throw "依赖安装失败：`n$($pipRes.Output -join "`n")"
        }
    }
    & $Log "依赖安装完成。"

    & $Progress 78
    & $Log "[4/6] 正在自动接入 DeepSeek Harness（原配置会自动备份）..."
    $integrator = Join-Path $TargetDir "dsh_integrate.py"
    $intRes = Invoke-Native $pyExe @("-X", "utf8", $integrator, "--apply", "--install-dir", $TargetDir, "--python", $pyExe, "--dsh-home", $TargetDshHome)
    if ($intRes.ExitCode -ne 0) {
        throw "接入 DSH 失败：`n$($intRes.Output -join "`n")"
    }
    foreach ($line in $intRes.Output) { & $Log "  $line" }

    & $Progress 88
    if (-not $NoReg) {
        & $Log "[5/6] 正在注册 Windows「应用和功能」卸载入口..."
        $regPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\DHS-Freefall"
        New-Item -Path $regPath -Force | Out-Null
        Set-ItemProperty -Path $regPath -Name "DisplayName" -Value "DSH Freefall 桌面操控插件"
        Set-ItemProperty -Path $regPath -Name "DisplayVersion" -Value "1.0.0"
        Set-ItemProperty -Path $regPath -Name "Publisher" -Value "DHS_freefall"
        Set-ItemProperty -Path $regPath -Name "InstallLocation" -Value $TargetDir
        Set-ItemProperty -Path $regPath -Name "UninstallString" -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$TargetDir\uninstall.ps1`""
        Set-ItemProperty -Path $regPath -Name "NoModify" -Value 1 -Type DWord
        Set-ItemProperty -Path $regPath -Name "NoRepair" -Value 1 -Type DWord
    } else {
        & $Log "[5/6] 跳过系统注册表写入（测试模式）。"
    }

    & $Progress 95
    & $Log "[6/6] 正在执行启动自检（校验 12 个 MCP 工具与核心模块）..."
    $checkCode = @"
import asyncio, sys
sys.path.insert(0, r'$TargetDir')
import server, agent_loop, ui_tree, companion, sys_cursor
tools = asyncio.run(server.server.list_tools())
names = [t.name for t in tools]
assert len(names) == 12, f'Expected 12 tools, got {len(names)}: {names}'
print('SELF_CHECK_OK:', len(names), 'tools:', ', '.join(names))
"@
    $chkRes = Invoke-Native $pyExe @("-X", "utf8", "-") $checkCode
    if ($chkRes.ExitCode -ne 0) {
        throw "启动自检失败：`n$($chkRes.Output -join "`n")"
    }
    foreach ($line in $chkRes.Output) { & $Log "  $line" }

    & $Progress 100
    & $Log "=== 安装成功！请彻底退出并重新打开 DeepSeek Harness 即可使用 ==="
}

if ($Silent) {
    $logFn = { param($m) [Console]::WriteLine($m) }
    $progFn = { param($p) }
    if ($Uninstall) {
        Invoke-UninstallCore $InstallDir $DshHome ([bool]$SkipRegistry) $logFn
    } else {
        Invoke-InstallCore $InstallDir $DshHome $BaseUrl $ApiKey $Model ([bool]$SkipRegistry) $logFn $progFn
    }
    exit 0
}

# --- Modern Chinese WinForms Installer GUI ---
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = "DSH Freefall 桌面操控插件 — 安装程序"
$form.Size = New-Object System.Drawing.Size(660, 560)
$form.StartPosition = "CenterScreen"
$form.FormBorderStyle = "FixedDialog"
$form.MaximizeBox = $false
$form.BackColor = [System.Drawing.Color]::FromArgb(248, 249, 252)
$form.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 9.5)

$header = New-Object System.Windows.Forms.Panel
$header.Dock = "Top"
$header.Height = 76
$header.BackColor = [System.Drawing.Color]::FromArgb(28, 30, 38)
$form.Controls.Add($header)

$titleLbl = New-Object System.Windows.Forms.Label
$titleLbl.Text = "DSH Freefall 桌面操控插件"
$titleLbl.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 15, [System.Drawing.FontStyle]::Bold)
$titleLbl.ForeColor = [System.Drawing.Color]::FromArgb(255, 122, 74)
$titleLbl.Location = New-Object System.Drawing.Point(22, 14)
$titleLbl.AutoSize = $true
$header.Controls.Add($titleLbl)

$subLbl = New-Object System.Windows.Forms.Label
$subLbl.Text = "DeepSeek Harness Windows 自主桌面操控 · 整屏边框 + 水滴光标 + 一次授权 + 礼让自动恢复"
$subLbl.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 8.8)
$subLbl.ForeColor = [System.Drawing.Color]::FromArgb(205, 210, 220)
$subLbl.Location = New-Object System.Drawing.Point(24, 46)
$subLbl.AutoSize = $true
$header.Controls.Add($subLbl)

$lblDir = New-Object System.Windows.Forms.Label
$lblDir.Text = "安装目录："
$lblDir.Location = New-Object System.Drawing.Point(24, 96)
$lblDir.AutoSize = $true
$form.Controls.Add($lblDir)

$txtDir = New-Object System.Windows.Forms.TextBox
$txtDir.Text = $InstallDir
$txtDir.Location = New-Object System.Drawing.Point(108, 92)
$txtDir.Size = New-Object System.Drawing.Size(420, 26)
$form.Controls.Add($txtDir)

$btnBrowse = New-Object System.Windows.Forms.Button
$btnBrowse.Text = "浏览..."
$btnBrowse.Location = New-Object System.Drawing.Point(538, 91)
$btnBrowse.Size = New-Object System.Drawing.Size(84, 28)
$btnBrowse.Add_Click({
    $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
    $dlg.SelectedPath = $txtDir.Text
    if ($dlg.ShowDialog() -eq "OK") { $txtDir.Text = Join-Path $dlg.SelectedPath "DHS-Freefall" }
})
$form.Controls.Add($btnBrowse)

$dshDetected = Test-Path (Join-Path $DshHome "profiles\desktop")
$lblDsh = New-Object System.Windows.Forms.Label
$lblDsh.Text = if ($dshDetected) { "已检测到本机 DSH 配置目录：$DshHome（将自动复用 DSH 模型配置并备份原文件）" } else { "未检测到 $DshHome\profiles\desktop，安装程序将自动为您创建 DSH 桌面配置。" }
$lblDsh.ForeColor = if ($dshDetected) { [System.Drawing.Color]::FromArgb(30, 128, 82) } else { [System.Drawing.Color]::FromArgb(180, 105, 20) }
$lblDsh.Location = New-Object System.Drawing.Point(24, 128)
$lblDsh.Size = New-Object System.Drawing.Size(600, 22)
$form.Controls.Add($lblDsh)

$grpApi = New-Object System.Windows.Forms.GroupBox
$grpApi.Text = "视觉规划模型设置（可选，留空则自动读取本机 DSH 配置）"
$grpApi.Location = New-Object System.Drawing.Point(24, 156)
$grpApi.Size = New-Object System.Drawing.Size(598, 114)
$form.Controls.Add($grpApi)

$lUrl = New-Object System.Windows.Forms.Label; $lUrl.Text = "API 地址："; $lUrl.Location = New-Object System.Drawing.Point(14, 28); $lUrl.AutoSize = $true; $grpApi.Controls.Add($lUrl)
$txtUrl = New-Object System.Windows.Forms.TextBox; $txtUrl.Location = New-Object System.Drawing.Point(94, 24); $txtUrl.Size = New-Object System.Drawing.Size(486, 24); $grpApi.Controls.Add($txtUrl)

$lKey = New-Object System.Windows.Forms.Label; $lKey.Text = "API Key："; $lKey.Location = New-Object System.Drawing.Point(14, 58); $lKey.AutoSize = $true; $grpApi.Controls.Add($lKey)
$txtKey = New-Object System.Windows.Forms.TextBox; $txtKey.Location = New-Object System.Drawing.Point(94, 54); $txtKey.Size = New-Object System.Drawing.Size(250, 24); $txtKey.UseSystemPasswordChar = $true; $grpApi.Controls.Add($txtKey)

$lMod = New-Object System.Windows.Forms.Label; $lMod.Text = "模型名称："; $lMod.Location = New-Object System.Drawing.Point(354, 58); $lMod.AutoSize = $true; $grpApi.Controls.Add($lMod)
$txtMod = New-Object System.Windows.Forms.TextBox; $txtMod.Location = New-Object System.Drawing.Point(428, 54); $txtMod.Size = New-Object System.Drawing.Size(152, 24); $grpApi.Controls.Add($txtMod)

$lHint = New-Object System.Windows.Forms.Label
$lHint.Text = "提示：只要目标电脑已配置好 DeepSeek Harness（支持读图模型），以上三项全部留空即可。"
$lHint.ForeColor = [System.Drawing.Color]::FromArgb(100, 106, 118)
$lHint.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 8.3)
$lHint.Location = New-Object System.Drawing.Point(14, 86)
$lHint.AutoSize = $true
$grpApi.Controls.Add($lHint)

$progress = New-Object System.Windows.Forms.ProgressBar
$progress.Location = New-Object System.Drawing.Point(24, 282)
$progress.Size = New-Object System.Drawing.Size(598, 18)
$progress.Minimum = 0
$progress.Maximum = 100
$form.Controls.Add($progress)

$logBox = New-Object System.Windows.Forms.TextBox
$logBox.Multiline = $true
$logBox.ReadOnly = $true
$logBox.ScrollBars = "Vertical"
$logBox.Location = New-Object System.Drawing.Point(24, 308)
$logBox.Size = New-Object System.Drawing.Size(598, 152)
$logBox.BackColor = [System.Drawing.Color]::FromArgb(24, 26, 33)
$logBox.ForeColor = [System.Drawing.Color]::FromArgb(230, 234, 242)
$logBox.Font = New-Object System.Drawing.Font("Consolas", 9)
$logBox.Text = "准备就绪。点击「一键安装」自动部署独立运行环境并接入 DeepSeek Harness。`r`n"
$form.Controls.Add($logBox)

$btnInstall = New-Object System.Windows.Forms.Button
$btnInstall.Text = "一键安装"
$btnInstall.Location = New-Object System.Drawing.Point(410, 474)
$btnInstall.Size = New-Object System.Drawing.Size(124, 34)
$btnInstall.BackColor = [System.Drawing.Color]::FromArgb(255, 114, 70)
$btnInstall.ForeColor = [System.Drawing.Color]::White
$btnInstall.FlatStyle = "Flat"
$btnInstall.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 10, [System.Drawing.FontStyle]::Bold)
$form.Controls.Add($btnInstall)

$btnUninst = New-Object System.Windows.Forms.Button
$btnUninst.Text = "卸载已装版本"
$btnUninst.Location = New-Object System.Drawing.Point(24, 474)
$btnUninst.Size = New-Object System.Drawing.Size(120, 34)
$form.Controls.Add($btnUninst)

$btnClose = New-Object System.Windows.Forms.Button
$btnClose.Text = "关闭"
$btnClose.Location = New-Object System.Drawing.Point(542, 474)
$btnClose.Size = New-Object System.Drawing.Size(80, 34)
$btnClose.Add_Click({ $form.Close() })
$form.Controls.Add($btnClose)

$appendLog = {
    param($msg)
    $logBox.AppendText("$msg`r`n")
    $logBox.SelectionStart = $logBox.Text.Length
    $logBox.ScrollToCaret()
    [System.Windows.Forms.Application]::DoEvents()
}
$setProg = {
    param($val)
    $progress.Value = [Math]::Max(0, [Math]::Min(100, [int]$val))
    [System.Windows.Forms.Application]::DoEvents()
}

$btnInstall.Add_Click({
    $btnInstall.Enabled = $false
    $btnUninst.Enabled = $false
    $btnBrowse.Enabled = $false
    try {
        Invoke-InstallCore $txtDir.Text $DshHome $txtUrl.Text $txtKey.Text $txtMod.Text ([bool]$SkipRegistry) $appendLog $setProg
        [System.Windows.Forms.MessageBox]::Show(
            "安装完成！`n`n请彻底退出并重新打开 DeepSeek Harness，然后直接说：`n「操控我电脑，打开记事本输入测试成功」`n即可体验。",
            "DSH Freefall 安装成功",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Information
        ) | Out-Null
    } catch {
        & $appendLog "错误：$($_.Exception.Message)"
        [System.Windows.Forms.MessageBox]::Show(
            "安装过程中出现错误：`n$($_.Exception.Message)",
            "安装失败",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error
        ) | Out-Null
    } finally {
        $btnInstall.Enabled = $true
        $btnUninst.Enabled = $true
        $btnBrowse.Enabled = $true
    }
})

$btnUninst.Add_Click({
    $ans = [System.Windows.Forms.MessageBox]::Show(
        "确定要从本机卸载 DSH Freefall 并移除 DSH 中的配置吗？",
        "确认卸载",
        [System.Windows.Forms.MessageBoxButtons]::YesNo,
        [System.Windows.Forms.MessageBoxIcon]::Question
    )
    if ($ans -ne "Yes") { return }
    $btnInstall.Enabled = $false
    $btnUninst.Enabled = $false
    try {
        Invoke-UninstallCore $txtDir.Text $DshHome ([bool]$SkipRegistry) $appendLog
        [System.Windows.Forms.MessageBox]::Show("卸载已完成，重启 DeepSeek Harness 后生效。", "卸载完成") | Out-Null
    } catch {
        & $appendLog "卸载出错：$($_.Exception.Message)"
    } finally {
        $btnInstall.Enabled = $true
        $btnUninst.Enabled = $true
    }
})

[void]$form.ShowDialog()
