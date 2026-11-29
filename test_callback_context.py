import json
import pathlib
import tempfile
import unittest

from callback_context import callback_brief, previous_topic


class CallbackTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = pathlib.Path(self.folder.name)
        (self.root / "calls").mkdir()
        (self.root / "requests").mkdir()
        self.phone = "01000000001"
        self.brief = {"addressee": "일정 선생님", "opening": "일정 선생님, 안녕하세요! 사용자님의 비서 제이입니다. 다음 주 일정이 정해지면 전화나 문자로 알려주세요.",
                      "instructions": "다음 주 일정 회신을 요청한다. 일정 확정이나 PC 작업은 하지 않는다."}

    def write(self, path, value):
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def call(self, name="20261126-100000-aabbccdd", **changes):
        path = self.root / "calls" / (name + ".json")
        self.write(path, dict({"phase": "ended", "direction": "outgoing", "caller_phone": self.phone,
                               "unanswered_outgoing": True, "outgoing_brief": self.brief}, **changes))
        return path

    def sms(self, path, state="Sent", **changes):
        self.write(path.with_suffix(".callback-sms.json"), dict({"to": self.phone, "status": state.lower(),
                   "result": {"recipients": [{"phoneNumber": "+821000000001", "state": state}]}}, **changes))

    def test_callback_starts_with_original_reason_and_correct_addressee(self):
        path = self.call(); self.sms(path)
        result = callback_brief(self.root, "+82-10-0000-0001")
        self.assertEqual(result["callback_of"], path.stem)
        self.assertEqual(result["addressee"], "일정 선생님")
        self.assertIn("다음 주 일정이 정해지면 전화나 문자로 알려주세요.", result["opening"])
        self.assertIn("문자를 남겼어요", result["opening"])
        self.assertEqual(result["opening"].count("비서 제이"), 1)
        self.assertNotIn("무슨 일로", result["opening"])
        self.assertIn(self.brief["instructions"], result["instructions"])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["outgoing_brief"], self.brief)

    def test_unknown_or_other_caller_never_gets_the_reason(self):
        path = self.call(); self.sms(path)
        for phone in ("", "unknown", "01000000002"):
            self.assertIsNone(callback_brief(self.root, phone))

    def test_previous_topic_uses_only_completed_exchange_on_same_number(self):
        details = dict(direction="incoming", first_phone_audio_sent_at_ms=1000, end_reason="call_ended")
        call = self.call(**details)
        self.call("20261126-110000-aabbccdd", caller_phone="01000000002", **details)
        self.call("20261126-120000-aabbccdd")
        events = [("assistant", "done", "일정이 언제인가요?"), ("user", "done", "월요일 낮이에요."), ("user", "delta", "미완성")]
        call.with_suffix(".transcript.jsonl").write_text("\n".join(json.dumps(dict(role=r, kind=k, text=t))
                                                          for r, k, t in events), encoding="utf-8")
        topic = previous_topic(self.root, self.phone, authorized=False)
        self.assertEqual(topic["previous_exchange"], [(r, t) for r, k, t in events if k == "done"])
        self.assertEqual(previous_topic(self.root, self.phone, authorized=True),
                         {"previous_call": call.stem, "date": "20261126"})
        for other in ("", "01000000002"):
            self.assertIsNone(previous_topic(self.root, other, authorized=False))

    def test_latest_outgoing_call_supersedes_old_callback_and_incoming_does_not(self):
        path = self.call(); self.sms(path)
        self.call("20261126-110000-aabbccdd", direction="incoming", caller_phone="01000000002")
        self.assertEqual(callback_brief(self.root, self.phone)["callback_of"], path.stem)
        self.call("20261126-120000-aabbccdd", unanswered_outgoing=False)
        self.assertIsNone(callback_brief(self.root, self.phone))

    def test_immediate_callback_before_sms_confirmation_retains_reason_without_claiming_sent(self):
        path = self.call(); self.sms(path, state="Pending")
        result = callback_brief(self.root, self.phone)
        self.assertFalse(result["callback_sms_sent"])
        self.assertNotIn("문자를 남겼어요", result["opening"])
        self.assertIn("다음 주 일정", result["opening"])

    def test_repeat_incoming_only_retires_its_own_connected_callback(self):
        missed = self.call()
        returned = self.call("20261126-110000-aabbccdd", direction="incoming", end_reason="call_ended",
                             callback_of=missed.stem, first_phone_audio_sent_at_ms=1000)
        transcript = returned.with_suffix(".transcript.jsonl")
        self.write(transcript, {"role": "assistant", "kind": "done", "text": "인사"})
        self.assertIsNotNone(callback_brief(self.root, self.phone))
        with transcript.open("a", encoding="utf-8") as file:
            file.write('\n{"role":"user","kind":"done","text":"네"}\n')
        for changes in ({"end_reason": "RuntimeError"}, {"first_phone_audio_sent_at_ms": None},
                        {"caller_phone": "01000000002"}, {"callback_of": "another-call"}, {}):
            incoming = dict(direction="incoming", end_reason="call_ended", callback_of=missed.stem,
                            first_phone_audio_sent_at_ms=1000)
            self.call("20261126-110000-aabbccdd", **(incoming | changes))
            with self.subTest(changes=changes):
                self.assertEqual(callback_brief(self.root, self.phone) is None, not changes)
        newer = self.call("20261126-120000-aabbccdd")
        self.assertEqual(callback_brief(self.root, self.phone)["callback_of"], newer.stem)

    def test_legacy_sent_sms_and_request_restore_original_reason(self):
        path = self.call(unanswered_outgoing=False, outgoing_brief=None); self.sms(path)
        brief_path = self.root / "approved-brief.json"; self.write(brief_path, self.brief)
        self.write(self.root / "requests/test.result.json", {"receipt": str(path)})
        self.write(self.root / "requests/test.running.json", {"brief": str(brief_path)})
        self.assertIn("다음 주 일정", callback_brief(self.root, self.phone)["opening"])
        self.write(self.root / "requests/test.running.json", {"brief": str(self.root.parent / "outside.json")})
        self.assertIsNone(callback_brief(self.root, self.phone))

    def test_receipt_paths_are_compared_after_canonicalization(self):
        path = self.call(unanswered_outgoing=False, outgoing_brief=None); self.sms(path)
        brief_path = self.root / "approved-brief.json"; self.write(brief_path, self.brief)
        alias = self.root / "calls" / ".." / "calls" / path.name
        self.write(self.root / "requests/test.result.json", {"receipt": str(alias)})
        self.write(self.root / "requests/test.running.json", {"brief": str(brief_path)})
        self.assertIn("다음 주 일정", callback_brief(self.root, self.phone)["opening"])
        self.write(self.root / "requests/test.result.json", {"receipt": {"invalid": True}})
        self.assertIsNone(callback_brief(self.root, self.phone))

    def test_corrupt_sms_cannot_claim_delivery_and_missing_purpose_is_not_invented(self):
        path = self.call(); self.sms(path, result=None)
        self.assertFalse(callback_brief(self.root, self.phone)["callback_sms_sent"])
        self.call(outgoing_brief={})
        self.assertIsNone(callback_brief(self.root, self.phone))
        path.write_text("{partial", encoding="utf-8")
        self.assertIsNone(callback_brief(self.root, self.phone))

    def test_ivr_callback_and_unrecognized_opening_preserve_approved_text(self):
        self.brief["opening"] = "새 비서폰 통화 품질을 확인하고 싶어 연락드렸습니다."
        self.call(unanswered_outgoing=False, automated_answer_detected=True, end_reason="automated_answer")
        result = callback_brief(self.root, self.phone)
        self.assertIn(self.brief["opening"], result["opening"])


if __name__ == "__main__":
    unittest.main()
