param([switch]$GlobalSkill)
$ErrorActionPreference='Stop'
$src=Join-Path $PSScriptRoot '.dsh\skills\freefall'
$dest=$src
if($GlobalSkill){
  $dest=Join-Path $HOME '.dsh\skills\freefall'
  if(Test-Path $dest){throw "Already exists: $dest"}
  New-Item -ItemType Directory -Path $dest | Out-Null
  Copy-Item "$src\SKILL.md","$src\bridge.mjs" -Destination $dest
}
$venv=Join-Path $dest 'venv'
if(!$env:FREEFALL_BIN -and !(Get-Command freefall -ErrorAction SilentlyContinue)){
  if(!(Test-Path "$venv\Scripts\python.exe")){
    uv venv --python 3.12 $venv
    if($LASTEXITCODE){throw 'Python setup failed'}
  }
  uv pip install --python "$venv\Scripts\python.exe" 'git+https://github.com/walidboulanouar/freefall.git'
  if($LASTEXITCODE){throw 'Freefall install failed'}
}
if(Test-Path "$venv\Scripts\python.exe"){
  uv pip install --python "$venv\Scripts\python.exe" PySide6-Essentials==6.12.1
  if($LASTEXITCODE){throw 'Freefall UI setup failed'}
}
node "$dest\bridge.mjs" check
if($LASTEXITCODE){throw 'MCP check failed'}
