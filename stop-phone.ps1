[CmdletBinding()]
param(
    [string]$ProfilePath = (Join-Path $env:USERPROFILE '.phone-assistant\profile.json'),
    [switch]$RestoreMicrophone
)
$ErrorActionPreference = 'Stop'
$ProfilePath = [IO.Path]::GetFullPath($ProfilePath)
. (Join-Path $PSScriptRoot 'task-name.ps1')
. (Join-Path $PSScriptRoot 'phone.ps1') -ProfilePath $ProfilePath
$config = Get-Content -LiteralPath $ProfilePath -Raw | ConvertFrom-Json
Assert-PhoneDevice $config
if ((Get-PhoneCallState $config) -ne 'idle') { throw '통화가 끝난 뒤 중지하세요.' }
$taskName = Get-PhoneTaskName $ProfilePath
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
    if (-not ($task.Actions.Arguments -join ' ').Contains((Join-Path $PSScriptRoot 'start-phone-hidden.vbs'))) { throw '다른 프로그램의 예약 작업이므로 중지하지 않습니다.' }
    Disable-ScheduledTask -TaskName $taskName | Out-Null
    Stop-ScheduledTask -TaskName $taskName
}
$statePath = Join-Path (Split-Path -Parent $ProfilePath) 'service-state.json'
if (Test-Path -LiteralPath $statePath) {
    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    if ($state.voice -notin @('waiting','stopped','device_unavailable') -or $state.finishing_calls -gt 0) {
        throw '통화 준비 또는 종료 정리 중입니다. 정리가 끝난 뒤 중지하세요.'
    }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$state.pid)"
    if ($process) {
        if (-not $process.CommandLine.Contains((Join-Path $PSScriptRoot 'phone_service.py')) -or -not $process.CommandLine.Contains($ProfilePath)) { throw '프로세스 소유 대조 실패. 다른 프로세스는 중지하지 않습니다.' }
        Stop-Process -Id $process.ProcessId -ErrorAction Stop
        if (Get-Process -Id $process.ProcessId -ErrorAction SilentlyContinue) { throw '프로세스 종료 미확인' }
    }
}
if ($RestoreMicrophone) {
    $result = Invoke-PhoneAdb $config @('shell','content','call','--uri','content://io.github.phoneassistant.caller','--method','dedicated','--arg','false')
    if ($result -notmatch 'muted=false') { throw '마이크 복구 미확인' }
}
[pscustomobject]@{stopped=$true; startup_disabled=[bool]$task; microphone_restored=[bool]$RestoreMicrophone} | ConvertTo-Json
