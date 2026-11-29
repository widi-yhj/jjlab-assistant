# 지정한 설정한 휴대폰의 상태·문자·전화 명령을 USB 연결로 실행한다.
[CmdletBinding()]
param(
    [ValidateSet('status','inbox','send-sms','message','dial','answer','hangup')]
    [string]$Action = 'status',
    [string]$ProfilePath = (Join-Path $env:USERPROFILE '.phone-assistant\profile.json'),
    [string]$To,
    [string]$Text,
    [string]$Since,
    [string]$Until,
    [ValidateRange(0,2147483647)][int]$Offset = 0,
    [string]$RequestId
)

function ConvertTo-PhoneNumber([string]$Number) {
    $normalized = $Number -replace '[ -]', ''
    if ($normalized -notmatch '^(0[0-9]{8,10}|\+[1-9][0-9]{7,14})$') {
        throw '전화번호 형식이 올바르지 않습니다.'
    }
    if ($normalized.StartsWith('0')) { return '+82' + $normalized.Substring(1) }
    return $normalized
}

function ConvertTo-InboxTime($Value) {
    $utc = if ($Value -is [DateTime]) { $Value.ToUniversalTime() } else { [DateTimeOffset]::Parse($Value).UtcDateTime }
    return [Uri]::EscapeDataString($utc.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'"))
}

function Invoke-PhoneAdb($Profile, [string[]]$AdbArguments) {
    $result = & adb -s $Profile.serial @AdbArguments 2>&1
    if ($LASTEXITCODE -ne 0) { throw "전용폰 ADB 명령 실패: $($result -join ' ')" }
    return ($result -join "`n").Trim()
}

function Assert-PhoneDevice($Profile) {
    if ($Profile.serial -notmatch '^[a-zA-Z0-9]+$') { throw 'USB 기기 식별자가 올바르지 않습니다.' }
    if ((Invoke-PhoneAdb $Profile @('get-state')) -ne 'device') { throw 'USB 전용폰이 연결되지 않았습니다.' }
    $model = Invoke-PhoneAdb $Profile @('shell','getprop','ro.product.model')
    if ($model -ne $Profile.expectedModel) { throw '대상 기기의 모델이 연결 프로필과 다릅니다.' }
}

function Connect-PhoneGateway($Profile) {
    $uri = [Uri]$Profile.apiBase
    if ($uri.Scheme -ne 'http' -or $uri.Host -ne '127.0.0.1' -or $uri.AbsolutePath -ne '/') {
        throw '문자 API 주소는 이 PC의 USB 전달 주소만 허용합니다.'
    }
    $mappings = & adb forward --list 2>&1
    if ($LASTEXITCODE -ne 0) { throw 'USB 포트 전달 목록을 읽지 못했습니다.' }
    $local = "tcp:$($uri.Port)"
    $matches = @($mappings | ForEach-Object {
        $parts = $_ -split '\s+'
        if ($parts.Count -eq 3 -and $parts[1] -eq $local) { ,$parts }
    })
    if ($matches.Count) {
        if ($matches.Count -ne 1 -or $matches[0][0] -ne $Profile.serial -or $matches[0][2] -ne 'tcp:8080') {
            throw '문자 API 포트를 다른 기기 또는 서비스가 사용 중입니다.'
        }
    } else {
        $null = Invoke-PhoneAdb $Profile @('forward','--no-rebind',$local,'tcp:8080')
    }
}

function Invoke-PhoneApi($Profile, [string]$Method, [string]$Path, $Body = $null) {
    if ($Path -notmatch '^/(health|device|inbox(?:\?.*)?|message(?:/[a-zA-Z0-9_-]+)?)$') {
        throw '지원하지 않는 문자 API 경로입니다.'
    }
    $arguments = @{
        Uri = $Profile.apiBase.TrimEnd('/') + $Path
        Method = $Method
        TimeoutSec = 15
        ErrorAction = 'Stop'
    }
    if ($Path -ne '/health') {
        $arguments.Credential = Import-Clixml -LiteralPath $Profile.credentialFile
        $arguments.Authentication = 'Basic'
        $arguments.AllowUnencryptedAuthentication = $true
    }
    if ($null -ne $Body) {
        $arguments.ContentType = 'application/json; charset=utf-8'
        $arguments.Body = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 8 -Compress))
    }
    Invoke-RestMethod @arguments
}

function Get-PhoneCallState($Profile) {
    $registry = Invoke-PhoneAdb $Profile @('shell','dumpsys','telephony.registry')
    $states = @([regex]::Matches($registry, '\bmCallState=(\d+)') | ForEach-Object { [int]$_.Groups[1].Value })
    if (-not $states.Count) { throw '통화 상태를 확인하지 못했습니다.' }
    if ($states -contains 1) { return 'ringing' }
    if ($states -contains 2) { return 'offhook' }
    if (@($states | Where-Object { $_ -ne 0 }).Count) { throw '알 수 없는 통화 상태입니다.' }
    return 'idle'
}

function Assert-StandaloneCallAllowed($Profile) {
    if ($Profile.PSObject.Properties['transcriptionPolicy'] -and $Profile.transcriptionPolicy.allAssistantCalls) {
        throw '전체 전사 정책이 켜져 있습니다. 전사 연결을 먼저 준비하는 음성 통화 도구를 사용하세요.'
    }
}

function Send-PhoneSms($Profile, [string]$Recipient, [string]$MessageText, [string]$Id) {
    $number = ConvertTo-PhoneNumber $Recipient
    if ([string]::IsNullOrWhiteSpace($MessageText) -or $MessageText.Length -gt 2000) { throw '문자는 1~2000자로 입력해 주세요.' }
    if ($Id -notmatch '^[a-zA-Z0-9_-]{1,64}$') { throw '발송 요청 식별자가 필요합니다.' }
    $existing = $null
    try { $existing = Invoke-PhoneApi $Profile 'GET' "/message/$Id" } catch {
        if (-not $_.Exception.Response -or [int]$_.Exception.Response.StatusCode -ne 404) { throw }
    }
    if ($null -ne $existing) { throw '이미 사용된 발송 식별자입니다. message 명령으로 기존 결과를 확인하세요.' }
    $body = @{id=$Id; textMessage=@{text=$MessageText}; phoneNumbers=@($number); simNumber=1; withDeliveryReport=$true}
    # 응답이 끊겨도 발송됐을 수 있으므로 POST를 자동 재시도하지 않는다.
    Invoke-PhoneApi $Profile 'POST' '/message' $body
}

if ($MyInvocation.InvocationName -ne '.') {
    $ErrorActionPreference = 'Stop'
    if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'PowerShell 7 이상이 필요합니다.' }
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $profile = Get-Content -LiteralPath $ProfilePath -Raw | ConvertFrom-Json
    Assert-PhoneDevice $profile
    switch ($Action) {
        'status' {
            Connect-PhoneGateway $profile
            $health = Invoke-PhoneApi $profile 'GET' '/health'
            [pscustomobject]@{
                serial=$profile.serial; model=$profile.expectedModel; gateway=$health.status; gatewayVersion=$health.version
                callState=(Get-PhoneCallState $profile)
                stayAwake=(Invoke-PhoneAdb $profile @('shell','settings','get','global','stay_on_while_plugged_in'))
                lockDisabled=(Invoke-PhoneAdb $profile @('shell','locksettings','get-disabled'))
            } | ConvertTo-Json
        }
        'inbox' {
            Connect-PhoneGateway $profile
            $from = ConvertTo-InboxTime $(if ($Since) { $Since } else { $profile.inboxSince })
            $query = "/inbox?from=$from&limit=100&offset=$Offset&includeAttachments=false"
            if ($Until) { $query += '&to=' + (ConvertTo-InboxTime $Until) }
            ConvertTo-Json -InputObject (Invoke-PhoneApi $profile 'GET' $query) -Depth 8
        }
        'send-sms' {
            Connect-PhoneGateway $profile
            Send-PhoneSms $profile $To $Text $RequestId | ConvertTo-Json -Depth 8
        }
        'message' {
            if ($RequestId -notmatch '^[a-zA-Z0-9_-]{1,64}$') { throw '조회할 발송 식별자가 필요합니다.' }
            Connect-PhoneGateway $profile
            Invoke-PhoneApi $profile 'GET' "/message/$RequestId" | ConvertTo-Json -Depth 8
        }
        'dial' {
            Assert-StandaloneCallAllowed $profile
            $number = ConvertTo-PhoneNumber $To
            if ((Get-PhoneCallState $profile) -ne 'idle') { throw '이미 진행 중인 통화가 있습니다.' }
            $null = Invoke-PhoneAdb $profile @('shell','am','start','-a','android.intent.action.CALL','-d',"tel:$number")
            @{state='dial_requested'; note='통화 연결·상대 수신·음성 전달 완료를 뜻하지 않습니다.'} | ConvertTo-Json
        }
        'answer' {
            Assert-StandaloneCallAllowed $profile
            if ((Get-PhoneCallState $profile) -ne 'ringing') { throw '수신 중인 전화가 없습니다.' }
            $null = Invoke-PhoneAdb $profile @('shell','input','keyevent','KEYCODE_CALL')
            @{state='answer_requested'} | ConvertTo-Json
        }
        'hangup' {
            if ((Get-PhoneCallState $profile) -ne 'idle') {
                $null = Invoke-PhoneAdb $profile @('shell','input','keyevent','KEYCODE_ENDCALL')
            }
            @{state=(Get-PhoneCallState $profile)} | ConvertTo-Json
        }
    }
}
