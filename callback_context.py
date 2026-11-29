"""개인 발신·문자 영수증에서 같은 번호의 콜백 용건을 복원한다."""
import json
import pathlib
import re
from collections import deque

from contacts import number, spoken_title


def read_object(path):
    try:
        value = path.read_text(encoding="utf-8-sig")
        value = json.loads(value)
        return value if isinstance(value, dict) else {}
    except (OSError, UnicodeError, ValueError):
        return {}


def valid_brief(value):
    return isinstance(value, dict) and all(isinstance(value.get(key), str) and value[key].strip()
                                         for key in ("addressee", "opening", "instructions"))


def exchange_excerpt(receipt):
    roles = set()
    turns = deque(maxlen=8)
    try:
        with receipt.with_suffix(".transcript.jsonl").open(encoding="utf-8") as transcript:
            for line in transcript:
                event = json.loads(line)
                if (isinstance(event, dict) and event.get("kind") == "done" and isinstance(event.get("text"), str) and event["text"].strip()
                        and event.get("role") in ("assistant", "user")):
                    roles.add(event.get("role"))
                    turns.append((event["role"], event["text"].strip()[:300]))
    except (OSError, ValueError):
        return []
    return list(turns) if roles == {"assistant", "user"} else []


def previous_topic(private, phone, *, authorized):
    phone = number(phone)
    if not re.fullmatch(r"0\d{8,10}|\+[1-9]\d{7,14}", phone):
        return None
    for receipt in sorted((private / "calls").glob("*.json"), reverse=True):
        if not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{8}", receipt.stem):
            continue
        call = read_object(receipt)
        if (number(call.get("caller_phone")) != phone or (authorized and call.get("caller_identity_mode") == "name_only")
                or call.get("end_reason") != "call_ended"
                or not call.get("first_phone_audio_sent_at_ms") or call.get("automated_answer_detected")):
            continue
        turns = exchange_excerpt(receipt)
        if not turns:
            continue
        if authorized:
            # 도구가 있는 세션에는 예전 발화의 지시를 다시 넣지 않는다.
            return {"previous_call": receipt.stem, "date": receipt.stem[:8]}
        return {"date": receipt.stem[:8], "previous_exchange": turns}
    return None


def callback_brief(private, phone):
    phone = number(phone)
    if not re.fullmatch(r"0\d{8,10}|\+[1-9]\d{7,14}", phone):
        return None
    private = private.resolve()
    answered_callbacks = set()
    for receipt in sorted((private / "calls").glob("*.json"), reverse=True):
        if not re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{8}", receipt.stem):
            continue
        call = read_object(receipt)
        if number(call.get("caller_phone")) != phone:
            continue
        if call.get("direction") == "incoming" and isinstance(call.get("callback_of"), str):
            if (call.get("end_reason") == "call_ended" and call.get("first_phone_audio_sent_at_ms")
                    and exchange_excerpt(receipt)):
                answered_callbacks.add(call["callback_of"])
        if call.get("direction") != "outgoing":
            continue
        if receipt.stem in answered_callbacks:
            return None
        # 최신 발신 이후의 새 용건에 과거 미수신 문자를 잘못 연결하지 않는다.
        sms = read_object(receipt.with_suffix(".callback-sms.json"))
        result = sms.get("result")
        recipients = result.get("recipients", []) if isinstance(result, dict) else []
        sent = (sms.get("status") in ("sent", "delivered") and number(sms.get("to")) == phone
                and isinstance(recipients, list)
                and any(number(item.get("phoneNumber")) == phone and item.get("state") in ("Sent", "Delivered")
                        for item in recipients if isinstance(item, dict)))
        missed = (call.get("unanswered_outgoing") is True
                  or (call.get("automated_answer_detected") is True and call.get("end_reason") == "automated_answer"))
        if call.get("phase") != "ended" or not (missed or sent):
            return None
        original = call.get("outgoing_brief")
        if not valid_brief(original):
            # 설치 전 발신도 기존 요청 영수증에 연결된 목적 파일로 복원한다.
            for result_path in sorted((private / "requests").glob("*.result.json"), reverse=True):
                result = read_object(result_path)
                try:
                    same_receipt = pathlib.Path(result.get("receipt", "")).resolve() == receipt
                except (OSError, ValueError, TypeError):
                    same_receipt = False
                if not same_receipt:
                    continue
                job = read_object(result_path.with_name(result_path.name.replace(".result.json", ".running.json")))
                if not isinstance(job.get("brief"), str):
                    return None
                try:
                    brief_path = pathlib.Path(job["brief"]).resolve()
                except (OSError, ValueError):
                    return None
                if not brief_path.is_relative_to(private):
                    return None
                original = read_object(brief_path)
                break
        if not valid_brief(original):
            return None
        # shortcut: 기존 제이 소개만 제거한다. 새 소개 형식이 생기면 패턴을 추가한다.
        addressee = spoken_title(original["addressee"]) or "선생님"
        body = re.sub(r"^[^\n]{0,180}?비서\s*제이(?:예요|입니다)[.!?。]\s*", "", original["opening"], count=1)
        body = body.replace(original["addressee"], addressee).replace("지금 전화드린 이 번호로", "이 비서폰 번호로")
        return {
            "addressee": addressee,
            "opening": (f"{addressee}, 사용자님의 비서 제이예요! "
                        + ("앞서 연락이 닿지 않아 문자를 남겼어요. " if sent else "앞서 전화드렸는데 연결되지 않았어요. ") + body),
            "instructions": ("같은 번호로 연락드린 미수신 발신의 콜백이다. 첫 인사에서 저장된 원래 용건을 먼저 설명한다. "
                             "왜 전화했는지 또는 무슨 일로 전화했는지 처음부터 묻지 않는다. "
                             "상대가 다른 용건이라고 하면 그 말씀을 듣는다. 문자 열람이나 일정 확정은 단정하지 않는다. "
                             "인사가 끊기면 상대 말씀 뒤 아직 설명하지 않은 원래 용건을 이어 전한다. "
                             "이전 발신의 승인된 용건과 대화 지침: " + original["instructions"]),
            "callback_of": receipt.stem,
            "callback_sms_sent": sent,
        }
    return None
