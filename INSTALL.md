# JJLAB Assistant 설치 안내

Claude·Codex와 직접 설치하는 사람 모두를 위한 절차입니다. 이 문서의 명령은 저장소 폴더에서 PowerShell 7로 실행합니다. `<...>`는 설치할 사람의 실제 값으로 바꾸며 그대로 실행하지 않습니다. API 키나 원 개발자의 파일을 전달받을 필요는 없습니다.

## 1. 먼저 환경과 기능을 정합니다

Windows PC와 USB 휴대폰을 확인합니다. 현재 오디오 연결 대상은 Android 11·15입니다. 제조사와 펌웨어가 다르면 통화 오디오가 거절될 수 있습니다. iPhone이나 다른 OS에서 같은 방식으로 된다고 안내하지 않습니다.

다음 중 확인되지 않은 값만 한 번에 묻습니다.

- 본인 호칭, 비서 이름, 본인 번호, 비서가 쓸 휴대폰 번호
- 개인폰인지 AI 전용폰인지
- 자동 수신과 문자 수신 보고를 켤지
- 부재중 회신 요청 문자와 본인 요약 문자를 켤지
- 보고받을 **본인 Codex 앱 대화**
- 등록 번호의 PC 업무 실행을 켤지

전용폰 상시 음소거를 켜면 평소 물리 마이크도 꺼집니다. 개인폰에서는 끄고 AI 통화가 끝난 뒤 이전 마이크 상태로 복구되는지 확인합니다. AI 오디오 브리지가 연결된 동안에는 물리 마이크를 음소거합니다. `mutePhoneMicrophone`은 발신 연결 직후의 선행 음소거 설정이며 `false`가 AI 통화 중 마이크 사용을 보장하는 값은 아닙니다.

PC 업무 실행은 `allowPcTasks=false`가 기본입니다. 켜면 등록 번호에 강한 PC 도구 권한을 부여합니다. 발신번호는 위조될 수 있으므로 본인 인증으로 취급하지 않습니다. 제3자 통화에는 이 권한을 주지 않습니다.

## 2. 공식 도구를 준비합니다

기존 설치를 먼저 확인하고 없는 도구만 공식 배포처에서 준비합니다. 설치 조건·로그인·권한이 필요한 단계는 해당 사용자의 환경에서 처리합니다.

| 도구 | 공식 배포처 |
|---|---|
| Git | https://git-scm.com/downloads/win |
| Python 3.12 | https://www.python.org/downloads/windows/ |
| PowerShell 7 | https://learn.microsoft.com/powershell/scripting/install/install-powershell-on-windows |
| Node.js | https://nodejs.org/ |
| Android Platform Tools | https://developer.android.com/tools/releases/platform-tools |
| JDK 17 | https://learn.microsoft.com/java/openjdk/download |
| Android SDK 명령 도구 | https://developer.android.com/studio |
| SDK 관리 방법 | https://developer.android.com/tools/sdkmanager |
| Codex와 app-server | https://developers.openai.com/codex/app-server |
| SMSGate | https://github.com/capcom6/android-sms-gateway |

SDK에는 `platforms;android-35`, `build-tools;35.0.0`, `platform-tools`가 필요합니다. SDK 라이선스와 설치 경로를 확인합니다. 기존 Android 개발 환경을 지우거나 전역 경로를 임의로 바꾸지 않습니다.

Codex에 본인 계정으로 로그인합니다. Claude가 설치를 도와도 음성 연결에는 Codex가 필요합니다. 비밀번호·확인 코드·API 키를 채팅에 붙이지 않습니다. 실시간 음성 권한이 없는 계정을 유료 API나 다른 계정으로 몰래 대체하지 않습니다.

## 3. 소스와 개인 보관소를 준비합니다

```powershell
git clone https://github.com/widi-yhj/jjlab-assistant.git
cd jjlab-assistant
pwsh -NoProfile -File .\setup.ps1
```

`setup.ps1`은 `.venv`에 고정된 Python 패키지를 설치하고 사용자 홈의 `.phone-assistant`에 빈 프로필과 연락처 목록을 만듭니다. 기존 파일은 보존합니다. 별도 경로가 필요하면 `-DataDir '<저장소 밖 개인 폴더>'`, Python 경로가 여러 개라면 `-Python '<Python 3.12 실행 파일>'`을 지정합니다. `py -3.12 -c "import sys; print(sys.executable)"`로 설치된 Python 3.12의 경로를 찾을 수 있습니다.

이후 예시에서는 다음 변수를 사용합니다. 다른 개인 경로를 골랐다면 같은 값으로 바꿉니다.

```powershell
$privateDir = Join-Path $env:USERPROFILE '.phone-assistant'
$phoneProfile = Join-Path $privateDir 'profile.json'
$phonePython = Join-Path $PWD '.venv\Scripts\python.exe'
```

## 4. 휴대폰과 보고 대화를 선택합니다

본인 휴대폰에서 개발자 옵션과 USB 디버깅을 켜고 USB로 연결합니다. 휴대폰에 나타난 해당 PC의 연결 승인을 완료합니다. 기기를 루팅하거나 보안 검사를 해제하지 않습니다.

```powershell
adb devices -l
adb -s <선택한 USB 식별자> shell getprop ro.product.model
adb -s <선택한 USB 식별자> shell getprop ro.build.version.sdk
```

기기가 여러 대면 하나를 명시적으로 선택합니다. USB 식별자와 모델은 개인 설정에만 저장합니다. 무선 ADB 주소를 이 코드의 USB 식별자로 바꿔 넣지 않습니다.

보고 대화는 본인 Codex 앱에서 선택하거나 사용자가 요청한 새 대화로 만듭니다. 앱의 지원 도구로 실제 대화 ID를 확인합니다. 예시 ID, 다른 사람의 대화 ID, 일반 이름을 넣지 않습니다. 자동 보고 도구가 설치되어 있지 않거나 현재 앱과 맞지 않으면 로컬 기록은 남지만 자동 보고는 대기합니다.

```powershell
pwsh -NoProfile -File .\configure.ps1 -ProfilePath $phoneProfile `
  -Serial '<USB 식별자>' -ExpectedModel '<실제 모델>' `
  -OwnerTitle '<본인 호칭>' -OwnerPhone '<본인 번호>' -AssistantPhone '<비서폰 번호>' `
  -AssistantName '제이' -VoiceThreadId '<본인 보고 대화 ID>'
```

선택한 기능의 스위치만 같은 명령에 추가합니다.

| 스위치 | 켜는 기능 |
|---|---|
| `-DedicatedPhone` | 휴대폰 배포 시 전용폰 상시 음소거 적용 |
| `-EnableAutoAnswer` | 서비스 시작 후 자동 수신 |
| `-EnableSms` | 새 수신 문자 보고 |
| `-EnableCallbackSms` | 연결되지 않은 발신의 회신 요청 문자 |
| `-EnableOwnerSummarySms` | 외부 연락·전달 답변·문자 업무 결과를 본인 번호로 요약 전송 |
| `-AllowPcTasks` | 등록 본인 번호의 PC 업무 실행 |

본인 요약 문자의 받는 번호와 비서폰 번호는 달라야 합니다. 자기 번호로 보내는 순환 발송을 만들지 않습니다. 이 기능에는 보고 대화가 필요하며 켠 시각 이전 연락을 일괄 전송하지 않습니다.

설정 명령을 다시 실행하면 생략한 스위치는 꺼집니다. 기존 프로필은 날짜가 붙은 `.bak`로 보존합니다. 추가 등록 사용자·목소리·모델은 개인 `profile.json`에서 설정합니다. 모델 설정에는 모델 이름과 추론 수준만 넣습니다. v0.1.0의 설정 명령으로 만든 `authorizedCallers`가 객체 또는 `null`이면 최신 `configure.ps1`에 사용할 스위치를 모두 지정해 다시 설정합니다. 올바른 형식은 사용자 객체를 담은 배열이며 PC 업무를 끄면 빈 배열입니다.

## 5. 보조 앱을 빌드하고 선택한 폰에 설치합니다

```powershell
pwsh -NoProfile -File .\build.ps1 `
  -JavaHome '<JDK 17 폴더>' -Sdk '<Android SDK 폴더>' -DataDir $privateDir
pwsh -NoProfile -File .\device.ps1 -ProfilePath $phoneProfile
```

APK와 오디오 JAR는 `build` 폴더에 생성됩니다. 앱 서명키와 무작위 서명 암호는 개인 보관소에만 만들며 암호는 Windows 사용자 암호화 파일에 보관합니다. 공개된 공용 서명키를 쓰지 않습니다. 다른 Windows 사용자에게 파일만 복사하면 암호를 해독하지 못할 수 있으므로 같은 PC·사용자에서 업데이트합니다.

`device.ps1`은 선택한 기기의 모델과 통화 대기 상태를 확인하고 보조 앱·오디오 코드를 설치합니다. 통화 상태·수신번호 권한을 부여하며 선택한 전용폰 음소거 설정을 적용합니다. 전화는 걸지 않습니다. 플랫폼이 권한을 거절하면 거절 상태와 해당 사용자 단계를 알립니다.

연락처를 읽어 검색에 쓰려면 본인 휴대폰에 대해 다음을 실행합니다. 기존 개인 연락처 색인은 백업하고 새 색인을 만듭니다.

```powershell
pwsh -NoProfile -File .\device.ps1 -ProfilePath $phoneProfile -ImportContacts
```

## 6. SMSGate와 문자 자격 증명을 준비합니다

문자 수신·콜백 문자·본인 요약 문자를 모두 껐다면 이 단계는 건너뛰어도 됩니다. 문자 수신을 꺼도 미접수 통화 보고는 Codex 앱이 다시 열리면 전달합니다. 이미 접수했거나 접수 여부가 불명확한 보고는 자동 재전송하지 않습니다.

[공식 SMSGate 릴리스](https://github.com/capcom6/android-sms-gateway/releases)에서 일반 `app-release.apk`를 선택합니다. `app-insecure.apk`는 사용하지 않습니다. 원형 문자 연동의 기준 버전은 [v1.79.1](https://github.com/capcom6/android-sms-gateway/releases/tag/v1.79.1)입니다. 다른 버전에서는 `/health`, `/inbox`, `/message` 응답을 먼저 확인하고 호환된다고 가정하지 않습니다.

[Local Server 안내](https://docs.sms-gate.app/getting-started/local-server/)에 따라 기기에서 서버와 필요한 SMS 권한을 설정합니다. 이 프로젝트는 USB로 PC의 `127.0.0.1`에 전달하며 서버를 인터넷에 공개하지 않습니다. 과거 문자 전체를 가져오는 기능은 기본 설치에 포함하지 않습니다.

```powershell
pwsh -NoProfile -File .\device.ps1 -ProfilePath $phoneProfile -SaveSmsCredential
pwsh -NoProfile -File .\phone.ps1 -ProfilePath $phoneProfile -Action status
```

자격 증명은 로컬 입력창에만 입력합니다. `sms-gateway.clixml`은 해당 Windows 사용자로 암호화됩니다. 파일 본문을 출력하거나 Git에 추가하지 않습니다.

## 7. 통화 없이 설치 상태를 확인합니다

Codex의 **네이티브 CLI `codex.exe`** 경로를 `$codexExe`에 저장합니다. 앱을 여는 GUI 실행 파일, `codex.cmd`·`codex.ps1` 실행 래퍼, 폴더 경로를 넣으면 음성 프로세스를 실행할 수 없습니다. 앱 업데이트로 경로가 달라질 수 있으므로 다른 사람의 경로를 복사하지 않습니다. 데스크톱 앱의 일반적인 설치 위치는 다음과 같이 찾습니다.

```powershell
$codexExe = Get-ChildItem "$env:LOCALAPPDATA\OpenAI\Codex\bin\*\codex.exe" -File -ErrorAction SilentlyContinue |
  Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1 -ExpandProperty FullName
```

찾지 못했으면 해당 PC에 설치된 공식 Codex 패키지에서 `codex.exe`를 찾습니다. npm 설치본은 `npm root -g`로 패키지 위치를 확인합니다. 경로를 찾은 뒤 `& $codexExe app-server --help`가 성공하는지 확인합니다.

```powershell
& $phonePython -X utf8 .\doctor.py --profile $phoneProfile --device --codex $codexExe --backend
& $phonePython -X utf8 -m unittest discover -p 'test_*.py' -v
```

`doctor.py`는 파일·도구·설정과 지정 기기의 일부 상태를 읽습니다. 문자 발송, 음성 생성, 실통화, 계정의 음성 사용 권한까지 통과시켜 주는 검사는 아닙니다. 해당 결과는 항상 별도로 표시합니다.

`--backend`는 현재 Codex app-server의 초기화, 로그인 여부, 수신·발신 모델, 실시간 v3 목소리 목록을 조회합니다. 계정 본문과 인증값은 출력하지 않으며 대화를 만들거나 모델·음성을 실행하지 않습니다. 목록에 없는 모델·목소리는 해당 계정에서 지원하는 값으로 개인 프로필을 수정합니다. 목록 조회 성공이 실제 음성 사용 권한까지 보장하지는 않습니다. 음성 요청을 실행하기 전 해당 계정의 이용 조건을 확인합니다. 지원되지 않으면 그 사실을 보고하고 작동하는 전화비서라고 주장하지 않습니다.

## 8. 실제 기능은 합의한 시험 상대와 확인합니다

사용자가 선택한 시험 상대와 통화·문자 범위를 정한 뒤 다음 항목을 하나씩 확인합니다. 각 시험은 고유 ID를 쓰며 응답이 끊기면 결과부터 조회합니다.

1. 인사에서 AI 비서와 전사 사실을 안내하고 양방향 음성이 들리는지
2. 질문 뒤 상대 답변을 기다리는지, 끼어들면 비서 음성이 멈추는지
3. 통화가 끝나면 오디오 포트·마이크가 복구되고 다음 전화를 받을 수 있는지
4. 같은 통화 ID의 전사·영수증·보고서가 맞고 전체 전사 링크가 실제 열리는지
5. 부재중 회신 문자와 콜백 시 원래 용건 복원이 동작하는지
6. 수신·발신의 전달 결과를 빠뜨리지 않고 요약 문자가 한 번만 전송되는지, 원래 본인 지시·요약 문자 자체·과거 사건 일괄 소급이 제외되는지
7. SMS의 접수·Sent·Delivered를 구분하고 실패·불명확을 감추지 않는지
8. 권한 없는 상대의 PC 작업 요청을 실행하지 않는지

서비스를 전경에서 실행하려면 다음을 사용합니다. 선택한 `autoAnswer`·`monitorSms` 설정이 이때부터 적용됩니다.

```powershell
& $phonePython -B -X utf8 .\phone_service.py --profile $phoneProfile listen --codex $codexExe
```

발신은 연락처가 하나로 특정되고 목적 파일이 준비된 요청만 큐에 넣습니다. [brief.example.json](brief.example.json)을 개인 보관소에 복사해 실제 지시로 채웁니다.

```powershell
& $phonePython -X utf8 .\phone_service.py --profile $phoneProfile queue-call `
  --contact-name '<사용자가 지정한 연락처>' --brief '<개인 보관소의 목적 JSON>' --request-id '<새 고유 ID>'
```

통화 목적 없이 소유자 연결을 시험하려면 `allowPcTasks`와 등록 사용자 설정이 필요합니다. 일반 외부 발신에는 목적 파일을 사용합니다. 단독 `phone.ps1 -Action dial`은 AI 음성 연결이 아니며 기본 전사 정책에서는 차단합니다.

## 9. 자동 시작과 복구

실제 시험 결과를 확인하고 사용자가 상시 운영을 선택하면 등록합니다.

```powershell
pwsh -NoProfile -File .\install-phone-startup.ps1 -Python $phonePython -Codex $codexExe -ProfilePath $phoneProfile
```

현재 Windows 사용자로 로그인할 때 시작하며 1분마다 로컬 프로세스 생존을 확인합니다. 대기 중 반복 AI 호출은 없습니다. 창을 띄우지 않고 프로필 경로별 작업 이름을 사용합니다. 기존 프로세스·다른 설치의 예약 작업을 종료하지 않습니다.

중지하려면 통화가 끝난 뒤 실행합니다. `-RestoreMicrophone`을 붙이면 휴대폰의 전용폰 상시 음소거도 해제하고 실제 결과를 확인합니다.

```powershell
pwsh -NoProfile -File .\stop-phone.ps1 -ProfilePath $phoneProfile -RestoreMicrophone
```

이 명령은 자기 예약 작업을 비활성화하고 자기 대기 프로세스만 종료합니다. 전사·보고서·연락처·키를 삭제하지 않습니다. 이후 전용폰으로 다시 시작하려면 프로필을 확인하고 `device.ps1`로 설정을 다시 적용합니다.

## 10. 추가 도구와 문제 확인

- **다른 대화에서 요청**: `phone_request.py --profile <개인 프로필> send`에 표준입력 JSON `request_id`, `source`, `instruction`을 전달합니다. 같은 ID의 `status <ID>`는 접수 결과 조회이며 실제 통화 완료가 아닙니다.
- **연락처 검토표**: `requirements-review.txt`를 개인 가상환경에 설치한 뒤 `contact_review.py <연락처 원본 JSON> <개인 XLSX 경로>`를 실행합니다. 번호를 문자로 보존하고 수정 선택을 표시할 수 있습니다. 실제 폰 연락처를 자동 변경하지 않습니다.
- **주소록 이전**: `contacts.py plan`, `verify`, `index`, `find`의 도움말을 먼저 확인합니다. 다른 폰에 쓰는 작업은 명시적으로 선택한 대상에만 수행합니다.
- **자동 보고 지연**: Codex 앱이 열려 있고 설정한 대화와 공식 앱 보고 도구가 사용 가능한지 확인합니다. `.route.json`의 접수·대기·불명확 상태를 구분합니다. 불명확한 접수는 반복하지 않습니다.
- **음성 연결 실패**: 계정의 실시간 음성 권한, 모델·목소리, USB 대상, Android 버전, 기기 오디오 경로를 분리해 확인합니다. 다른 사람의 키를 가져오거나 제한을 우회하지 않습니다.
- **로그 공유**: 개인 폴더의 로그·영수증에는 개인정보가 있을 수 있습니다. 공개 이슈에는 버전·OS·합성 재현·오류 종류만 적습니다.

설치 완료 보고에는 준비된 기능, 실제 검증한 기능, 미검증 기능, 개인 보관소 위치, 중지·복구 방법을 구분해 남깁니다.
