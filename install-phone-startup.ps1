[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$Codex,
    [string]$ProfilePath = (Join-Path $env:USERPROFILE '.phone-assistant\profile.json')
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'task-name.ps1')
$ProfilePath = [IO.Path]::GetFullPath($ProfilePath)
$taskName = Get-PhoneTaskName $ProfilePath
$hiddenLauncher = Join-Path $PSScriptRoot 'start-phone-hidden.vbs'
foreach ($path in @($Python,$Codex,$ProfilePath,$hiddenLauncher)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "시작 파일이 없습니다: $path" }
}
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    if (-not ($existing.Actions.Arguments -join ' ').Contains($hiddenLauncher)) { throw '같은 이름의 다른 예약 작업이 있어 보존합니다.' }
    Export-ScheduledTask -TaskName $taskName | Set-Content -LiteralPath ($ProfilePath + '.startup-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.xml') -Encoding unicode
}
$currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$arguments = '//B //NoLogo "{0}" "{1}" "{2}" "{3}"' -f $hiddenLauncher,$Python,$Codex,$ProfilePath
$action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32\wscript.exe') -Argument $arguments -WorkingDirectory $PSScriptRoot
$logon = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -Hidden -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($logon,$repeat) -Principal $principal -Settings $settings -Description '전화 대기 자동 시작. 1분 로컬 프로세스 확인, 대기 중 AI 호출 없음.' -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
for ($attempt=0; $attempt -lt 15; $attempt++) {
    Start-Sleep -Seconds 1
    $statePath = Join-Path (Split-Path -Parent $ProfilePath) 'service-state.json'
    if (Test-Path -LiteralPath $statePath) {
        $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$state.pid)"
        $age = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() - $state.updated_at_ms
        if ($process -and $process.CommandLine.Contains((Join-Path $PSScriptRoot 'phone_service.py')) -and $process.CommandLine.Contains($ProfilePath) -and $age -ge 0 -and $age -lt 30000) { break }
    }
}
if ($attempt -eq 15) { throw '예약 작업 등록은 됐지만 대기 실행을 확인하지 못했습니다. service.stderr.log를 확인하세요.' }
[pscustomobject]@{task=$taskName; running=$true; check_interval_seconds=60} | ConvertTo-Json
