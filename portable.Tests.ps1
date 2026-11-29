# 합성 기기와 모의 Windows 명령만 사용한다.
. "$PSScriptRoot\task-name.ps1"
Describe '설치별 작업과 안전한 중지' {
    function adb {
        $global:LASTEXITCODE = 0
        if ($args -contains 'get-state') { return 'device' }
        if ($args -contains 'getprop') { return 'TESTMODEL' }
        if ($args -contains 'dumpsys') { return 'mCallState=0' }
        throw '허용하지 않은 합성 기기 명령'
    }
    $profile = [IO.Path]::GetFullPath((Join-Path $TestDrive 'profile.json'))
    $state = Join-Path $TestDrive 'service-state.json'
    '{"serial":"TEST123","expectedModel":"TESTMODEL"}' | Set-Content -LiteralPath $profile
    $owned = 'python "' + (Join-Path $PSScriptRoot 'phone_service.py') + '" --profile "' + $profile + '" listen'
    Mock Get-ScheduledTask { $null }
    Mock Get-CimInstance { [pscustomobject]@{ProcessId=987654321;CommandLine=$owned} }
    Mock Get-Process { $null }
    Mock Stop-Process {}
    It '프로필 경로마다 다른 예약 작업을 사용한다' {
        (Get-PhoneTaskName $profile) | Should Be (Get-PhoneTaskName $profile.ToUpperInvariant())
        (Get-PhoneTaskName $profile) | Should Not Be (Get-PhoneTaskName ($profile + '.other'))
    }
    It '대기 중인 자기 프로세스만 종료한다' {
        '{"pid":987654321,"voice":"waiting","finishing_calls":0}' | Set-Content -LiteralPath $state
        & "$PSScriptRoot\stop-phone.ps1" -ProfilePath $profile | Out-Null
        Assert-MockCalled Stop-Process -Times 1 -Scope It -ParameterFilter { $Id -eq 987654321 }
    }
    It '통화 준비 중이면 종료하지 않는다' {
        '{"pid":987654321,"voice":"preparing","finishing_calls":0}' | Set-Content -LiteralPath $state
        { & "$PSScriptRoot\stop-phone.ps1" -ProfilePath $profile } | Should Throw '통화 준비 또는 종료 정리 중입니다.'
        Assert-MockCalled Stop-Process -Times 0 -Scope It
    }
    It '같은 PID를 다른 프로세스가 사용하면 종료하지 않는다' {
        '{"pid":987654321,"voice":"waiting","finishing_calls":0}' | Set-Content -LiteralPath $state
        Mock Get-CimInstance { [pscustomobject]@{ProcessId=987654321;CommandLine='different-app.exe'} }
        { & "$PSScriptRoot\stop-phone.ps1" -ProfilePath $profile } | Should Throw '프로세스 소유 대조 실패.'
        Assert-MockCalled Stop-Process -Times 0 -Scope It
    }
}
