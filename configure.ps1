# 새 사용자 설정만 저장한다. 실제 기기 설치·발신·대기 시작은 하지 않는다.
[CmdletBinding()]
param(
    [string]$ProfilePath = (Join-Path $env:USERPROFILE '.phone-assistant\profile.json'),
    [Parameter(Mandatory=$true)][string]$Serial,
    [Parameter(Mandatory=$true)][string]$ExpectedModel,
    [Parameter(Mandatory=$true)][string]$OwnerTitle,
    [Parameter(Mandatory=$true)][string]$OwnerPhone,
    [Parameter(Mandatory=$true)][string]$AssistantPhone,
    [string]$AssistantName = '제이',
    [string]$VoiceThreadId = '',
    [switch]$DedicatedPhone,
    [switch]$EnableAutoAnswer,
    [switch]$EnableSms,
    [switch]$EnableCallbackSms,
    [switch]$EnableOwnerSummarySms,
    [switch]$AllowPcTasks
)
$ErrorActionPreference = 'Stop'
$ProfilePath = [IO.Path]::GetFullPath($ProfilePath)
$root = Split-Path -Parent $ProfilePath
$repo = [IO.Path]::GetFullPath($PSScriptRoot)
if ($root -eq $repo -or $root.StartsWith($repo + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw '개인 프로필은 저장소 밖에 두세요.' }
if (-not (Test-Path -LiteralPath $ProfilePath)) { throw 'setup.ps1을 먼저 실행하세요.' }
$config = Get-Content -LiteralPath $ProfilePath -Raw | ConvertFrom-Json
$config.serial = $Serial; $config.expectedModel = $ExpectedModel
$config.ownerTitle = $OwnerTitle; $config.ownerPhone = $OwnerPhone; $config.assistantPhone = $AssistantPhone
$config.assistantName = $AssistantName; $config.voiceThreadId = $VoiceThreadId
$config.dedicatedDevice = [bool]$DedicatedPhone
$config.autoAnswer = [bool]$EnableAutoAnswer; $config.monitorSms = [bool]$EnableSms
$config.unansweredCallSms = [bool]$EnableCallbackSms; $config.allowPcTasks = [bool]$AllowPcTasks
$config.ownerInboundSummarySms.enabled = [bool]$EnableOwnerSummarySms
$config.ownerInboundSummarySms.effectiveAt = [DateTimeOffset]::UtcNow.ToString('o')
$config.authorizedCallers = if ($AllowPcTasks) { @(@{name=$OwnerTitle;title=$OwnerTitle;phone=$OwnerPhone;authority='owner'}) } else { @() }
$temporary = $ProfilePath + '.new'
$config | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $temporary -Encoding utf8
& (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') -X utf8 -c 'import pathlib,sys; sys.path.insert(0,sys.argv[1]); from settings import load_profile; load_profile(pathlib.Path(sys.argv[2])); print("프로필 형식 확인 완료")' $PSScriptRoot $temporary
if ($LASTEXITCODE) { throw '설정 확인 실패. 기존 프로필을 보존했습니다.' }
Copy-Item -LiteralPath $ProfilePath -Destination ($ProfilePath + '.' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.bak')
Move-Item -LiteralPath $temporary -Destination $ProfilePath -Force
[pscustomobject]@{configured=$true; profile=$ProfilePath; phone_changed=$false; started=$false} | ConvertTo-Json
