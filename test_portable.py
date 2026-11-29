import asyncio
import json
import pathlib
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from settings import load_profile, personalize
from phone_voice_test import caller_principal
from phone_service import dispatch_event
import phone_request

ROOT = pathlib.Path(__file__).parent


def sample():
    value = json.loads((ROOT / 'profile.example.json').read_text(encoding='utf-8'))
    value.update(serial='TEST123', expectedModel='TESTMODEL', ownerPhone='01000000001', assistantPhone='01000000002')
    return value


class PortableTests(unittest.TestCase):
    def test_sample_requires_new_user_configuration_and_never_enables_phone_actions(self):
        value = json.loads((ROOT / 'profile.example.json').read_text(encoding='utf-8'))
        self.assertFalse(value['autoAnswer'])
        self.assertFalse(value['monitorSms'])
        self.assertFalse(value['allowPcTasks'])
        self.assertFalse(value['dedicatedDevice'])
        with self.assertRaises(ValueError):
            load_profile(ROOT / 'profile.example.json')

    def test_profile_rejects_nonlocal_api_model_tool_injection_and_summary_loop(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / 'profile.json'
            for changes in ({'apiBase': 'https://example.com'}, {'apiBase': 'http://user:pass@127.0.0.1:8080'},
                            {'incomingModel': {'features.shell_tool': True}}, {'autoAnswer': 'false'},
                            {'ownerInboundSummarySms': {'enabled': True}, 'assistantPhone': '01000000001'}):
                value = sample(); value.update(changes)
                path.write_text(json.dumps(value), encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_profile(path)
            path.write_text(json.dumps(sample()), encoding='utf-8')
            self.assertEqual(load_profile(path)['serial'], 'TEST123')

    def test_owner_work_requires_explicit_setting_and_exact_normalized_number(self):
        value = sample()
        person = {'name': '시험 사용자', 'title': '시험님', 'phone': '+821000000001', 'authority': 'owner'}
        value['authorizedCallers'] = [person]
        self.assertIsNone(caller_principal(value, '01000000001'))
        value['allowPcTasks'] = True
        self.assertEqual(caller_principal(value, '01000000001'), person)
        self.assertIsNone(caller_principal(value, '01000000002'))

    def test_owner_and_assistant_names_are_user_settings(self):
        self.assertEqual(personalize('사용자님의 비서 제이', {'ownerTitle':'시험님','assistantName':'가나다'}), '시험님의 비서 가나다')

    def test_handoff_claim_prevents_duplicate_dispatch_even_when_result_unknown(self):
        async def run():
            with tempfile.TemporaryDirectory() as folder:
                path = pathlib.Path(folder) / 'profile.json'
                value = sample(); value['voiceThreadId'] = '00000000-0000-4000-8000-000000000001'
                path.write_text(json.dumps(value), encoding='utf-8')
                with patch.object(phone_request, 'send_report', AsyncMock(side_effect=OSError())) as send:
                    request = {'request_id': 'test-only', 'instruction': '합성 시험. 실제 발신 없음.'}
                    result = await phone_request.send(path, request)
                    self.assertEqual(result['status'], 'unconfirmed')
                    with self.assertRaises(FileExistsError):
                        await phone_request.send(path, request)
                    self.assertEqual(send.await_count, 1)
        asyncio.run(run())

    def test_without_desktop_thread_reports_remain_local(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / 'test.json'
            path.write_text('{}', encoding='utf-8')
            with patch('phone_service.send_report', AsyncMock()) as send:
                self.assertEqual(asyncio.run(dispatch_event('unused', {}, path)), 'local_only')
                send.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()
