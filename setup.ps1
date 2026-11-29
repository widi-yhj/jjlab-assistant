# 휴대폰에 연결하거나 발신하지 않고 Python 환경과 개인 설정 초안을 만든다.
[CmdletBinding()]
param(
    [string]$DataDir = (Join-Path $env:USERPROFILE '.phone-assistant'),
    [string]$Python = 'python',
    [switch]$Build,
    [string]$JavaHome = $env:JAVA_HOME,
    [string]$Sdk = $env:ANDROID_HOME
)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'PowerShell 7에서 실행하세요.' }
$DataDir = [IO.Path]::GetFullPath($DataDir)
$repo = [IO.Path]::GetFullPath($PSScriptRoot)
if ($DataDir -eq $repo -or $DataDir.StartsWith($repo + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw '개인 보관소는 Git 저장소 밖을 선택하세요.'
}
& $Python -c 'import sys; assert sys.version_info[:2] == (3, 12), "Python 3.12가 필요합니다."'
if ($LASTEXITCODE) { throw 'Python 3.12 실행 경로를 -Python으로 지정하세요.' }
$venv = Join-Path $PSScriptRoot '.venv'
if (-not (Test-Path -LiteralPath (Join-Path $venv 'Scripts\python.exe'))) {
    & $Python -m venv $venv
    if ($LASTEXITCODE) { throw '가상환경 생성 실패' }
}
$runtime = Join-Path $venv 'Scripts\python.exe'
& $runtime -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements-voice.txt')
if ($LASTEXITCODE) { throw 'Python 의존성 설치 실패' }
& $runtime -m pip check
if ($LASTEXITCODE) { throw 'Python 의존성 검증 실패' }
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$profilePath = Join-Path $DataDir 'profile.json'
if (-not (Test-Path -LiteralPath $profilePath)) {
    $config = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'profile.example.json') -Raw | ConvertFrom-Json
    $config.credentialFile = Join-Path $DataDir 'sms-gateway.clixml'
    $config.reportDirectory = Join-Path $DataDir 'reports'
    $config.inboxSince = [DateTimeOffset]::UtcNow.ToString('o')
    $config.ownerInboundSummarySms.effectiveAt = $config.inboxSince
    $config | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $profilePath -Encoding utf8
}
if (-not (Test-Path -LiteralPath (Join-Path $DataDir 'contacts.json'))) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'contacts.example.json') -Destination (Join-Path $DataDir 'contacts.json')
}
if ($Build) {
    & (Join-Path $PSScriptRoot 'build.ps1') -JavaHome $JavaHome -Sdk $Sdk -DataDir $DataDir
}
[pscustomobject]@{prepared=$true; profile=$profilePath; python=$runtime; phone_changed=$false; started=$false} | ConvertTo-Json
