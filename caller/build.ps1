[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$JavaHome,
    [Parameter(Mandatory=$true)][string]$Sdk,
    [Parameter(Mandatory=$true)][string]$Output,
    [Parameter(Mandatory=$true)][string]$KeyStore
)
$ErrorActionPreference='Stop'
$KeyStore = [IO.Path]::GetFullPath($KeyStore)
$repo = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if ($KeyStore.StartsWith($repo + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw '서명키는 Git 저장소 밖에 보관하세요.'
}
$env:JAVA_HOME=$JavaHome
$env:PATH=(Join-Path $JavaHome 'bin')+';'+$env:PATH
$buildTools=Join-Path $Sdk 'build-tools\35.0.0'
$android=Join-Path $Sdk 'platforms\android-35\android.jar'
$null=New-Item -ItemType Directory -Force -Path $Output,(Join-Path $Output 'classes'),(Join-Path $Output 'dex')
& (Join-Path $JavaHome 'bin\javac.exe') -encoding UTF-8 -source 11 -target 11 -cp $android -d (Join-Path $Output 'classes') (Join-Path $PSScriptRoot 'CallState.java')
if ($LASTEXITCODE) { throw '수신번호 앱 Java 빌드 실패' }
$classes=@(Get-ChildItem (Join-Path $Output 'classes') -Recurse -Filter '*.class' | ForEach-Object FullName)
& (Join-Path $buildTools 'd8.bat') --min-api 30 --lib $android --output (Join-Path $Output 'dex') @classes
if ($LASTEXITCODE) { throw '수신번호 앱 dex 빌드 실패' }
& (Join-Path $buildTools 'aapt2.exe') link -o (Join-Path $Output 'unsigned.apk') --manifest (Join-Path $PSScriptRoot 'AndroidManifest.xml') -I $android
if ($LASTEXITCODE) { throw '수신번호 앱 패키징 실패' }
& (Join-Path $JavaHome 'bin\jar.exe') uf (Join-Path $Output 'unsigned.apk') -C (Join-Path $Output 'dex') classes.dex
if ($LASTEXITCODE) { throw '수신번호 앱 dex 추가 실패' }
& (Join-Path $buildTools 'zipalign.exe') -f 4 (Join-Path $Output 'unsigned.apk') (Join-Path $Output 'aligned.apk')
if ($LASTEXITCODE) { throw '수신번호 앱 정렬 실패' }
$passwordFile = $KeyStore + '.password.clixml'
if (Test-Path -LiteralPath $KeyStore) {
    if (-not (Test-Path -LiteralPath $passwordFile)) { throw '기존 서명키의 로컬 암호 파일이 없습니다. 키를 덮어쓰지 않습니다.' }
    $password = Import-Clixml -LiteralPath $passwordFile
} else {
    if (Test-Path -LiteralPath $passwordFile) { throw '암호 파일만 남아 있습니다. 기존 설치 상태를 확인하세요.' }
    $random = [Security.Cryptography.RandomNumberGenerator]::GetBytes(32)
    $password = ConvertTo-SecureString ([Convert]::ToBase64String($random)) -AsPlainText -Force
    $password | Export-Clixml -LiteralPath $passwordFile
}
$oldPassword = $env:PHONE_ASSISTANT_KEYSTORE_PASSWORD
try {
    $env:PHONE_ASSISTANT_KEYSTORE_PASSWORD = [Net.NetworkCredential]::new('', $password).Password
    if (-not (Test-Path -LiteralPath $KeyStore)) {
        & (Join-Path $JavaHome 'bin\keytool.exe') -genkeypair -keystore $KeyStore -storepass:env PHONE_ASSISTANT_KEYSTORE_PASSWORD -keypass:env PHONE_ASSISTANT_KEYSTORE_PASSWORD -alias phoneassistant -dname 'CN=JJLAB Assistant Local' -keyalg RSA -keysize 2048 -validity 10000
        if ($LASTEXITCODE) { throw '로컬 서명키 생성 실패' }
    }
    & (Join-Path $buildTools 'apksigner.bat') sign --ks $KeyStore --ks-key-alias phoneassistant --ks-pass env:PHONE_ASSISTANT_KEYSTORE_PASSWORD --out (Join-Path $Output 'phone-caller.apk') (Join-Path $Output 'aligned.apk')
    if ($LASTEXITCODE) { throw '수신번호 앱 서명 실패' }
} finally {
    $env:PHONE_ASSISTANT_KEYSTORE_PASSWORD = $oldPassword
}
& (Join-Path $buildTools 'apksigner.bat') verify (Join-Path $Output 'phone-caller.apk')
if ($LASTEXITCODE) { throw '수신번호 앱 서명 검증 실패' }
Get-FileHash (Join-Path $Output 'phone-caller.apk')
