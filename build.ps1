param(
    [switch]$SkipTests
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = 'D:\Python3119\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { $Python = 'python' }

if (-not $SkipTests) {
    & $Python "$Root\tests\test_core.py"
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed' }
    & $Python "$Root\tests\test_offline_e2e.py"
    if ($LASTEXITCODE -ne 0) { throw 'Offline E2E tests failed' }
    & $Python "$Root\tests\test_window_lifecycle.py"
    if ($LASTEXITCODE -ne 0) { throw 'Window lifecycle tests failed' }
    & $Python "$Root\tests\test_background_render.py"
    if ($LASTEXITCODE -ne 0) { throw 'Background render tests failed' }
    & $Python "$Root\tests\test_runner_modes.py"
    if ($LASTEXITCODE -ne 0) { throw 'Runner mode tests failed' }
    & $Python "$Root\tests\test_automation_status.py"
    if ($LASTEXITCODE -ne 0) { throw 'Status request tests failed' }
    & $Python "$Root\tests\test_login_flow.py"
    if ($LASTEXITCODE -ne 0) { throw 'Login flow tests failed' }
    & $Python "$Root\tests\test_ui_states.py"
    if ($LASTEXITCODE -ne 0) { throw 'UI state tests failed' }
    # 多账号并行测试暂时停用，保留供后续恢复：
    # & $Python "$Root\tests\test_parallel_workers.py"
    # if ($LASTEXITCODE -ne 0) { throw 'Parallel worker tests failed' }
}

& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name '微软必应奖励每日任务程序' `
    --icon "$Root\src\ui\assets\app-icon.ico" `
    --paths "$Root\src" `
    --add-data "$Root\src\ui;ui" `
    --distpath "$Root\release" `
    --workpath "$Root\build" `
    --specpath "$Root\build" `
    "$Root\src\main.py"
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }

$Exe = "$Root\release\微软必应奖励每日任务程序.exe"
$Hash = Get-FileHash -LiteralPath $Exe -Algorithm SHA256
$HashLine = "$($Hash.Hash)  微软必应奖励每日任务程序.exe"
Set-Content -LiteralPath "$Root\release\SHA256.txt" -Value $HashLine -Encoding UTF8
Write-Output "Built: $Exe"
Write-Output "SHA256: $($Hash.Hash)"
