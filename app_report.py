# 설치된 공식 Codex 앱 MCP로 현재 대화에 사건을 보낸다. 모델을 따로 실행하지 않는다.
import asyncio
import json
import os
import pathlib
import subprocess
import uuid


async def send_report(thread_id, prompt):
    thread_id = str(uuid.UUID(thread_id))
    pipes = ["\\\\.\\pipe\\" + name for name in os.listdir("\\\\.\\pipe\\") if name.startswith("codex-app-tools-")]
    pipe = os.environ.get("CODEX_APP_TOOLS_PIPE_PATH")
    if pipe not in pipes:
        if len(pipes) != 1:
            return {"status": "waiting_for_app"}
        pipe = pipes[0]
    servers = list((pathlib.Path.home() / ".codex/plugins/cache/openai-bundled/codex-app-tools").glob("*/server.mjs"))
    if not servers:
        return {"status": "waiting_for_app"}
    server = max(servers, key=lambda path: path.stat().st_mtime)
    env = {**os.environ, "CODEX_APP_TOOLS_PIPE_PATH": pipe}
    process = await asyncio.create_subprocess_exec("node", str(server), env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW, limit=8 * 1024 * 1024)
    attempted = False

    async def request(request_id, method, params):
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        process.stdin.write((json.dumps(payload) + "\n").encode())
        await process.stdin.drain()
        async with asyncio.timeout(30):
            while line := await process.stdout.readline():
                value = json.loads(line)
                if value.get("id") == request_id:
                    return value
        raise ConnectionError("앱 보고 연결 종료")

    try:
        reply = await request(1, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "phone-report", "version": "1.0.0"}})
        if "error" in reply:
            return {"status": "rejected", "reason": reply["error"].get("message", "초기화 거절")}
        process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        await process.stdin.drain()
        attempted = True
        reply = await request(2, "tools/call", {"name": "send_message_to_thread",
            "arguments": {"hostId": "local", "threadId": thread_id, "prompt": prompt},
            "_meta": {"x-codex-turn-metadata": {"thread_id": thread_id}}})
        if "error" not in reply and not isinstance(reply.get("result", {}).get("content"), list):
            return {"status": "unconfirmed", "error": "unexpected_result"}
        if "error" in reply or reply.get("result", {}).get("isError"):
            return {"status": "rejected", "reason": str(reply.get("error", reply.get("result", {}).get("content", [])))[:600]}
        return {"status": "sent", "transport": "official_app_mcp"}
    except (TimeoutError, ConnectionError, ValueError, OSError) as error:
        return {"status": "unconfirmed" if attempted else "waiting_for_app", "error": type(error).__name__}
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 3)
        except TimeoutError:
            process.kill()
            await process.wait()
