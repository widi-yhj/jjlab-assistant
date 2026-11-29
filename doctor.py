"""설치·계정 상태를 읽기만 한다. 발신, 문자, 음성 생성, 기기 설정 변경 없음."""
import argparse
import importlib.metadata
import json
import pathlib
import shutil
import subprocess
import sys
from settings import load_profile, DEFAULT_PROFILE


def inspect(profile_path, device=False, codex=None):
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
    codex = codex or shutil.which("codex")
    add("Codex", bool(codex and pathlib.Path(codex).exists()), "명령 경로 있음" if codex else "--codex로 실행 파일 지정")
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
    args = parser.parse_args()
    checks = inspect(args.profile, args.device, args.codex)
    print(json.dumps({"checks": checks, "real_call_tested": False, "realtime_entitlement_verified": False}, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(item["ok"] for item in checks) else 1)
