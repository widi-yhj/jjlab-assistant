"""실제 설정 명령과 모의 계정·기기로 처음 설치할 때의 경계를 확인한다."""
import asyncio
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import venv
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import doctor
import phone_service
from phone_voice_test import caller_principal
from settings import load_profile
from test_portable import sample

ROOT = pathlib.Path(__file__).parent


class InstallTests(unittest.TestCase):
    def test_real_configuration_keeps_arrays_and_preserves_last_valid_profile(self):
        with tempfile.TemporaryDirectory(prefix='phone install ') as folder:
            root = pathlib.Path(folder)
            source, private = root / '소스 copy', root / '개인 설정'
            source.mkdir(); private.mkdir()
            for name in ('configure.ps1', 'settings.py'):
                shutil.copyfile(ROOT / name, source / name)
            venv.EnvBuilder(with_pip=False).create(source / '.venv')
            profile = private / 'profile.json'
            profile.write_text((ROOT / 'profile.example.json').read_text(encoding='utf-8'), encoding='utf-8')
            command = ['pwsh', '-NoProfile', '-File', str(source / 'configure.ps1'),
                       '-ProfilePath', str(profile), '-Serial', 'TEST123', '-ExpectedModel', 'TESTMODEL',
                       '-OwnerTitle', '시험님', '-OwnerPhone', '01000000001', '-AssistantPhone', '01000000002']
            def configure(*args):
                return subprocess.run(command + list(args), capture_output=True, timeout=30)
            result = configure('-AllowPcTasks')
            self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', errors='replace'))
            value = load_profile(profile)
            self.assertIsInstance(value['authorizedCallers'], list)
            self.assertEqual(caller_principal(value, value['ownerPhone'])['authority'], 'owner')
            self.assertEqual(configure().returncode, 0)
            self.assertEqual(load_profile(profile)['authorizedCallers'], [])
            before = profile.read_bytes()
            self.assertNotEqual(configure('-VoiceThreadId', 'not-a-thread-id').returncode, 0)
            self.assertEqual(profile.read_bytes(), before)
            self.assertGreaterEqual(len(list(private.glob('profile.json.*.bak'))), 2)

    def test_malformed_owner_list_is_rejected_before_first_call(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / 'profile.json'
            for callers in (None, {'phone': '01000000001'}, ['owner']):
                value = sample(); value['authorizedCallers'] = callers
                path.write_text(json.dumps(value), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'authorizedCallers'):
                    load_profile(path)

    def test_build_rejects_private_keys_inside_source_before_running_tools(self):
        for script, args in (
                ('build.ps1', ['-DataDir', str(ROOT / 'private-key-test')]),
                ('caller/build.ps1', ['-Output', str(ROOT / 'build'), '-KeyStore', str(ROOT / 'private-key-test' / 'key.jks')])):
            result = subprocess.run(['pwsh', '-NoProfile', '-File', str(ROOT / script),
                                     '-JavaHome', 'MISSING_TEST_JDK', '-Sdk', 'MISSING_TEST_SDK', *args],
                                    capture_output=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('서명키', result.stderr.decode('utf-8', errors='replace'))
            self.assertFalse((ROOT / 'private-key-test').exists())

    def test_doctor_rejects_directory_and_command_wrapper(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = pathlib.Path(folder) / 'profile.json'
            profile.write_text(json.dumps(sample()), encoding='utf-8')
            wrapper = pathlib.Path(folder) / 'codex.cmd'; wrapper.touch()
            for candidate in (folder, str(wrapper)):
                checks = doctor.inspect(profile, codex=candidate)
                self.assertFalse(next(item for item in checks if item['check'] == 'Codex')['ok'])


class InstallAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_reporting_retries_without_sms_and_never_reads_sms(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder); path = root / 'profile.json'
            value = sample(); value.update(inboxSince='2026-01-01T00:00:00Z', voiceThreadId='00000000-0000-4000-8000-000000000001')
            path.write_text(json.dumps(value), encoding='utf-8')
            event = root / 'call.report-pending.json'
            event.write_text('{}', encoding='utf-8')
            event.with_suffix('.route.json').write_text('{"status":"waiting_for_app"}', encoding='utf-8')
            reported, calls = asyncio.Event(), []
            async def send(*args):
                reported.set()
                return {'status': 'sent'}
            async def process(*args, **kwargs):
                calls.append(args)
                return SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b'mCallState=0', b'')))
            with patch.object(phone_service, 'send_report', send), patch.object(phone_service.asyncio, 'create_subprocess_exec', process):
                service = asyncio.create_task(phone_service.listen(SimpleNamespace(profile=path, codex='unused')))
                try:
                    await asyncio.wait_for(reported.wait(), 3)
                    self.assertTrue(all(command[0] == 'adb' for command in calls))
                    self.assertEqual(json.loads(event.with_suffix('.route.json').read_text())['status'], 'sent')
                finally:
                    service.cancel(); await asyncio.gather(service, return_exceptions=True)

    async def test_backend_check_uses_only_read_calls_and_does_not_print_account(self):
        profile = sample()
        process = SimpleNamespace(stdin=SimpleNamespace(write=Mock(), drain=AsyncMock()))
        replies = [{}, {'account': {'type': 'chatgpt', 'email': 'private-test@example.invalid'}},
                   {'data': [{'model': profile['incomingModel']['model']}, {'model': profile['outgoingModel']['model']}], 'nextCursor': None},
                   {'voices': {'v3': [profile['voice']]}}]
        rpc = SimpleNamespace(request=AsyncMock(side_effect=replies), close=AsyncMock())
        with patch.object(doctor.asyncio, 'create_subprocess_exec', AsyncMock(return_value=process)), patch('voice_probe.Rpc', return_value=rpc):
            checks = await doctor.inspect_backend(profile, 'test-codex.exe')
        self.assertTrue(all(item['ok'] for item in checks))
        self.assertEqual([call.args[0] for call in rpc.request.await_args_list],
                         ['initialize', 'account/read', 'model/list', 'thread/realtime/listVoices'])
        self.assertNotIn('private-test', json.dumps(checks))
        rpc.close.assert_awaited_once()

    async def test_backend_rejects_unsupported_v3_and_closes_on_error(self):
        profile = sample()
        process = SimpleNamespace(stdin=SimpleNamespace(write=Mock(), drain=AsyncMock()))
        for last in ({'voices': {'v2': [profile['voice']]}}, RuntimeError('private diagnostic')):
            rpc = SimpleNamespace(request=AsyncMock(side_effect=[{}, {'account': None}, {'data': [], 'nextCursor': None}, last]), close=AsyncMock())
            with patch.object(doctor.asyncio, 'create_subprocess_exec', AsyncMock(return_value=process)), patch('voice_probe.Rpc', return_value=rpc):
                checks = await doctor.inspect_backend(profile, 'test-codex.exe')
            self.assertFalse(checks[-1]['ok'])
            self.assertNotIn('private diagnostic', json.dumps(checks))
            rpc.close.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
