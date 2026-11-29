# 대화 원문은 개인 시험 폴더에만 즉시 기록한다. Git·RULL·일반 로그로 복사하지 않는다.
import json
import time


class TranscriptLog:
    def __init__(self, path):
        self.path = path
        self.file = path.open("x", encoding="utf-8")

    def record(self, event):
        method = event.get("method", "")
        if method not in ("thread/realtime/transcript/delta", "thread/realtime/transcript/done"):
            return
        params = event.get("params", {})
        role = params.get("role")
        kind = method.rsplit("/", 1)[-1]
        text = params.get("delta" if kind == "delta" else "text")
        if role not in ("user", "assistant") or not isinstance(text, str):
            raise ValueError("전사 이벤트 형식이 예상과 다릅니다")
        self.file.write(json.dumps({"at_ms": time.time_ns() // 1_000_000,
            "role": role, "kind": kind, "text": text}, ensure_ascii=False) + "\n")
        self.file.flush()

    def close(self):
        self.file.close()
        records = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]
        pending = {"user": "", "assistant": ""}
        lines = ["# 통화 전체 전사", "", "자동 전사 원문. 종료 시 완료되지 않은 인식 내용도 아래에 남깁니다.", ""]
        start = records[0]["at_ms"] if records else 0
        for record in records:
            role = record["role"]
            if record["kind"] == "delta":
                pending[role] += record["text"]
                continue
            speaker = "상대" if role == "user" else "AI 비서"
            lines.extend([f'[{(record["at_ms"] - start) / 1000:.1f}초] {speaker}: {record["text"]}', ""])
            pending[role] = ""
        for role, value in pending.items():
            if value.strip():
                speaker = "상대" if role == "user" else "AI 비서"
                lines.extend([f"[종료 시 미완료 인식] {speaker}: {value}", ""])
        with self.path.with_suffix(".md").open("x", encoding="utf-8") as output:
            output.write("\n".join(lines))
