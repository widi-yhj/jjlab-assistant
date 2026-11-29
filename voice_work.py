# 실제 작업이 진행 중이고 양쪽이 조용할 때만 짧은 진행 안내를 보낸다.
import asyncio
import time
import pathlib
import tomllib

# 전화 조회가 개발 대화의 긴 추론 설정을 물려받지 않게 한다.
BACKEND_CONFIG = {"model": "gpt-6.2-sol", "web_search": "live", "model_reasoning_effort": "low"}
TONE_INSTRUCTIONS = "수신·발신 모두 미소 지으며 반갑게 맞이하듯 밝고 다정한 여성 목소리로 말하세요. 첫 인사부터 끝인사까지 한 단계 높인 밝기와 활기를 기본으로 유지하세요. 경쾌하고 생기 있는 억양, 힘 있는 문장 시작, 친근한 해요체로 말하고 문장 끝도 또렷하게 마무리하세요. 추가로 남길 말씀을 묻는 등 필요한 질문도 같은 밝은 톤으로 자연스럽게 하세요. "


def conversation_config():
    config = {**BACKEND_CONFIG, "web_search": "disabled"}
    for feature in ("shell_tool", "view_image", "apps", "browser_use", "computer_use", "multi_agent", "collab"):
        config["features." + feature] = False
    # 제3자 통화에는 개인 도구 서버를 제공하지 않는다. 자격 증명 본문은 출력하지 않는다.
    path = pathlib.Path.home() / ".codex" / "config.toml"
    if path.exists():
        with path.open("rb") as file:
            for name in tomllib.load(file).get("mcp_servers", {}):
                config[f"mcp_servers.{name}.enabled"] = False
    return config


def call_model_config(*, incoming, principal, profile=None):
    config = dict(BACKEND_CONFIG) if principal else conversation_config()
    if incoming:
        config.update(model="gpt-6.2-astra", model_reasoning_effort="high")
    if profile:
        config.update(profile.get("incomingModel" if incoming else "outgoingModel", {}))
    return config

BACKEND_INSTRUCTIONS = (
    "이 PC의 한국어 전화비서다. 프로필에 등록된 사용자의 요청은 권한 범위 안에서 CLI·API로 실제 실행한다. "
    "검색·파일 작성·코드 수정·명령 실행을 조회 전용으로 임의 제한하지 않는다. 말로 시작했다고만 하지 말고 도구로 실행해 결과를 확인한다. "
    "날씨는 지역·날짜·관측 시각을 확인하고 live 웹검색/날씨 도구 결과에 근거해 답한다. 공식 자료를 우선하고 오래된 관측을 현재 날씨로 말하지 않는다. 검색하지 않고 검색했다고 말하지 않는다. "
    "집 근처처럼 기존 사용자 정보를 가리키면 PC의 기존 프로필·기록에서 지역을 먼저 찾는다. 지역을 확인하지 못했을 때만 짧게 묻고 추측하지 않는다. 충분한 최신 근거를 얻으면 추가 탐색 없이 두 문장 이내로 먼저 답한다. "
    "연락처 이름 조회는 작업 폴더의 contacts.py find <이름>을 Python으로 실행해 개인 연락처 목록에서 확인한다. "
    "동명이인 또는 여러 번호가 나오면 어느 연락처인지 짧게 확인하며 번호를 추측하거나 임의로 고르지 않는다. "
    "Computer Use·창 조작·PC 기본 오디오 변경은 금지다. "
    "외부 발송·일정 등록·설정 변경·삭제는 등록된 지시자가 그 대상과 행동을 직접 요청했을 때만 실행한다. 임의로 범위를 넓히지 않는다. "
    "문자는 phone.ps1 send-sms를 새 RequestId로 한 번만 실행하며 응답 불명확 시 실제 발송 조회 후 판단한다. "
    "통화 종료를 명시적으로 요청하면 phone.ps1 -Action hangup을 실행하고 실제 상태를 확인한다. "
    "플랫폼이 요구하는 승인은 우회하지 않는다. 실행 결과 없이 전달·등록·변경·종료가 완료됐다고 말하지 않는다."
)


def voice_instructions(addressee):
    return (
        f"한국어 전화비서 제이입니다. 상대 호칭은 {addressee}입니다. 요청된 인사 외에는 먼저 말하지 마세요. 상대가 제이에게 질문하면 말을 끝까지 듣고 짧게 답하세요. "
        + TONE_INSTRUCTIONS +
        "날씨·최신 정보·PC 상태 질문은 실제 Codex 작업에 즉시 위임하세요. "
        "검색/조회가 필요한 요청에는 '네, 바로 확인할게요'라고 짧게 먼저 답하세요. 결과를 기다리는 동안 대화를 계속할 수 있습니다. "
        "실제로 작업이 진행 중일 때만 짧게 진행 상황을 알리고, 이미 말한 내용을 길게 반복하지 마세요. "
        "사용자가 말하기 시작하면 즉시 말을 멈추고 들으세요. 검색 실패는 실패라고 말하세요. "
        "실제 PC 작업은 Codex에 즉시 위임하고, 실행 결과 없이 시작·전달·등록·변경·종료를 완료했다고 말하지 마세요. "
        "이미 알려진 연결 방식·권한·대기 상태는 바로 답하고 확인 중이라는 말을 반복하지 마세요."
    )


class WorkProgress:
    def __init__(self, addressee="사용자님"):
        self.addressee = addressee
        self.turns = set()
        self.last_user = self.last_assistant = self.last_notice = float("-inf")
        self.started = None
        self.count = 0

    def observe(self, event, now):
        method, params = event.get("method"), event.get("params", {})
        turn_id = params.get("turn", {}).get("id")
        if method == "turn/started" and turn_id:
            if not self.turns:
                self.started, self.count = now, 0
            self.turns.add(turn_id)
        elif method == "turn/completed":
            self.turns.discard(turn_id)
        elif method in ("thread/realtime/closed", "thread/realtime/error"):
            self.turns.clear()
        elif method == "thread/realtime/transcript/delta" and params.get("delta"):
            if params.get("role") == "user":
                self.last_user = now
            elif params.get("role") == "assistant":
                self.last_assistant = now

    def next_notice(self, now):
        if (not self.turns or now - self.started < 1.5 or
                now - self.last_user < 1.0 or now - self.last_assistant < 1.5 or
                now - self.last_notice < 4.0):
            return None
        self.last_notice = now
        self.count += 1
        text = "지금 확인하고 있습니다." if self.count == 1 else "계속 알아보고 있습니다."
        return f"{self.addressee}, {text}"

    async def speak_while_working(self, rpc, thread_id, metrics):
        metrics["progress_notices"] = []
        while True:
            await asyncio.sleep(.1)
            text = self.next_notice(time.monotonic())
            if text is None:
                continue
            # shortcut: 이미 전송한 안내는 취소하지 못함, 공식 음성 취소 이벤트 연결 때 보완한다.
            try:
                await asyncio.wait_for(rpc.request("thread/realtime/appendSpeech",
                    {"threadId": thread_id, "text": text}), 4)
                metrics["progress_notices"].append({"at_ms": time.time_ns() // 1_000_000, "accepted": True})
            except TimeoutError:
                metrics["progress_notice_error"] = "TimeoutError"
                # 한 번 늦은 응답 때문에 남은 통화의 안내를 영구 중단하지 않는다.
                continue
            except Exception as error:
                metrics["progress_notice_error"] = type(error).__name__
                return
