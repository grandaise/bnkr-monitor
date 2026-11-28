# 반다이몰 재입고·신상품 알림 — 윈도우 설치
# PowerShell 에 아래 한 줄을 붙여 넣으면 됩니다.
#   irm https://raw.githubusercontent.com/grandaise/bnkr-monitor/main/windows/install.ps1 | iex
$ErrorActionPreference = "Stop"
$Dir  = Join-Path $env:LOCALAPPDATA "bnkr-monitor"
$Task = "bnkr-monitor"

function Find-Python {
    foreach ($c in @("py", "python")) {
        $cmd = Get-Command $c -ErrorAction SilentlyContinue
        if (-not $cmd -or $cmd.Source -like "*WindowsApps*") { continue }
        $exe = & $c -3 -c "import sys; print(sys.executable)" 2>$null
        if (-not $exe) { $exe = & $c -c "import sys; print(sys.executable)" 2>$null }
        if ($exe -and (Test-Path $exe)) { return $exe.Trim() }
    }
    return $null
}

Write-Host "1/5 Python 확인" -ForegroundColor Cyan
$py = Find-Python
if (-not $py) {
    Write-Host "    Python 이 없어서 설치합니다 (winget)..."
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Null
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
    $py = Find-Python
    if (-not $py) { throw "Python 설치를 확인하지 못했습니다. https://www.python.org 에서 설치한 뒤 다시 실행해 주세요." }
}
$pyw = Join-Path (Split-Path $py) "pythonw.exe"
if (-not (Test-Path $pyw)) { $pyw = $py }
Write-Host "    $py"

Write-Host "2/5 프로그램 받기 -> $Dir" -ForegroundColor Cyan
$tmp = Join-Path $env:TEMP ("bnkr-" + [guid]::NewGuid())
New-Item -ItemType Directory -Force -Path $tmp, $Dir | Out-Null
Invoke-WebRequest "https://github.com/grandaise/bnkr-monitor/archive/refs/heads/main.zip" -OutFile "$tmp\src.zip" -UseBasicParsing
Expand-Archive "$tmp\src.zip" -DestinationPath $tmp -Force
$src = Join-Path $tmp "bnkr-monitor-main"
Copy-Item "$src\monitor.py", "$src\requirements.txt" -Destination $Dir -Force
Remove-Item $tmp -Recurse -Force

Write-Host "3/5 필요한 패키지 설치" -ForegroundColor Cyan
& $py -m pip install --user --quiet --disable-pip-version-check -r "$Dir\requirements.txt"

Write-Host "4/5 ntfy 토픽" -ForegroundColor Cyan
$topicFile = Join-Path $Dir "ntfy_topic.txt"
$old = if (Test-Path $topicFile) { (Get-Content $topicFile -Raw).Trim() } else { "" }
$topic = Read-Host ("    ntfy 토픽 이름" + $(if ($old) { " (Enter = $old)" } else { "" }))
if (-not $topic) { $topic = $old }
if (-not $topic) { throw "토픽 이름이 필요합니다." }
[IO.File]::WriteAllText($topicFile, $topic.Trim())

Write-Host "5/5 10분마다 실행되도록 작업 스케줄러에 등록" -ForegroundColor Cyan
$action   = New-ScheduledTaskAction -Execute $pyw -Argument "`"$Dir\monitor.py`"" -WorkingDirectory $Dir
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $Task -Action $action -Trigger $trigger -Settings $settings `
    -Description "반다이몰 프리미엄 반다이 재입고·신상품 ntfy 알림" -Force | Out-Null

Write-Host ""
Write-Host "지금 한 번 확인해 봅니다..." -ForegroundColor Cyan
Push-Location $Dir
& $py monitor.py
$code = $LASTEXITCODE
Pop-Location
Write-Host ""
if ($code -eq 0) {
    Write-Host "완료! 휴대폰에 '반다이몰 모니터 시작' 알림이 왔는지 확인하세요." -ForegroundColor Green
} else {
    Write-Host "확인에 실패했습니다. 위 메시지를 Claude 에게 알려 주세요." -ForegroundColor Yellow
}
Write-Host "끄기:  Unregister-ScheduledTask -TaskName $Task -Confirm:`$false"
