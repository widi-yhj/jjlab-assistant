# 이 명령을 실행하면 선택한 본인 휴대폰에 보조 앱과 오디오 코드를 설치한다.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ProfilePath,
    [switch]$ImportContacts,
    [switch]$SaveSmsCredential
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'phone.ps1') -ProfilePath $ProfilePath
$config = Get-Content -LiteralPath $ProfilePath -Raw | ConvertFrom-Json
Assert-PhoneDevice $config
$sdk = [int](Invoke-PhoneAdb $config @('shell','getprop','ro.build.version.sdk'))
if ($sdk -notin @(30,35)) { throw '오디오 연결은 Android 11·15만 지원합니다. 다른 버전을 지원한다고 가정하지 마세요.' }
if ((Get-PhoneCallState $config) -ne 'idle') { throw '통화 중에는 설치하지 않습니다.' }
$apk = Join-Path $PSScriptRoot 'build\caller\phone-caller.apk'
$jar = Join-Path $PSScriptRoot 'build\phone-assistant-audio.jar'
foreach ($path in @($apk,$jar)) { if (-not (Test-Path -LiteralPath $path)) { throw '먼저 build.ps1을 실행하세요.' } }
Invoke-PhoneAdb $config @('install','-r',$apk) | Out-Null
Invoke-PhoneAdb $config @('push',$jar,'/data/local/tmp/phone-assistant-audio.jar') | Out-Null
foreach ($permission in @('READ_PHONE_STATE','READ_CALL_LOG')) {
    Invoke-PhoneAdb $config @('shell','pm','grant','io.github.phoneassistant.caller',("android.permission."+$permission)) | Out-Null
}
Invoke-PhoneAdb $config @('shell','am','start','-n','io.github.phoneassistant.caller/.CallState$Activate') | Out-Null
$dedicated = if ($config.dedicatedDevice -eq $true) { 'true' } else { 'false' }
Invoke-PhoneAdb $config @('shell','content','call','--uri','content://io.github.phoneassistant.caller','--method','dedicated','--arg',$dedicated) | Out-Null
if ($SaveSmsCredential) {
    $credential = Get-Credential -Message 'SMSGate Local Server 화면의 계정과 비밀번호를 입력하세요. 채팅에는 적지 마세요.'
    $credential | Export-Clixml -LiteralPath $config.credentialFile
}
if ($ImportContacts) {
    $root = Split-Path -Parent $ProfilePath
    $raw = Join-Path $root ('contacts-raw-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json')
    $data = Invoke-PhoneAdb $config @('shell','CLASSPATH=/data/local/tmp/phone-assistant-audio.jar','app_process','/','ContactsBridge','export')
    $null = $data | ConvertFrom-Json
    [IO.File]::WriteAllText($raw,$data,[Text.UTF8Encoding]::new($false))
    $index = Join-Path $root ('contacts-index-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json')
    & (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') (Join-Path $PSScriptRoot 'contacts.py') index $raw $index
    if ($LASTEXITCODE) { throw '연락처 색인 생성 실패' }
    $existing = Join-Path $root 'contacts.json'
    if (Test-Path -LiteralPath $existing) { Copy-Item -LiteralPath $existing -Destination ($existing + '.' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.bak') }
    Copy-Item -LiteralPath $index -Destination $existing
}
[pscustomobject]@{installed=$true; dedicated_microphone_mute=($dedicated -eq 'true'); contacts_imported=[bool]$ImportContacts; calls_sent=0} | ConvertTo-Json
