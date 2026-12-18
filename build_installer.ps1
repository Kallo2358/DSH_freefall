<#
.SYNOPSIS
    Build redistributable Windows installer packages for DSH Freefall:
    - dist\DSH-Freefall-Setup.exe      (self-extracting GUI installer via Windows IExpress)
    - dist\DSH-Freefall-Portable.zip   (portable zip with one-click .cmd launcher)
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Dist = Join-Path $Root "dist"
$Stage = Join-Path $Dist "staging"
$PayloadDir = Join-Path $Stage "payload"
$PortableDir = Join-Path $Dist "portable"
$IExpressDir = Join-Path $Dist "iexpress"

Write-Output "=== Cleaning dist/ ==="
if (Test-Path $Dist) { Remove-Item -Path $Dist -Recurse -Force }
New-Item -ItemType Directory -Path $PayloadDir, $PortableDir, $IExpressDir -Force | Out-Null

Write-Output "=== Staging clean portable payload (zero secrets, zero hardcoded paths) ==="
$runtimeFiles = @(
    "server.py", "computer_session.py", "agent_loop.py", "tutorial_research.py", "ui_tree.py", "companion.py", "hud.py",
    "sys_cursor.py", "dsh_integrate.py", "desktop-rule.md", "AGENTS.md",
    "FREEFALL-LICENSE.txt", "README.md"
)
foreach ($f in $runtimeFiles) {
    Copy-Item -Path (Join-Path $Root $f) -Destination (Join-Path $PayloadDir $f) -Force
}
Copy-Item -Path (Join-Path $Root "installer\uninstall.ps1") -Destination (Join-Path $PayloadDir "uninstall.ps1") -Force

# Stage skill files (without local venv!)
$skillDst = Join-Path $PayloadDir ".dsh\skills\freefall"
New-Item -ItemType Directory -Path $skillDst -Force | Out-Null
foreach ($sf in @("SKILL.md", "bridge.mjs")) {
    Copy-Item -Path (Join-Path $Root ".dsh\skills\freefall\$sf") -Destination (Join-Path $skillDst $sf) -Force
}

# Stage minimal upstream Freefall Python package (src + pyproject.toml + README + LICENSE)
$UpstreamRoot = Join-Path $Root "upstream"
if (-not (Test-Path (Join-Path $UpstreamRoot "pyproject.toml"))) {
    if ((Test-Path (Join-Path $Root "pyproject.toml")) -and (Test-Path (Join-Path $Root "src"))) {
        $UpstreamRoot = $Root
    } else {
        $repoRoot = Split-Path -Parent (Split-Path -Parent $Root)
        if (Test-Path (Join-Path $repoRoot "pyproject.toml")) {
            $UpstreamRoot = $repoRoot
        } else {
            throw "Could not locate upstream Freefall source (pyproject.toml + src/)"
        }
    }
}
$upDst = Join-Path $PayloadDir "upstream"
New-Item -ItemType Directory -Path $upDst -Force | Out-Null
foreach ($uf in @("pyproject.toml", "README.md", "LICENSE")) {
    $src = Join-Path $UpstreamRoot $uf
    if (Test-Path $src) { Copy-Item -Path $src -Destination (Join-Path $upDst $uf) -Force }
}
Copy-Item -Path (Join-Path $UpstreamRoot "src") -Destination (Join-Path $upDst "src") -Recurse -Force
Get-ChildItem -Path $PayloadDir -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $PayloadDir -Recurse -File -Filter "*.pyc" | Remove-Item -Force -ErrorAction SilentlyContinue

# Copy setup_ui.ps1 at top of stage (sibling to payload/)
Copy-Item -Path (Join-Path $Root "installer\setup_ui.ps1") -Destination (Join-Path $Stage "setup_ui.ps1") -Force

# 1. Build dist\DSH-Freefall-Portable.zip
Write-Output "=== Building dist\DSH-Freefall-Portable.zip ==="
Copy-Item -Path (Join-Path $Stage "*") -Destination $PortableDir -Recurse -Force
$launchCmd = "@echo off`r`nchcp 65001 >nul`r`npowershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"%~dp0setup_ui.ps1`"`r`n"
[System.IO.File]::WriteAllText((Join-Path $PortableDir "安装 DSH-Freefall.cmd"), $launchCmd, [System.Text.UTF8Encoding]::new($false))
$uninstPortableCmd = "@echo off`r`nchcp 65001 >nul`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `"%~dp0setup_ui.ps1`" -Silent -Uninstall`r`npause`r`n"
[System.IO.File]::WriteAllText((Join-Path $PortableDir "卸载 DSH-Freefall.cmd"), $uninstPortableCmd, [System.Text.UTF8Encoding]::new($false))
$portableZip = Join-Path $Dist "DSH-Freefall-Portable.zip"
Compress-Archive -Path (Join-Path $PortableDir "*") -DestinationPath $portableZip -CompressionLevel Optimal -Force

# 2. Build payload.zip + run_setup.cmd for IExpress self-extracting EXE
Write-Output "=== Building dist\DSH-Freefall-Setup.exe (IExpress) ==="
$payloadZip = Join-Path $IExpressDir "payload.zip"
Compress-Archive -Path (Join-Path $Stage "*") -DestinationPath $payloadZip -CompressionLevel Optimal -Force

$runCmd = @'
@echo off
setlocal
set "WORK=%TEMP%\dsh_freefall_setup_%RANDOM%%RANDOM%"
mkdir "%WORK%" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "Expand-Archive -LiteralPath '%~dp0payload.zip' -DestinationPath '%WORK%' -Force; & '%WORK%\setup_ui.ps1'"
rmdir /s /q "%WORK%" >nul 2>&1
'@
[System.IO.File]::WriteAllText((Join-Path $IExpressDir "run_setup.cmd"), $runCmd, [System.Text.Encoding]::ASCII)

$setupExe = Join-Path $Dist "DSH-Freefall-Setup.exe"
$sedPath = Join-Path $IExpressDir "setup.sed"
$sed = @"
[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=1
HideExtractAnimation=1
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=
DisplayLicense=
FinishMessage=
TargetName=$setupExe
FriendlyName=DSH Freefall Setup
AppLaunched=cmd.exe /c run_setup.cmd
PostInstallCmd=<None>
AdminQuietInstCmd=
UserQuietInstCmd=
SourceFiles=SourceFiles
[Strings]
FILE0="payload.zip"
FILE1="run_setup.cmd"
[SourceFiles]
SourceFiles0=$IExpressDir\
[SourceFiles0]
%FILE0%=
%FILE1%=
"@
[System.IO.File]::WriteAllText($sedPath, $sed, [System.Text.Encoding]::ASCII)

$proc = Start-Process -FilePath "$env:WINDIR\System32\iexpress.exe" -ArgumentList "/N", "/Q", $sedPath -Wait -PassThru
if ($proc.ExitCode -ne 0 -or -not (Test-Path $setupExe)) {
    throw "IExpress packaging failed (exit code $($proc.ExitCode))"
}

# Clean up intermediate folders so dist/ only holds final release artifacts
Remove-Item -Path $Stage, $PortableDir, $IExpressDir -Recurse -Force

Write-Output "=== Release artifacts ready ==="
Get-ChildItem -Path $Dist | Select-Object Name, @{N="SizeMB";E={[math]::Round($_.Length/1MB,2)}}, FullName | Format-Table -AutoSize
