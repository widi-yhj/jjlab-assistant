# 실제 전화 프로그램을 실행하지 않고 중복 시작과 앱 경로 변경을 검증한다.
Describe '전화 대기 시작' {
    function adb.exe { throw '모의 기기 명령만 허용합니다.' }
    It '숨김 실행기는 필수 인자가 없으면 아무 프로그램도 시작하지 않는다' {
        $script = Join-Path $PSScriptRoot 'start-phone-hidden.vbs'
        $process = Microsoft.PowerShell.Management\Start-Process -FilePath "$env:WINDIR\System32\wscript.exe" `
            -ArgumentList ('//B //NoLogo "{0}"' -f $script) -WindowStyle Hidden -Wait -PassThru
        $process.ExitCode | Should Be 2
    }
    $profile = Join-Path $TestDrive 'profile.json'
    $state = Join-Path $TestDrive 'service-state.json'
    $ownedCommand = 'python "' + (Join-Path $PSScriptRoot 'phone_service.py') + '" --profile "' + $profile + '" listen'
    '{"pid":123}' | Set-Content -LiteralPath $state
    Mock Start-Process {}
    Mock adb.exe { $global:LASTEXITCODE = 0 }
    Mock Get-CimInstance { $null }
    Mock Test-Path { $true }
    It '기존 대기 프로세스가 있으면 새로 시작하지 않는다' {
        Mock Get-CimInstance { [pscustomobject]@{CommandLine=$ownedCommand} }
        & "$PSScriptRoot\start-phone.ps1" -Python 'python.exe' -Codex 'codex.exe' -ProfilePath $profile
        Assert-MockCalled Start-Process -Times 0 -Scope It
    }
    It '상태 파일만 남고 프로세스가 없으면 숨김 실행한다' {
        Mock Get-CimInstance { $null }
        & "$PSScriptRoot\start-phone.ps1" -Python 'python.exe' -Codex 'codex.exe' -ProfilePath $profile
        Assert-MockCalled Start-Process -Times 1 -Scope It -ParameterFilter { $WindowStyle -eq 'Hidden' }
    }
    It '등록한 앱 경로가 없어지면 현재 설치본을 사용한다' {
        Mock Get-CimInstance { $null }
        Mock Test-Path { $false } -ParameterFilter { $LiteralPath -eq 'old-codex.exe' }
        Mock Get-ChildItem { [pscustomobject]@{FullName='current-codex.exe';LastWriteTimeUtc=[datetime]::UtcNow} }
        & "$PSScriptRoot\start-phone.ps1" -Python 'python.exe' -Codex 'old-codex.exe' -ProfilePath $profile
        Assert-MockCalled Start-Process -Times 1 -Scope It -ParameterFilter { $ArgumentList -like '*current-codex.exe*' }
    }
    It '통화 중에는 문자 앱 화면을 건드리지 않는다' {
        '{"pid":123,"voice":"bridged","sms":"unavailable"}' | Set-Content -LiteralPath $state
        Mock Get-CimInstance { [pscustomobject]@{CommandLine=$ownedCommand} }
        & "$PSScriptRoot\start-phone.ps1" -Python 'python.exe' -Codex 'codex.exe' -ProfilePath $profile
        Assert-MockCalled adb.exe -Times 0 -Scope It
        Assert-MockCalled Start-Process -Times 0 -Scope It
    }
    It '대기 중 문자 연결이 끊기면 기존 문자 앱을 연다' {
        '{"pid":123,"voice":"waiting","sms":"unavailable"}' | Set-Content -LiteralPath $state
        '{"serial":"test123","monitorSms":true}' | Set-Content -LiteralPath $profile
        Mock Get-CimInstance { [pscustomobject]@{CommandLine=$ownedCommand} }
        & "$PSScriptRoot\start-phone.ps1" -Python 'python.exe' -Codex 'codex.exe' -ProfilePath $profile
        Assert-MockCalled adb.exe -Times 1 -Scope It
        Assert-MockCalled Start-Process -Times 0 -Scope It
    }
}
