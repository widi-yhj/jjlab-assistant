# 사용자 로그인 후 창 없이 전화·문자 대기를 시작한다.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$Codex,
    [string]$ProfilePath = (Join-Path $env:USERPROFILE '.phone-assistant\profile.json')
)
$ErrorActionPreference='Stop'
$service = Join-Path $PSScriptRoot 'phone_service.py'
$root = Split-Path -Parent $ProfilePath
$statePath = Join-Path $root 'service-state.json'
if (Test-Path -LiteralPath $statePath) {
    $state = Get-Content -Raw -LiteralPath $statePath | ConvertFrom-Json
    $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$state.pid)"
    if ($existing -and $existing.CommandLine.Contains($service) -and $existing.CommandLine.Contains($ProfilePath)) {
        # 폰이 문자 앱을 정지시킨 경우 대기 중에만 정상 실행 화면으로 복구한다.
        if ($state.voice -eq 'waiting' -and $state.sms -eq 'unavailable') {
            $profile = Get-Content -Raw -LiteralPath $ProfilePath | ConvertFrom-Json
            if (-not $profile.monitorSms) { return }
            if ($profile.serial -notmatch '^[A-Za-z0-9]+$') { throw 'USB 기기 식별자가 올바르지 않습니다.' }
            & adb.exe -s $profile.serial shell am start -n me.capcom.smsgateway/.MainActivity | Out-Null
            if ($LASTEXITCODE -ne 0) { throw '문자 앱을 다시 실행하지 못했습니다.' }
        }
        return
    }
}
if (-not (Test-Path -LiteralPath $Codex)) {
    # 앱 업데이트로 버전별 실행 파일이 바뀌면 현재 설치본을 다시 찾는다.
    $installed = Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA 'OpenAI\Codex\bin\*\codex.exe') -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
    if ($installed) { $Codex = $installed.FullName }
}
if (-not (Test-Path -LiteralPath $Python) -or -not (Test-Path -LiteralPath $Codex)) { throw '전화 런타임 경로를 찾지 못했습니다.' }
$arguments = '-B -X utf8 "{0}" --profile "{1}" listen --codex "{2}"' -f $service,$ProfilePath,$Codex
Start-Process -FilePath $Python -ArgumentList $arguments -WindowStyle Hidden -WorkingDirectory $PSScriptRoot `
    -RedirectStandardOutput (Join-Path $root 'service.stdout.log') -RedirectStandardError (Join-Path $root 'service.stderr.log') | Out-Null
