"""다른 대화에서 설정된 전화비서 대화로 한 번만 요청을 전달한다."""
import argparse
import asyncio
import json
import pathlib
import re
import sys
from app_report import send_report
from settings import DEFAULT_PROFILE, load_profile


async def send(profile_path, request):
    profile = load_profile(profile_path)
    if not profile.get('voiceThreadId'):
        raise ValueError('보고받을 전화비서 대화 ID가 필요합니다.')
    request_id = request.get('request_id', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', request_id):
        raise ValueError('고유 요청 ID가 필요합니다.')
    if not isinstance(request.get('instruction'), str) or not request['instruction'].strip() or len(request['instruction']) > 20000:
        raise ValueError('원 요청 본문은 1~20000자여야 합니다.')
    folder = profile_path.parent / 'handoffs'
    folder.mkdir(exist_ok=True)
    receipt = folder / (request_id + '.json')
    value = {'request_id': request_id, 'status': 'dispatching', 'source': request.get('source', 'local'), 'instruction': request['instruction']}
    with receipt.open('x', encoding='utf-8') as output:
        json.dump(value, output, ensure_ascii=False)
    prompt = (f'전화 업무 요청 {request_id}. 개인 요청 파일 {receipt}와 {pathlib.Path(__file__).parent / "AGENTS.md"}를 읽으세요. '
              '원 지시 범위에서만 실행하고 이미 진행·완료·취소된 요청인지 먼저 확인하세요. 접수와 실제 발신 완료를 구분하세요.')
    try:
        result = await send_report(profile['voiceThreadId'], prompt)
    except Exception as error:
        result = {'status': 'unconfirmed', 'error': type(error).__name__}
    value.update(result)
    temporary = receipt.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(receipt)
    return {key: value[key] for key in ('request_id', 'status')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=pathlib.Path, default=DEFAULT_PROFILE)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('send')
    status = sub.add_parser('status')
    status.add_argument('request_id')
    args = parser.parse_args()
    if args.action == 'send':
        print(json.dumps(asyncio.run(send(args.profile, json.load(sys.stdin))), ensure_ascii=False))
    else:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', args.request_id):
            raise ValueError('요청 ID 형식 오류')
        value = json.loads((args.profile.parent / 'handoffs' / (args.request_id + '.json')).read_text(encoding='utf-8'))
        print(json.dumps({key: value.get(key) for key in ('request_id', 'status')}, ensure_ascii=False))
