[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$JavaHome,
    [Parameter(Mandatory=$true)][string]$Sdk,
    [string]$DataDir = (Join-Path $env:USERPROFILE '.phone-assistant')
)
$ErrorActionPreference = 'Stop'
$DataDir = [IO.Path]::GetFullPath($DataDir)
$repo = [IO.Path]::GetFullPath($PSScriptRoot)
if ($DataDir -eq $repo -or $DataDir.StartsWith($repo + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw '서명키를 보관할 개인 폴더는 Git 저장소 밖을 선택하세요.'
}
$android = Join-Path $Sdk 'platforms\android-35\android.jar'
$tools = Join-Path $Sdk 'build-tools\35.0.0'
foreach ($path in @((Join-Path $JavaHome 'bin\javac.exe'), $android, (Join-Path $tools 'd8.bat'))) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "빌드 도구가 없습니다: $path" }
}
$output = Join-Path $PSScriptRoot 'build'
$classes = Join-Path $output 'classes'
$dex = Join-Path $output 'dex'
New-Item -ItemType Directory -Force -Path $classes,$dex,$DataDir | Out-Null
$env:JAVA_HOME = $JavaHome
$env:PATH = (Join-Path $JavaHome 'bin') + ';' + $env:PATH
& (Join-Path $JavaHome 'bin\javac.exe') -encoding UTF-8 -source 11 -target 11 -cp $android -d $classes (Join-Path $PSScriptRoot 'PhoneAudio.java') (Join-Path $PSScriptRoot 'ContactsBridge.java')
if ($LASTEXITCODE) { throw '전화·연락처 Java 빌드 실패' }
$inputs = @(Get-ChildItem -LiteralPath $classes -Filter '*.class' -Recurse | ForEach-Object FullName)
& (Join-Path $tools 'd8.bat') --min-api 30 --lib $android --output $dex @inputs
if ($LASTEXITCODE) { throw '전화·연락처 DEX 빌드 실패' }
& (Join-Path $JavaHome 'bin\jar.exe') cf (Join-Path $output 'phone-assistant-audio.jar') -C $dex classes.dex
if ($LASTEXITCODE) { throw '전화 JAR 생성 실패' }
& (Join-Path $PSScriptRoot 'caller\build.ps1') -JavaHome $JavaHome -Sdk $Sdk -Output (Join-Path $output 'caller') -KeyStore (Join-Path $DataDir 'local-signing.jks')
Get-FileHash -LiteralPath (Join-Path $output 'phone-assistant-audio.jar')
