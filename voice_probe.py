# PC 오디오 장치를 열지 않고 Codex 실시간 음성의 연결과 첫 응답 지연을 시험한다.
import argparse
import asyncio
import json
import pathlib
import struct
import subprocess
import time
import wave
from fractions import Fraction

import av
from aiortc import AudioStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from transcript import TranscriptLog
from voice_work import BACKEND_CONFIG, BACKEND_INSTRUCTIONS, WorkProgress, voice_instructions

VOICE = "haetsal"


class Rpc:
    def __init__(self, process):
        self.process = process
        self.pending = {}
        self.events = asyncio.Queue()
        self.sequence = 0
        self.reader = asyncio.create_task(self.read())

    async def read(self):
        while line := await self.process.stdout.readline():
            try:
                value = json.loads(line)
            except ValueError:
                continue
            future = self.pending.get(value.get("id"))
            if not value.get("method") and future is not None and not future.done():
                future.set_result(value)
            elif value.get("method"):
                await self.events.put(value)
        for future in self.pending.values():
            if not future.done():
                future.set_exception(RuntimeError("Codex 연결 종료"))
        await self.events.put({"method": "thread/realtime/error", "params": {"message": "Codex 연결 종료"}})

    async def request(self, method, params):
        self.sequence += 1
        request_id = self.sequence
        future = asyncio.get_running_loop().create_future()
        self.pending[request_id] = future
        self.process.stdin.write((json.dumps({"id": request_id, "method": method, "params": params}) + "\n").encode())
        await self.process.stdin.drain()
        try:
            response = await asyncio.wait_for(future, 30)
            if "error" in response:
                raise RuntimeError(response["error"].get("message", "요청 실패"))
            return response["result"]
        finally:
            self.pending.pop(request_id, None)

    async def close(self):
        if self.process.returncode is None:
            self.process.terminate()
        forced = False
        try:
            await asyncio.wait_for(self.process.wait(), 3)
        except TimeoutError:
            # Windows 자식 도구가 상속한 파이프 때문에 종료 대기가 끝나지 않을 수 있다.
            self.process._transport.close()
            forced = True
        self.reader.cancel()
        await asyncio.gather(self.reader, return_exceptions=True)
        return forced


def peak(pcm):
    return max((abs(x[0]) for x in struct.iter_unpack("<h", pcm)), default=0)


def numeric_usage(value):
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, dict):
        return {key: result for key, item in value.items() if (result := numeric_usage(item)) is not None}
    return None


class ClipTrack(AudioStreamTrack):
    def __init__(self, filename):
        super().__init__()
        with wave.open(str(filename), "rb") as source:
            if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 16000):
                raise ValueError("시험 WAV는 16 kHz·16 bit·모노여야 합니다.")
            self.clip = source.readframes(source.getnframes())
        self.ready = asyncio.Event()
        self.origin = None
        self.sent = 0
        self.position = 0
        self.last_voice = None
        self.ended = None

    async def recv(self):
        if self.origin is None:
            self.origin = time.monotonic()
        await asyncio.sleep(max(0, self.origin + self.sent / 16000 - time.monotonic()))
        pcm = bytes(640)
        if self.ready.is_set() and self.position < len(self.clip):
            pcm = self.clip[self.position:self.position + 640].ljust(640, b"\0")
            self.position += 640
            if peak(pcm) > 300:
                self.last_voice = time.monotonic()
            if self.position >= len(self.clip):
                self.ended = time.monotonic()
        frame = av.AudioFrame(format="s16", layout="mono", samples=320)
        frame.planes[0].update(pcm)
        frame.sample_rate = 16000
        frame.pts = self.sent
        frame.time_base = Fraction(1, 16000)
        self.sent += 320
        return frame


async def probe(args):
    clip = ClipTrack(args.input)
    progress = WorkProgress()
    process = await asyncio.create_subprocess_exec(
        args.codex, "app-server", "--stdio", stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    rpc = Rpc(process)
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    pc.addTrack(clip)
    channel = pc.createDataChannel("oai-events")
    connected = asyncio.Event()
    metrics = {"connected": False, "voice": VOICE, "output_samples": 0, "output_peak": 0,
               "first_audio_after_input_ms": None, "events": {}, "tools": [], "transcripts": [],
               "data_events": {}, "timing": [], "realtime_usage": []}
    seen_timing = set()

    def timing(name):
        if name not in seen_timing:
            seen_timing.add(name)
            metrics["timing"].append({"event": name, "monotonic": time.monotonic()})

    @channel.on("message")
    def data_message(raw):
        try:
            event = json.loads(raw)
        except (ValueError, TypeError):
            return
        kind = event.get("type", "unknown")
        metrics["data_events"][kind] = metrics["data_events"].get(kind, 0) + 1
        timing("data:" + kind)
        if kind == "session.usage.updated":
            metrics["realtime_usage"].append({"at_ms": time.time_ns() // 1_000_000, "counts": numeric_usage(event)})
    consumers = []
    thread_id = None
    started = False
    transcript = None
    output = wave.open(str(args.output), "wb")
    output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))

    @pc.on("connectionstatechange")
    async def connection_state():
        print(json.dumps({"connection": pc.connectionState}), flush=True)
        if pc.connectionState == "connected":
            metrics["connected"] = True
            connected.set()

    @pc.on("track")
    def track(remote):
        async def consume():
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
            while True:
                frame = await remote.recv()
                for converted in resampler.resample(frame):
                    pcm = bytes(converted.planes[0])[:converted.samples * 2]
                    output.writeframesraw(pcm)
                    level = peak(pcm)
                    if level > 300:
                        progress.last_assistant = time.monotonic()
                    metrics["output_peak"] = max(metrics["output_peak"], level)
                    metrics["output_samples"] += converted.samples
                    if level > 300 and clip.ended and clip.last_voice and metrics["first_audio_after_input_ms"] is None:
                        metrics["first_audio_after_input_ms"] = round((time.monotonic() - clip.last_voice) * 1000)
                        timing("output_audio")
        consumers.append(asyncio.create_task(consume()))

    try:
        transcript = TranscriptLog(args.output.with_suffix(".transcript.jsonl"))
        await rpc.request("initialize", {"clientInfo": {"name": "phone_assistant_voice_probe", "version": "0.1"}, "capabilities": {"experimentalApi": True}})
        process.stdin.write(b'{"method":"initialized"}\n')
        await process.stdin.drain()
        thread_params = {"cwd": str(pathlib.Path(__file__).parent),
            "sandbox": "read-only", "approvalPolicy": "never",
            "config": dict(BACKEND_CONFIG), "developerInstructions": BACKEND_INSTRUCTIONS}
        if args.thread_id:
            thread_params["threadId"] = args.thread_id
        else:
            thread_params["ephemeral"] = True
        result = await rpc.request("thread/resume" if args.thread_id else "thread/start", thread_params)
        thread_id = result["thread"]["id"]
        metrics["thread_id"] = thread_id
        metrics["backend"] = {key: result.get(key) for key in ("model", "reasoningEffort")}
        print(json.dumps({"thread_id": thread_id, "voice": VOICE, "test": "synthetic"}), flush=True)
        offer = await pc.createOffer()
        await pc.setLocalDescription(offer)
        await rpc.request("thread/realtime/start", {"threadId": thread_id, "outputModality": "audio", "version": "v3",
            "voice": VOICE, "includeStartupContext": False, "delegationAckFiller": True,
            "initialItems": [{"role": "developer", "text": voice_instructions(progress.addressee)}],
            "transport": {"type": "webrtc", "sdp": pc.localDescription.sdp}})
        started = True
        async with asyncio.timeout(40):
            while True:
                event = await rpc.events.get()
                transcript.record(event)
                if event["method"] == "thread/realtime/error":
                    raise RuntimeError(event["params"].get("message", "실시간 세션 실패"))
                if event["method"] == "thread/realtime/sdp":
                    await pc.setRemoteDescription(RTCSessionDescription(sdp=event["params"]["sdp"], type="answer"))
                    break
        await asyncio.wait_for(connected.wait(), 25)
        await asyncio.sleep(1)
        clip.ready.set()
        consumers.append(asyncio.create_task(progress.speak_while_working(rpc, thread_id, metrics)))
        deadline = time.monotonic() + len(clip.clip) / 32000 + (90 if args.work_test else 15)
        while time.monotonic() < deadline:
            try:
                event = await asyncio.wait_for(rpc.events.get(), .1)
            except TimeoutError:
                continue
            method = event["method"]
            transcript.record(event)
            progress.observe(event, time.monotonic())
            if method.startswith("thread/realtime/transcript/"):
                timing(event["params"].get("role", "unknown") + ":" + method.rsplit("/", 1)[-1])
            elif method in ("turn/started", "turn/completed"):
                timing(method)
            metrics["events"][method] = metrics["events"].get(method, 0) + 1
            item = event.get("params", {}).get("item", {})
            if method in ("item/started", "item/completed") and item.get("type") in ("commandExecution", "mcpToolCall", "webSearch"):
                metrics["tools"].append({"event": method, "item": item})
            if method == "thread/realtime/transcript/done":
                metrics["transcripts"].append(event["params"])
            if method == "thread/realtime/error":
                raise RuntimeError(event["params"].get("message", "음성 세션 오류"))
    finally:
        metrics["rtc_stats"] = [{key: getattr(stat, key) for key in
            ("type", "kind", "jitter", "roundTripTime", "packetsLost", "packetsReceived") if hasattr(stat, key)}
            for stat in (await pc.getStats()).values() if stat.type in ("inbound-rtp", "remote-inbound-rtp")]
        if clip.last_voice:
            metrics["timing"] = [{"event": item["event"],
                "after_input_ms": round((item["monotonic"] - clip.last_voice) * 1000)} for item in metrics["timing"]]
        if started:
            try:
                await asyncio.wait_for(rpc.request("thread/realtime/stop", {"threadId": thread_id}), 8)
                await asyncio.sleep(.3)
            except Exception:
                metrics["stop_acknowledged"] = False
        await pc.close()
        if transcript:
            while not rpc.events.empty():
                transcript.record(rpc.events.get_nowait())
            transcript.close()
        for task in consumers:
            task.cancel()
        await asyncio.gather(*consumers, return_exceptions=True)
        output.close()
        metrics["backend_pipe_cleanup_forced"] = await rpc.close()
        args.output.with_suffix(".json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in metrics.items() if key not in ("tools", "transcripts")}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="화면·PC 마이크·스피커 없이 Codex 음성 시험")
    parser.add_argument("--codex", required=True)
    parser.add_argument("--input", required=True, type=pathlib.Path)
    parser.add_argument("--output", required=True, type=pathlib.Path)
    parser.add_argument("--work-test", action="store_true", help="합성 검색·PC 조회의 실행 결과를 기다린다")
    parser.add_argument("--thread-id", help="사용자가 만든 통화 전용 대화. 다른 작업이 끝난 뒤 연결한다")
    asyncio.run(probe(parser.parse_args()))
