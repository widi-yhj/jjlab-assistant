"""개인 설정은 소스 저장소 밖에 보관한다."""
import json
import pathlib
import re
import uuid
from urllib.parse import urlsplit

DEFAULT_PROFILE = pathlib.Path.home() / ".phone-assistant/profile.json"


def personalize(text, profile):
    return text.replace("사용자님", profile.get("ownerTitle", "사용자님")).replace("제이", profile.get("assistantName", "제이"))


def load_profile(path):
    value = json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("프로필은 JSON 객체여야 합니다.")
    if not re.fullmatch(r"[A-Za-z0-9]+", value.get("serial", "")) or not value.get("expectedModel"):
        raise ValueError("선택한 USB 휴대폰의 serial과 expectedModel을 설정하세요.")
    for key in ("ownerPhone", "assistantPhone"):
        if not re.fullmatch(r"0\d{8,10}|\+[1-9]\d{7,14}", value.get(key, "")):
            raise ValueError(key + " 번호를 설정하세요.")
    for key in ("ownerTitle", "assistantName"):
        if not isinstance(value.get(key), str) or not 1 <= len(value[key].strip()) <= 80:
            raise ValueError(key + " 호칭을 설정하세요.")
    for key in ("autoAnswer", "monitorSms", "dedicatedDevice", "mutePhoneMicrophone", "unansweredCallSms", "allowPcTasks", "recallPreviousCalls"):
        if not isinstance(value.get(key, False), bool):
            raise ValueError(key + " 값은 true/false여야 합니다.")
    if value.get("voiceThreadId"):
        uuid.UUID(value["voiceThreadId"])
    uri = urlsplit(value.get("apiBase", ""))
    if uri.scheme != "http" or uri.hostname != "127.0.0.1" or uri.path not in ("", "/") or uri.username or uri.password or uri.query or uri.fragment:
        raise ValueError("문자 API는 127.0.0.1의 USB 전달 주소만 허용합니다.")
    if not uri.port:
        raise ValueError("문자 API 포트를 설정하세요.")
    summary = value.get("ownerInboundSummarySms", {})
    if summary.get("enabled"):
        from contacts import number
        if number(value["ownerPhone"]) == number(value["assistantPhone"]):
            raise ValueError("요약 문자의 수신 번호와 비서폰 번호는 달라야 합니다.")
        if not summary.get("effectiveAt") or not value.get("voiceThreadId"):
            raise ValueError("요약 문자에는 적용 시각과 보고 대화 ID가 필요합니다.")
    for key in ("incomingModel", "outgoingModel"):
        options = value.get(key, {})
        if not isinstance(options, dict) or set(options) - {"model", "model_reasoning_effort"}:
            raise ValueError(key + "에는 모델과 추론 수준만 설정할 수 있습니다.")
    callers = value.get("authorizedCallers", [])
    if not isinstance(callers, list) or any(not isinstance(person, dict) for person in callers):
        raise ValueError("authorizedCallers는 사용자 객체의 배열이어야 합니다. configure.ps1로 다시 설정하세요.")
    return value
