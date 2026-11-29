# 합성 음성만으로 입력 형식과 지연 누적 방지 동작을 확인한다.
import asyncio
import pathlib
import tempfile
import unittest
import wave
import json
import io
import time
from unittest.mock import patch, AsyncMock, Mock
from contextlib import redirect_stdout
from types import SimpleNamespace
from voice_probe import ClipTrack, Rpc, peak, numeric_usage
from phone_voice_test import fresh_frame, idle_call, named_recipient, caller_principal, expected_incoming, incoming_number, event_caller, contact_addressee, call_context, phone_microphone, AutomatedAnswerDetector, spoken_brief, PreparedGreeting
from transcript import TranscriptLog
from phone_voice_test import ReplyTiming
from phone_voice_test import identify_caller
from voice_work import WorkProgress
from voice_work import call_model_config, conversation_config
import phone_service
import app_report

def profile_fixture(**values):
    profile = json.loads((pathlib.Path(__file__).parent / 'profile.example.json').read_text(encoding='utf-8'))
    profile.update(serial='test', expectedModel='test-model', ownerPhone='01000000001', assistantPhone='01000000002',
                   autoAnswer=True, monitorSms=True, inboxSince='2026-01-01T00:00:00Z')
    profile.update(values)
    return profile

class VoiceTests(unittest.TestCase):
    def test_reply_timing_counts_first_playback_once_after_recognized_input(self):
        timing = ReplyTiming()
        self.assertIsNone(timing.playback(None, 1.0))
        timing.recognized = True
        self.assertEqual(timing.playback(3, 3.9), 900)
        timing.recognized = True  # 같은 발언의 늦은 전사 조각
        self.assertIsNone(timing.playback(3, 5.2))
        self.assertIsNone(timing.playback(5.25, 5.3))  # 기존 음성 재생 중
        timing.recognized = True
        self.assertEqual(timing.playback(6, 6.8), 800)

    def test_automated_answer_detects_partial_carrier_prompt_but_not_normal_conversation(self):
        detector = AutomatedAnswerDetector()
        event = lambda text, role="user": {"method": "thread/realtime/transcript/delta", "params": {"role": role, "delta": text}}
        self.assertFalse(detector.observe(event("호 출 번호를 남기시려면 "), 3))
        self.assertTrue(detector.observe(event("2 번을 눌러 주세요"), 4))
        for text, role, elapsed in [("음성 녹음은 1번을 눌러 주세요", "assistant", 3),
                                    ("음성 녹음은 1번을 눌러 주세요", "user", 46),
                                    ("음성 녹음 테스트는 잘 들립니다", "user", 3),
                                    ("너 자동응답이야?", "user", 3)]:
            self.assertFalse(AutomatedAnswerDetector().observe(event(text, role), elapsed))
        for text in ("음성사서함으로 연결됩니다", "소리샘으로 연결됩니다", "삐 소리 후 메시지를 남겨주세요",
                     "자, 띠 소리 후 메시지를 녹음하고 녹음이 끝나면 전화를 끊으십시오"):
            self.assertTrue(AutomatedAnswerDetector().observe(event(text), 3))

    def test_caller_event_requires_fresh_ringing_and_contact_match_is_exact(self):
        self.assertEqual(event_caller("Row: 0 state=RINGING, number=+821000000001, age_ms=55"), "01000000001")
        for value in ("Row: 0 state=IDLE, number=01000000001, age_ms=55", "Row: 0 state=RINGING, number=01000000001, age_ms=30001", "Row: 0 state=RINGING, number=, age_ms=5", "Permission Denial"):
            self.assertEqual(event_caller(value), "")
        contacts = {"contacts": [{"name": "개인 메모가 붙은 시험 연락처", "spoken_name": "시험", "phones": ["+821000000001"]}]}
        self.assertEqual(contact_addressee(contacts, "01000000001"), "시험님")
        self.assertEqual(contact_addressee(contacts, "01000000002"), "선생님")
        self.assertEqual(contact_addressee(contacts, ""), "선생님")

    def test_private_contact_labels_are_not_spoken_and_known_name_wins(self):
        label = "윤호성병원마케팅최진영소개"
        contacts = {"contacts": [{"name": label, "phones": ["01000000001"]}]}
        self.assertEqual(contact_addressee(contacts, "01000000001"), "선생님")
        self.assertEqual(contact_addressee(contacts, "01000000001", "전민수 사장님"), "전민수 사장님")
        contacts["contacts"][0]["spoken_name"] = "윤호성"
        self.assertEqual(contact_addressee(contacts, "01000000001", "최진영님"), "윤호성님")
        brief = {"addressee": label + "님", "opening": label + "님, 안녕하세요!", "instructions": label + "님께 일정 질문"}
        safe = spoken_brief(brief, contacts, "01000000001")
        self.assertEqual(safe["addressee"], "윤호성님")
        self.assertNotIn("병원마케팅", json.dumps(safe, ensure_ascii=False))
        self.assertNotIn("최진영", json.dumps(safe, ensure_ascii=False))
        self.assertIn(label, brief["opening"])
        simple = {"contacts": [{"name": "김준영", "spoken_name": "김준영", "phones": ["01000000001"]}]}
        self.assertEqual(spoken_brief({"addressee": "김준영님", "opening": "김준영님, 안녕하세요!", "instructions": "김준영님께 용건"},
                                     simple, "01000000001")["opening"], "김준영님, 안녕하세요!")

    def test_prepared_greeting_preserves_start_and_interrupts_without_replaying(self):
        buffer = PreparedGreeting()
        loud = b"\xff\x7f" * 320
        self.assertFalse(buffer.put(loud))
        buffer.begin()
        for _ in range(10):
            buffer.put(bytes(640))
        self.assertFalse(buffer.ready.is_set())
        buffer.put(loud)
        self.assertTrue(buffer.ready.is_set())
        self.assertEqual([buffer.take() for _ in range(5)], [bytes(640)] * 5)
        self.assertEqual(buffer.take(), loud)
        buffer.put(loud)
        buffer.interrupt()
        self.assertIsNone(buffer.take())
        self.assertFalse(buffer.put(loud))

    def test_prepared_greeting_has_a_bounded_backlog(self):
        buffer = PreparedGreeting(); buffer.begin()
        loud = b"\xff\x7f" * 320
        for _ in range(1500):
            buffer.put(loud)
        with self.assertRaises(RuntimeError):
            buffer.put(loud)

    def test_state_save_retries_only_brief_windows_read_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "state.json"
            with patch.object(phone_service.os, "replace", side_effect=[PermissionError(), None]) as replace, patch.object(phone_service.time, "sleep"):
                phone_service.save(path, {"voice": "waiting"})
                self.assertEqual(replace.call_count, 2)

    def test_sms_report_omits_secret_preview_and_unneeded_fields(self):
        item = {"id": "sms-test", "createdAt": "2026-11-25T12:00:00Z", "sender": "tester", "type": "sms", "contentPreview": "인증번호 000000", "unused": "private"}
        result = phone_service.sms_for_report(item)
        self.assertTrue(result["sensitive_content_omitted"])
        self.assertNotIn("000000", json.dumps(result))
        self.assertNotIn("unused", result)
        item["contentPreview"] = "일정 확인 부탁드립니다."
        self.assertEqual(phone_service.sms_for_report(item)["contentPreview"], item["contentPreview"])
        with self.assertRaises(ValueError):
            phone_service.sms_for_report({"id": "bad"})

    def test_usage_metrics_do_not_retain_text_or_credentials(self):
        self.assertEqual(numeric_usage({"usage": {"input_tokens": 123, "detail": {"audio": 42}}, "token": "secret"}),
                         {"usage": {"input_tokens": 123, "detail": {"audio": 42}}})

    def test_conversation_session_removes_private_server_and_execution_capabilities(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root / ".codex").mkdir()
            (root / ".codex/config.toml").write_text('[mcp_servers.private_data]\ncommand="not-executed"\n', encoding="utf-8")
            with patch("pathlib.Path.home", return_value=root):
                config = conversation_config()
            self.assertFalse(config["mcp_servers.private_data.enabled"])
            self.assertFalse(config["features.shell_tool"])
            self.assertFalse(config["features.apps"])
            self.assertEqual(config["web_search"], "disabled")
            self.assertNotIn("not-executed", json.dumps(config))

    def test_incoming_model_upgrade_keeps_caller_permissions_and_outbound_settings(self):
        for principal in (None, {"title": "사용자님"}):
            incoming = call_model_config(incoming=True, principal=principal)
            outgoing = call_model_config(incoming=False, principal=principal)
            self.assertEqual((incoming["model"], incoming["model_reasoning_effort"]), ("gpt-6.2-astra", "high"))
            self.assertEqual((outgoing["model"], outgoing["model_reasoning_effort"]), ("gpt-6.2-sol", "low"))
            self.assertEqual(incoming["web_search"], "live" if principal else "disabled")
            if not principal:
                self.assertFalse(incoming["features.shell_tool"])

    def test_queued_call_is_not_recreated_after_claim_and_brief_stays_private(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            contacts = root / "contacts.json"
            contacts.write_text(json.dumps({"schema": 1, "contacts": [{"id": "test", "name": "시험", "aliases": [], "phones": ["01000000001"]}]}), encoding="utf-8")
            brief = root / "brief.json"
            brief.write_text(json.dumps({"addressee": "시험", "opening": "인사", "instructions": "목적"}), encoding="utf-8")
            args = SimpleNamespace(profile=root / "profile.json", request_id="test-call", contact_name="시험", brief=brief)
            with patch.object(phone_service, "PRIVATE", contacts), redirect_stdout(io.StringIO()):
                phone_service.queue_call(args)
                pending = root / "requests/test-call.pending.json"
                pending.rename(root / "requests/test-call.running.json")
                with self.assertRaises(ValueError):
                    phone_service.queue_call(args)
                args.request_id = "outside"
                args.profile = root / "different/profile.json"
                with self.assertRaises(ValueError):
                    phone_service.queue_call(args)

    def test_incoming_number_is_unambiguous_and_requires_ringing(self):
        self.assertEqual(incoming_number("mCallState=1\nmCallIncomingNumber=+821000000001&01000000001"), "01000000001")
        self.assertEqual(incoming_number("mCallState=1\nmCallIncomingNumber=01000000001&01000000002"), "")
        self.assertEqual(incoming_number("mCallState=1\nmCallIncomingNumber="), "")
        self.assertIsNone(incoming_number("mCallState=2\nmCallIncomingNumber=01000000001"))

    def test_caller_resolution_waits_for_late_id_and_ignores_idle_sim_and_old_event(self):
        ring = "Phone Id=0\nmCallState=1\nmCallIncomingNumber=****\nPhone Id=1\nmCallState=0\nmCallIncomingNumber=01000000002"
        event = "Row: 0 state=RINGING, number=+82-10-0000-0001, age_ms="
        adb = AsyncMock(side_effect=[event + "24000", ring] * 5 + [event + "100"])
        with patch("phone_voice_test.asyncio.sleep", new_callable=AsyncMock):
            phone = asyncio.run(identify_caller(adb, ring, time.monotonic()))
        self.assertEqual(phone, ("01000000001", "single"))
        self.assertEqual(adb.await_count, 11)

        conflict = ring.replace("****", "01000000003")
        self.assertEqual(asyncio.run(identify_caller(AsyncMock(return_value=event + "2"), conflict, time.monotonic(), 0)), ("", "unknown"))
        lost = AsyncMock(side_effect=["", "mCallState=0"])
        with patch("phone_voice_test.asyncio.sleep", new_callable=AsyncMock):
            self.assertEqual(asyncio.run(identify_caller(lost, ring, time.monotonic())), (None, "ended"))
        unknown, mode = asyncio.run(identify_caller(AsyncMock(return_value=""), ring, time.monotonic(), 0))
        self.assertEqual(unknown, "")
        self.assertEqual(mode, "unknown")
        self.assertIsNone(caller_principal({"authorizedCallers": [{"phone": "01000000002", "authority": "owner"}]}, unknown))

    def test_single_ring_with_two_candidates_uses_fresh_android_caller(self):
        ring = "Phone Id=0\nmCallState=1\nmCallIncomingNumber=01000000001&01000000002\nPhone Id=1\nmCallState=0\n"
        local = "01000000002"
        def check(number, expected, registry=ring, age=20):
            event = f"Row: 0 state=RINGING, number={number}, age_ms={age}"
            got = asyncio.run(identify_caller(AsyncMock(return_value=event), registry, time.monotonic(), 0, local_phone=local))
            self.assertEqual(got, expected)
        check("01000000001", ("01000000001", "peer_and_local"))
        check("01000000001", ("01000000001", "name_only"), ring.replace(local, "01000000003"))
        check("01000000003", ("", "unknown"))
        check("", ("", "unknown"))
        check("01000000001", ("", "unknown"), age=25000)
        check("01000000001", ("", "unknown"), ring.replace("mCallState=0", "mCallState=1"))

    def test_immediate_redial_is_distinct_from_call_waiting(self):
        self.assertTrue(phone_service.ringing_call("mCallState=1\nmCallState=0"))
        self.assertFalse(phone_service.ringing_call("mCallState=1\nmCallState=2"))
        self.assertFalse(phone_service.ringing_call(""))

    def test_answer_requires_ringing_exact_registered_number_and_no_active_call(self):
        registry = "mCallState=1\nmCallState=0\nmCallIncomingNumber=01000000001&01000000001\n"
        self.assertTrue(expected_incoming(registry, "01000000001"))
        self.assertFalse(expected_incoming(registry, "0100000000"))
        self.assertFalse(expected_incoming(registry.replace("State=0", "State=2"), "01000000001"))
        self.assertFalse(expected_incoming(registry.replace("State=1", "State=0"), "01000000001"))

    def test_full_transcript_keeps_incomplete_final_speech(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "call.jsonl"
            log = TranscriptLog(path)
            log.record({"method": "thread/realtime/transcript/delta", "params": {"role": "user", "delta": "끝부분"}})
            log.close()
            self.assertIn("[종료 시 미완료 인식] 상대: 끝부분", path.with_suffix(".md").read_text(encoding="utf-8"))

    def test_authority_uses_registered_number_not_claimed_name(self):
        person = {"name": "권한시험", "phone": "01000000001", "authority": "owner"}
        profile = {"allowPcTasks": True, "authorizedCallers": [person]}
        self.assertEqual(caller_principal(profile, "01000000001"), person)
        self.assertIsNone(caller_principal(profile, "권한시험"))
        self.assertIsNone(caller_principal(profile, "01000000002"))

    def test_owner_and_external_calls_both_keep_the_delivery_purpose(self):
        brief = {"opening": "전달할 시험 문장", "instructions": "승인된 시험 용건"}
        for principal in ({"authority": "owner"}, None):
            context = call_context("01000000001", "시험님", principal, brief)
            self.assertIn(brief["opening"], context)
            self.assertIn(brief["instructions"], context)
            self.assertEqual("대상과 할 일이 분명하면 되묻지 말고" in context, bool(principal))
            self.assertIn("등록된 지시자로 확인됨" if principal else "권한은 없음", context)
        self.assertNotIn(brief["opening"], call_context("01000000001", "시험님", None, None))

    def test_wait_for_an_answer_applies_after_brief_for_all_callers(self):
        brief = {"opening": "언제가 편하세요?", "instructions": "용건을 전하면 짧게 마무리하세요."}
        for incoming in (True, False):
            for principal in (None, {"authority": "owner"}):
                for purpose in (brief, None):
                    with self.subTest(incoming=incoming, principal=bool(principal), brief=bool(purpose)):
                        context = call_context("", "선생님", principal, purpose, incoming=incoming)
                        rule = context.index("제이가 질문하면")
                        if purpose:
                            self.assertLess(context.index(purpose["instructions"]), rule)
                        self.assertIn("끊긴 말은 답변이 아닙니다", context[rule:])
                        self.assertIn("상대가 답변을 사양하거나 먼저 끊자고 하면", context[rule:])

    def test_external_recipient_must_be_one_contact_and_one_number(self):
        contact = {"id": "test", "name": "연결시험", "aliases": [], "phones": ["01000000001"]}
        self.assertEqual(named_recipient({"contacts": [contact]}, "연결시험"), contact)
        with self.assertRaises(ValueError):
            named_recipient({"contacts": [contact, dict(contact, id="other")]}, "연결시험")
        with self.assertRaises(ValueError):
            named_recipient({"contacts": [dict(contact, phones=["01000000001", "01000000002"])]}, "연결시험")

    def test_unique_mobile_is_preferred_without_changing_saved_numbers(self):
        contact = {"id": "test", "name": "연결시험", "aliases": [],
                   "phones": ["0511234567", "+82-10-0000-0001", "01000000001"]}
        selected = named_recipient({"contacts": [contact]}, "연결시험")
        self.assertEqual(selected["phones"], ["01000000001"])
        self.assertEqual(len(contact["phones"]), 3)
        for contacts in ([contact, dict(contact, id="other")],
                         [dict(contact, phones=["0511234567", "021234567"])],
                         [dict(contact, phones=["01000000001", "01000000002", "0511234567"])]):
            with self.assertRaises(ValueError):
                named_recipient({"contacts": contacts}, "연결시험")

    def test_queue_discards_old_audio_instead_of_accumulating_delay(self):
        queue = asyncio.Queue(maxsize=2)
        for value in (b"old", b"recent", b"newest"):
            fresh_frame(queue, value)
        self.assertEqual([queue.get_nowait(), queue.get_nowait()], [b"recent", b"newest"])

    def test_signed_pcm_minimum_is_detected(self):
        self.assertEqual(peak(b"\x00\x80\xff\x7f"), 32768)
        self.assertEqual(peak(bytes(640)), 0)

    def test_wrong_channel_count_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            filename = pathlib.Path(directory) / "wrong.wav"
            with wave.open(str(filename), "wb") as output:
                output.setparams((2, 2, 16000, 0, "NONE", "not compressed"))
            with self.assertRaises(ValueError):
                ClipTrack(filename)

    def test_missing_or_active_sim_state_is_not_idle(self):
        self.assertFalse(idle_call(""))
        self.assertFalse(idle_call("mCallState=0\nmCallState=2"))
        self.assertTrue(idle_call("mCallState=0\nmCallState=0"))

    def test_transcript_is_readable_before_session_ends_without_audio_or_secrets(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "transcript.jsonl"
            log = TranscriptLog(path)
            log.record({"method": "thread/realtime/transcript/delta", "params": {"role": "user", "delta": "말하면 멈춰", "unused": "not-saved"}})
            log.record({"method": "thread/realtime/outputAudio/delta", "params": {"data": "not-saved"}})
            log.record({"method": "thread/realtime/transcript/done", "params": {"role": "user", "text": "제가 말하면 멈춰 주세요."}})
            lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([line["kind"] for line in lines], ["delta", "done"])
            self.assertEqual(lines[-1]["text"], "제가 말하면 멈춰 주세요.")
            self.assertNotIn("not-saved", path.read_text(encoding="utf-8"))
            log.close()
            with self.assertRaises(FileExistsError):
                TranscriptLog(path)


class RpcTests(unittest.IsolatedAsyncioTestCase):
    async def test_automated_answer_is_missed_call_even_with_carrier_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            receipt = pathlib.Path(folder) / "carrier.json"
            phone_service.save(receipt, {"phase": "ended", "direction": "outgoing", "automated_answer_detected": True,
                "end_reason": "automated_answer", "input_frames": 100, "output_frames": 100,
                "call_state_after": ["0"], "caller_phone": "01000000001", "addressee": "시험님"})
            process = SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b'{"id":"no-answer-carrier","state":"Sent"}', b"")))
            with patch.object(phone_service.asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as spawn:
                await phone_service.send_unanswered_sms(pathlib.Path(folder) / "profile.json", receipt)
                self.assertEqual(spawn.await_count, 2)
                self.assertEqual(json.loads(receipt.with_suffix(".callback-sms.json").read_text(encoding="utf-8"))["status"], "sent")

    async def test_unanswered_sms_sends_approved_text_once_and_queries_same_id(self):
        with tempfile.TemporaryDirectory() as folder:
            receipt = pathlib.Path(folder) / "test-call.json"
            phone_service.save(receipt, {"phase": "ended", "direction": "outgoing", "unanswered_outgoing": True,
                "call_state_after": ["0", "0"], "caller_phone": "01000000001", "addressee": "시험 변호사님"})
            async def process(*args, **kwargs):
                body = json.dumps({"id": args[args.index("-RequestId") + 1], "state": "Sent"}).encode()
                return SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(body, b"")))
            with patch.object(phone_service.asyncio, "create_subprocess_exec", AsyncMock(side_effect=process)) as spawn:
                await phone_service.send_unanswered_sms(pathlib.Path(folder) / "profile.json", receipt)
                await phone_service.send_unanswered_sms(pathlib.Path(folder) / "profile.json", receipt)
                self.assertEqual(spawn.await_count, 2)
                first, second = [call.args for call in spawn.await_args_list]
                self.assertIn("send-sms", first)
                self.assertIn("message", second)
                self.assertEqual(first[first.index("-RequestId") + 1], second[second.index("-RequestId") + 1])
                text = first[first.index("-Text") + 1]
                self.assertIn("시험 변호사님, 안녕하세요. 사용자님의 비서 제이입니다.", text)
                self.assertNotIn("AI", text)
                self.assertEqual(json.loads(receipt.with_suffix(".callback-sms.json").read_text(encoding="utf-8"))["status"], "sent")

    async def test_unanswered_sms_excludes_incoming_connected_active_and_generic_timeouts(self):
        with tempfile.TemporaryDirectory() as folder:
            receipt = pathlib.Path(folder) / "call.json"
            base = {"phase": "ended", "direction": "outgoing", "unanswered_outgoing": True,
                    "call_state_after": ["0", "0"], "caller_phone": "01000000001", "addressee": "시험님"}
            for changed in ({"direction": "incoming"}, {"unanswered_outgoing": False, "end_reason": "TimeoutError"},
                            {"input_frames": 1}, {"output_frames": 1}, {"call_state_after": ["2", "0"]},
                            {"call_state_after": []}, {"phase": "dial_requested"}):
                phone_service.save(receipt, dict(base, **changed))
                with patch.object(phone_service.asyncio, "create_subprocess_exec", AsyncMock()) as spawn:
                    await phone_service.send_unanswered_sms(pathlib.Path(folder) / "profile.json", receipt)
                    spawn.assert_not_awaited()
                    self.assertFalse(receipt.with_suffix(".callback-sms.json").exists())

    async def test_unanswered_sms_lost_send_response_is_queried_not_resent(self):
        with tempfile.TemporaryDirectory() as folder:
            receipt = pathlib.Path(folder) / "call.json"
            phone_service.save(receipt, {"phase": "ended", "direction": "outgoing", "unanswered_outgoing": True,
                "call_state_after": ["0"], "caller_phone": "01000000001", "addressee": "시험님"})
            sent = SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b"broken response", b"")))
            found = SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b'{"id":"no-answer-call","state":"Sent"}', b"")))
            with patch.object(phone_service.asyncio, "create_subprocess_exec", AsyncMock(side_effect=[sent, found])) as spawn:
                await phone_service.send_unanswered_sms(pathlib.Path(folder) / "profile.json", receipt)
                await phone_service.send_unanswered_sms(pathlib.Path(folder) / "profile.json", receipt)
                self.assertEqual(spawn.await_count, 2)
                self.assertEqual(json.loads(receipt.with_suffix(".callback-sms.json").read_text(encoding="utf-8"))["status"], "sent")

    async def test_unanswered_sms_unknown_delivery_retains_claim_without_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            receipt = pathlib.Path(folder) / "call.json"
            phone_service.save(receipt, {"phase": "ended", "direction": "outgoing", "unanswered_outgoing": True,
                "call_state_after": ["0"], "caller_phone": "01000000001", "addressee": "시험님"})
            with patch.object(phone_service.asyncio, "create_subprocess_exec", AsyncMock(side_effect=OSError())) as spawn:
                await phone_service.send_unanswered_sms(pathlib.Path(folder) / "profile.json", receipt)
                await phone_service.send_unanswered_sms(pathlib.Path(folder) / "profile.json", receipt)
                self.assertEqual(spawn.await_count, 2)
                self.assertEqual(json.loads(receipt.with_suffix(".callback-sms.json").read_text(encoding="utf-8"))["status"], "unconfirmed")

    async def test_service_routes_callback_receipt_before_call_report_only_when_enabled(self):
        for enabled in (False, True):
            with tempfile.TemporaryDirectory() as folder:
                root = pathlib.Path(folder)
                profile = root / "profile.json"
                phone_service.save(profile, profile_fixture(unansweredCallSms=enabled))
                (root / "requests").mkdir()
                phone_service.save(root / "requests/test.pending.json", {"request_id": "test", "contact_name": "시험", "brief": str(root / "brief.json")})
                reported = asyncio.Event()
                order = []
                async def fake_run(args):
                    phone_service.save(args.receipt, {"phase": "ended"})
                    raise TimeoutError()
                async def callback(*args):
                    order.append("callback")
                async def report(*args):
                    order.append("report")
                    reported.set()
                async def process(*args, **kwargs):
                    body = b"mCallState=0\nmCallState=0" if args[0] == "adb" else b'{"gateway":"unavailable"}'
                    return SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(body, b"")))
                with patch.object(phone_service, "run", fake_run), patch.object(phone_service, "send_unanswered_sms", callback), patch.object(phone_service, "report_call", report), patch.object(phone_service.asyncio, "create_subprocess_exec", process):
                    service = asyncio.create_task(phone_service.listen(SimpleNamespace(profile=profile, codex="unused")))
                    try:
                        await asyncio.wait_for(reported.wait(), 3)
                        self.assertEqual(order, ["callback", "report"] if enabled else ["report"])
                    finally:
                        service.cancel()
                        await asyncio.gather(service, return_exceptions=True)

    async def test_phone_microphone_checks_actual_state_and_rejects_failed_control(self):
        adb = AsyncMock(side_effect=["Result: Bundle[{previous=false, muted=false}]",
            "Result: Bundle[{previous=false, muted=true}]", "Result: Bundle[{muted=false, previous=true}]"])
        original = await phone_microphone(adb)
        self.assertFalse(original)
        self.assertTrue(await phone_microphone(adb, True))
        self.assertFalse(await phone_microphone(adb, original))
        self.assertEqual(adb.call_args.args[-2:], ("--arg", "false"))
        for value in ("SecurityException: not allowed", "Result: Bundle[{muted=false}]"):
            with self.assertRaises(RuntimeError):
                await phone_microphone(AsyncMock(return_value=value), True)
        invalid = AsyncMock()
        with self.assertRaises(ValueError):
            await phone_microphone(invalid, "true")
        invalid.assert_not_called()

    async def test_next_incoming_call_starts_while_previous_cleanup_is_pending(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            profile = root / "profile.json"
            profile.write_text(json.dumps(profile_fixture()), encoding="utf-8")
            started = []
            second_started, hold_cleanup = asyncio.Event(), asyncio.Event()

            async def fake_run(args):
                started.append(args.receipt)
                if len(started) == 1:
                    args.on_state({"phase": "phone_released"})
                    await second_started.wait()
                    args.on_state({"phase": "phone_released"})
                else:
                    args.on_state({"phase": "bridged"})
                    second_started.set()
                await hold_cleanup.wait()

            async def fake_process(*args, **kwargs):
                body = b"mCallState=1\nmCallState=0" if args[0] == "adb" else b'{"gateway":"unavailable"}'
                return SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(body, b"")))

            with patch.object(phone_service, "run", fake_run), patch.object(phone_service, "report_call", AsyncMock(return_value="sent")), patch.object(phone_service.asyncio, "create_subprocess_exec", fake_process):
                service = asyncio.create_task(phone_service.listen(SimpleNamespace(profile=profile, codex="unused")))
                try:
                    await asyncio.wait_for(second_started.wait(), 3)
                    await asyncio.sleep(.05)
                    state = json.loads((root / "service-state.json").read_text(encoding="utf-8"))
                    self.assertEqual(len(started), 2)
                    self.assertFalse(hold_cleanup.is_set())
                    self.assertEqual(state["voice"], "bridged")
                    self.assertFalse(state["phone_available"])
                    self.assertEqual(state["finishing_calls"], 1)
                finally:
                    service.cancel()
                    await asyncio.gather(service, return_exceptions=True)

    async def test_call_cleanup_does_not_wait_forever_for_inherited_child_pipe(self):
        process = SimpleNamespace(stdout=asyncio.StreamReader(), returncode=None,
            terminate=Mock(), wait=AsyncMock(side_effect=TimeoutError()), _transport=SimpleNamespace(close=Mock()))
        rpc = Rpc(process)
        self.assertTrue(await rpc.close())
        process.terminate.assert_called_once()
        process._transport.close.assert_called_once()
        self.assertTrue(rpc.reader.done())

    async def test_progress_recovers_after_one_speech_request_timeout(self):
        progress = WorkProgress()
        rpc = SimpleNamespace(request=AsyncMock(side_effect=[TimeoutError(), {}, asyncio.CancelledError()]))
        metrics = {}
        with patch.object(progress, "next_notice", return_value="확인 중이에요."), patch("voice_work.asyncio.sleep", AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await progress.speak_while_working(rpc, "test", metrics)
        self.assertEqual(len(metrics["progress_notices"]), 1)
        self.assertEqual(rpc.request.await_count, 3)

    async def test_app_report_waits_without_running_model_when_app_is_closed(self):
        with patch.object(app_report.os, "listdir", return_value=[]), patch.object(app_report.asyncio, "create_subprocess_exec", AsyncMock()) as spawn:
            result = await app_report.send_report("00000000-0000-4000-8000-000000000001", "시험")
            self.assertEqual(result["status"], "waiting_for_app")
            spawn.assert_not_awaited()

    async def test_event_route_does_not_retry_unknown_or_accepted_delivery(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = {"voiceThreadId": "00000000-0000-4000-8000-000000000001"}
            for name, expected in (("accepted", "sent"), ("unknown", "unconfirmed"), ("rejected", "rejected")):
                event = pathlib.Path(folder) / (name + ".json")
                event.write_text("{}", encoding="utf-8")
                with patch.object(phone_service, "send_report", AsyncMock(return_value={"status": expected})) as spawn:
                    self.assertEqual(await phone_service.dispatch_event("codex", profile, event), expected)
                    self.assertEqual(await phone_service.dispatch_event("codex", profile, event), expected)
                    spawn.assert_awaited_once()

    async def test_unfinished_pc_work_in_the_existing_call_report_only(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = {"voiceThreadId": "00000000-0000-4000-8000-000000000001"}
            for authority in ("owner", "conversation_only"):
                receipt = pathlib.Path(folder) / (authority + ".json")
                phone_service.save(receipt, {"phase": "ended", "caller_authority": authority,
                    "turns": {"done": "completed", "open": "inProgress"}})
                with patch.object(phone_service, "send_report", AsyncMock(return_value={"status": "sent"})) as send:
                    self.assertEqual(await phone_service.report_call("codex", profile, receipt), "sent")
                    self.assertEqual(await phone_service.report_call("codex", profile, receipt), "sent")
                    send.assert_awaited_once()
                    event = json.loads(receipt.with_suffix(".report-pending.json").read_text(encoding="utf-8"))
                    self.assertEqual(event.get("unfinished_pc_turns", []), ["open"] if authority == "owner" else [])
                    self.assertEqual("unfinished_pc_turns" in send.await_args.args[1], authority == "owner")
                    if authority == "owner":
                        self.assertIn("채팅 재승인을 조건으로 삼지 말고", send.await_args.args[1])
                        self.assertIn("최신 보류·취소", send.await_args.args[1])

    async def test_abnormal_call_end_still_reports_but_idle_refresh_does_not(self):
        with tempfile.TemporaryDirectory() as folder:
            receipt = pathlib.Path(folder) / "call.json"
            with patch.object(phone_service, "dispatch_event", AsyncMock(return_value="queued")) as route:
                phone_service.save(receipt, {"phase": "closed", "input_frames": 0})
                self.assertIsNone(await phone_service.report_call("codex", {}, receipt))
                route.assert_not_awaited()
                phone_service.save(receipt, {"phase": "ended", "input_frames": 20, "end_reason": "ConnectionError"})
                phone_service.save(receipt.with_suffix(".callback-sms.json"), {"status": "sent"})
                self.assertEqual(await phone_service.report_call("codex", {}, receipt), "queued")
                event = json.loads(receipt.with_suffix(".report-pending.json").read_text())
                self.assertEqual(event["event"], "call_ended")
                self.assertEqual(event["callback_sms_receipt"], str(receipt.with_suffix(".callback-sms.json")))

    async def test_idle_backend_exit_wakes_event_consumer_for_recovery(self):
        stdout = asyncio.StreamReader()
        rpc = Rpc(SimpleNamespace(stdout=stdout))
        stdout.feed_eof()
        await rpc.reader
        event = await asyncio.wait_for(rpc.events.get(), 1)
        self.assertEqual(event["method"], "thread/realtime/error")

    async def test_server_request_with_same_id_does_not_complete_client_request(self):
        stdout = asyncio.StreamReader()
        rpc = Rpc(SimpleNamespace(stdout=stdout))
        future = asyncio.get_running_loop().create_future()
        rpc.pending[1] = future
        stdout.feed_data(b'{"id":1,"method":"item/tool/call","params":{}}\n')
        event = await asyncio.wait_for(rpc.events.get(), 1)
        self.assertEqual(event["method"], "item/tool/call")
        self.assertFalse(future.done())
        stdout.feed_eof()
        await rpc.reader
        with self.assertRaisesRegex(RuntimeError, "Codex 연결 종료"):
            await future


class ProgressTests(unittest.TestCase):
    def test_notice_requires_actual_running_work_and_stops_on_completion(self):
        progress = WorkProgress()
        self.assertIsNone(progress.next_notice(100))
        progress.observe({"method": "turn/started", "params": {"turn": {"id": "work"}}}, 100)
        self.assertIsNone(progress.next_notice(101))
        self.assertIn("확인", progress.next_notice(101.5))
        self.assertIsNone(progress.next_notice(104))
        progress.observe({"method": "turn/completed", "params": {"turn": {"id": "work", "status": "failed"}}}, 106)
        self.assertIsNone(progress.next_notice(120))

    def test_notice_waits_while_either_person_is_speaking(self):
        progress = WorkProgress("등록 사용자님")
        progress.observe({"method": "turn/started", "params": {"turn": {"id": "work"}}}, 0)
        progress.last_user = 5
        self.assertIsNone(progress.next_notice(5.5))
        progress.last_assistant = 6
        self.assertIsNone(progress.next_notice(7))
        self.assertTrue(progress.next_notice(7.5).startswith("등록 사용자님,"))

    def test_old_completion_does_not_cancel_new_work(self):
        progress = WorkProgress()
        for turn_id in ("old", "new"):
            progress.observe({"method": "turn/started", "params": {"turn": {"id": turn_id}}}, 0)
        progress.observe({"method": "turn/completed", "params": {"turn": {"id": "old"}}}, 1)
        self.assertIsNotNone(progress.next_notice(3))
        progress.observe({"method": "thread/realtime/closed", "params": {}}, 4)
        self.assertIsNone(progress.next_notice(10))


if __name__ == "__main__":
    unittest.main()
