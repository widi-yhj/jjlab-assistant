"""설치·계정 상태를 읽기만 한다. 발신, 문자, 음성 생성, 기기 설정 변경 없음."""
import argparse
import asyncio
import importlib.metadata
import json
import os
import pathlib
import shutil
import subprocess
import sys
from settings import load_profile, DEFAULT_PROFILE


def codex_executable(value=None):
    if value:
        return pathlib.Path(value)
    command = shutil.which("codex")
    if command and pathlib.Path(command).suffix.lower() == ".exe":
        return pathlib.Path(command)
    local = pathlib.Path(os.environ.get('LOCALAPPDATA', ''))
    candidates = list((local / 'OpenAI/Codex/bin').glob('*/codex.exe'))
    return max(candidates, key=lambda path: path.stat().st_mtime) if candidates else None


async def inspect_backend(profile, executable):
    """로그인·목록만 조회한다. 대화 생성과 음성·모델 실행은 하지 않는다."""
    from voice_probe import Rpc
    checks = []
    process = await asyncio.create_subprocess_exec(str(executable), 'app-server', '--stdio',
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        limit=8 * 1024 * 1024)
    rpc = Rpc(process)
    stage = 'Codex app-server'
    try:
        await rpc.request('initialize', {'clientInfo': {'name': 'phone_install_check', 'version': '0.1'},
                                        'capabilities': {'experimentalApi': True}})
        process.stdin.write(b'{"method":"initialized"}\n')
        await process.stdin.drain()
        stage = 'Codex 로그인'
        account = await rpc.request('account/read', {'refreshToken': False})
        checks.append({'check': stage, 'ok': bool(account.get('account')),
                       'detail': '계정 내용은 출력하지 않음; 미로그인 시 Codex에서 로그인'})
        stage = '통화 모델'
        models, cursor = set(), None
        for _ in range(20):
            page = await rpc.request('model/list', {'limit': 100, 'cursor': cursor})
            models.update(item['model'] for item in page['data'])
            cursor = page.get('nextCursor')
            if not cursor:
                break
        for key in ('incomingModel', 'outgoingModel'):
            model = profile[key]['model']
            checks.append({'check': key, 'ok': model in models, 'detail': model + ' 목록 대조; 미지원이면 개인 프로필 변경'})
        stage = '실시간 v3 목소리'
        voices = await rpc.request('thread/realtime/listVoices', {})
        checks.append({'check': stage, 'ok': profile['voice'] in voices['voices'].get('v3', []),
                       'detail': 'v3 목록 대조; 실제 음성 사용 권한은 별도 확인'})
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, TimeoutError) as error:
        checks.append({'check': stage, 'ok': False, 'detail': type(error).__name__ + ': Codex 버전·로그인·기능 지원 확인'})
    finally:
        await rpc.close()
    return checks


def inspect(profile_path, device=False, codex=None, backend=False):
    checks = []
    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
    add("Python", sys.version_info[:2] == (3, 12), ".".join(map(str, sys.version_info[:3])))
    for name in ("aiortc", "av"):
        try:
            add(name, True, importlib.metadata.version(name))
        except importlib.metadata.PackageNotFoundError:
            add(name, False, "setup.ps1 실행 필요")
    for name in ("adb", "pwsh", "node"):
        add(name, shutil.which(name) is not None, "설치됨" if shutil.which(name) else "설치 필요")
    codex = codex_executable(codex)
    native = bool(codex and codex.is_file() and codex.suffix.lower() == '.exe')
    add("Codex", native, "네이티브 CLI 경로 확인" if native else "--codex로 app-server를 지원하는 codex.exe 지정; .cmd/.ps1/폴더는 실행 불가")
    try:
        profile = load_profile(profile_path)
        add("프로필", True, "형식 확인")
    except (OSError, ValueError, TypeError, KeyError) as error:
        add("프로필", False, type(error).__name__ + ": " + str(error))
        return checks
    add("연락처", (profile_path.parent / "contacts.json").is_file(), "개인 보관소에서 확인")
    if profile.get("monitorSms") or profile.get("unansweredCallSms") or profile.get("ownerInboundSummarySms", {}).get("enabled"):
        add("문자 자격 증명", pathlib.Path(profile.get("credentialFile", "")).is_file(), "내용을 읽지 않고 파일 존재만 확인")
    if profile.get("voiceThreadId"):
        servers = list((pathlib.Path.home() / ".codex/plugins/cache/openai-bundled/codex-app-tools").glob("*/server.mjs"))
        add("앱 보고 도구", bool(servers), "없으면 자동 보고는 대기하며 로컬 기록은 유지")
    for name in ("phone-assistant-audio.jar", "caller/phone-caller.apk"):
        add(name, (pathlib.Path(__file__).parent / "build" / name).is_file(), "로컬 빌드 산출물")
    if backend and native:
        try:
            checks.extend(asyncio.run(inspect_backend(profile, codex)))
        except (OSError, ImportError) as error:
            add("Codex app-server", False, type(error).__name__ + ': setup.ps1과 Codex 실행 파일 확인')
    if device and shutil.which("adb"):
        def adb(*args):
            result = subprocess.run(["adb", "-s", profile["serial"], *args], capture_output=True, text=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
            return result.returncode == 0, result.stdout.strip()
        try:
            ok, model = adb("shell", "getprop", "ro.product.model")
            add("대상 기기", ok and model == profile["expectedModel"], "모델 대조")
            ok, sdk = adb("shell", "getprop", "ro.build.version.sdk")
            add("Android 버전", ok and sdk in ("30", "35"), "11·15만 오디오 코드 지원")
            ok, value = adb("shell", "ls", "/data/local/tmp/phone-assistant-audio.jar")
            add("기기 오디오 코드", ok and value.endswith("phone-assistant-audio.jar"), "배포 파일 존재")
        except (OSError, subprocess.SubprocessError) as error:
            add("USB 연결", False, type(error).__name__)
    return checks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=pathlib.Path, default=DEFAULT_PROFILE)
    parser.add_argument("--device", action="store_true")
    parser.add_argument("--codex")
    parser.add_argument("--backend", action="store_true", help="로그인·모델·v3 목소리 목록만 조회; 통화·음성 생성 없음")
    args = parser.parse_args()
    checks = inspect(args.profile, args.device, args.codex, args.backend)
    print(json.dumps({"checks": checks, "real_call_tested": False, "realtime_entitlement_verified": False}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(item["ok"] for item in checks) else 1)
