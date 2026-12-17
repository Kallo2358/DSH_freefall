param(
    [string]$DshHome = (Join-Path $env:USERPROFILE ".dsh"),
    [switch]$Silent
)

$ErrorActionPreference = "Stop"
$InstallDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $Silent) {
    Add-Type -AssemblyName System.Windows.Forms
    $ans = [System.Windows.Forms.MessageBox]::Show(
        "确定要卸载「DSH Freefall 桌面操控插件」并恢复 DeepSeek Harness 配置吗？`n`n目录：$InstallDir",
        "卸载 DSH Freefall",
        [System.Windows.Forms.MessageBoxButtons]::YesNo,
        [System.Windows.Forms.MessageBoxIcon]::Question
    )
    if ($ans -ne "Yes") { exit 0 }
}

try {
    Add-Type -Namespace FreefallUninst -Name Native -MemberDefinition '[DllImport("user32.dll")] public static extern bool SystemParametersInfoW(uint uiAction, uint uiParam, IntPtr pvParam, uint fWinIni);' -ErrorAction SilentlyContinue
    [FreefallUninst.Native]::SystemParametersInfoW(0x0057, 0, [IntPtr]::Zero, 0) | Out-Null
} catch {}

$py = Join-Path $InstallDir ".venv\Scripts\python.exe"
$integrator = Join-Path $InstallDir "dsh_integrate.py"
if ((Test-Path $py) -and (Test-Path $integrator)) {
    & $py -X utf8 $integrator --uninstall --install-dir $InstallDir --dsh-home $DshHome | Out-Null
}

$regPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\DHS-Freefall"
if (Test-Path $regPath) {
    Remove-Item -Path $regPath -Recurse -Force -ErrorAction SilentlyContinue
}

Start-Process -FilePath "cmd.exe" -ArgumentList "/c ping 127.0.0.1 -n 3 >nul & rmdir /s /q `"$InstallDir`"" -WindowStyle Hidden

if (-not $Silent) {
    [System.Windows.Forms.MessageBox]::Show(
        "已卸载 DSH Freefall 桌面操控插件。请重启 DeepSeek Harness 生效。",
        "卸载完成",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Information
    ) | Out-Null
}
