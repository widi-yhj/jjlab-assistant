# 실제 전화·문자를 보내지 않고 대상 검증과 중복 발송 방지를 시험한다.
. "$PSScriptRoot\phone.ps1"

Describe '전화번호 검증' {
    It '국내 번호를 국제 형식으로 바꾼다' {
        ConvertTo-PhoneNumber '010-1234-5678' | Should Be '+821012345678'
    }
    It '국제 번호를 보존한다' {
        ConvertTo-PhoneNumber '+821012345678' | Should Be '+821012345678'
    }
    It '단축번호와 셸 문법을 거부한다' {
        foreach ($value in @('112','*123#','01012345678;reboot','tel:01012345678','')) {
            { ConvertTo-PhoneNumber $value } | Should Throw '전화번호 형식이 올바르지 않습니다.'
        }
    }
}

Describe '문자 조회 시각' {
    It '문자열과 JSON 날짜 객체를 같은 UTC 값으로 보낸다' {
        $value = '2026-11-25T12:00:00Z'
        ConvertTo-InboxTime $value | Should Be '2026-11-25T12%3A00%3A00Z'
        ConvertTo-InboxTime ([DateTimeOffset]::Parse($value).UtcDateTime) | Should Be '2026-11-25T12%3A00%3A00Z'
        ConvertTo-InboxTime '2026-11-25T21:00:00+09:00' | Should Be '2026-11-25T12%3A00%3A00Z'
    }
}

Describe '대상 기기 보호' {
    $profile = [pscustomobject]@{serial='test123';expectedModel='redmi-model'}
    Mock Invoke-PhoneAdb { if ($AdbArguments[0] -eq 'get-state') { 'device' } else { 'another-phone' } }
    It '모델이 다른 폰을 거부한다' { { Assert-PhoneDevice $profile } | Should Throw '대상 기기의 모델이 연결 프로필과 다릅니다.' }
    It '무선 주소를 USB 기기 식별자로 오인하지 않는다' {
        { Assert-PhoneDevice ([pscustomobject]@{serial='127.0.0.1:5555';expectedModel='redmi-model'}) } | Should Throw 'USB 기기 식별자가 올바르지 않습니다.'
    }
}

Describe '통화 상태 보호' {
    It '전체 전사 정책에서는 음성 연결 없는 단독 발신과 수신을 막는다' {
        { Assert-StandaloneCallAllowed ([pscustomobject]@{transcriptionPolicy=@{allAssistantCalls=$true}}) } | Should Throw '전체 전사 정책이 켜져 있습니다.'
        { Assert-StandaloneCallAllowed ([pscustomobject]@{}) } | Should Not Throw
    }
    It '알 수 없는 상태를 대기 상태로 처리하지 않는다' {
        Mock Invoke-PhoneAdb { 'Permission denied' }
        { Get-PhoneCallState @{} } | Should Throw '통화 상태를 확인하지 못했습니다.'
    }
    It '전화가 울리는 상태를 구분한다' {
        Mock Invoke-PhoneAdb { "mCallState=1`nmCallState=0" }
        Get-PhoneCallState @{} | Should Be 'ringing'
    }
}

Describe '문자 중복 방지' {
    It '이미 접수된 요청을 다시 발송하지 않는다' {
        Mock Invoke-PhoneApi { @{id='known';state='Sent'} }
        { Send-PhoneSms @{} '01012345678' '시험' 'known' } | Should Throw '이미 사용된 발송 식별자입니다.'
        Assert-MockCalled Invoke-PhoneApi -Times 0 -Scope It -ParameterFilter { $Method -eq 'POST' }
    }
    It '조회가 실패하면 새 발송을 시도하지 않는다' {
        Mock Invoke-PhoneApi { throw '연결 끊김' }
        { Send-PhoneSms @{} '01012345678' '시험' 'new' } | Should Throw '연결 끊김'
        Assert-MockCalled Invoke-PhoneApi -Times 0 -Scope It -ParameterFilter { $Method -eq 'POST' }
    }
    It '발송 식별자와 본문을 먼저 검사한다' {
        Mock Invoke-PhoneApi { throw '호출되면 안 됨' }
        { Send-PhoneSms @{} '01012345678' '' 'new' } | Should Throw '문자는 1~2000자로 입력해 주세요.'
        { Send-PhoneSms @{} '01012345678' '시험' '../settings' } | Should Throw '발송 요청 식별자가 필요합니다.'
        Assert-MockCalled Invoke-PhoneApi -Times 0 -Scope It
    }
}
