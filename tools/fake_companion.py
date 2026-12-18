"""Stand-in for the companion app: talks to the in-game plugin without TTS or Discord.

Run it, start the game, then type commands:
    play <wav> <text...>         queue a call with that WAV and subtitle text
    caller <name>                caller name for the next calls (default: Sweet)
    cancel <id>                  cancel a queued/ringing/active call
    status                       print the last status the plugin sent
    quit

Example:
    python -I tools/fake_companion.py
    > play "C:\\path\\to\\modloader\\gsm-sa\\test_call.wav" This is a local test.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shlex
import sys
import uuid


class FakeCompanion:
    def __init__(self) -> None:
        self.writer: asyncio.StreamWriter | None = None
        self.last_status: dict | None = None
        self.caller = "Sweet"

    async def handle_plugin(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.writer is not None:
            print("! second plugin connection refused")
            writer.close()
            return
        self.writer = writer
        print("* plugin connected")
        try:
            while line := await reader.readline():
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    print("! bad line:", line[:200])
                    continue
                if msg.get("type") == "status":
                    if msg != self.last_status:
                        print("< status", json.dumps({k: v for k, v in msg.items() if k != "type"}))
                    self.last_status = msg
                else:
                    print("<", json.dumps(msg, ensure_ascii=False))
        finally:
            print("* plugin disconnected (game closed?)")
            self.writer = None
            self.last_status = None

    def send(self, msg: dict) -> None:
        if self.writer is None:
            print("! plugin not connected")
            return
        self.writer.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
        print(">", json.dumps(msg, ensure_ascii=False))

    def command(self, line: str) -> bool:
        try:
            parts = shlex.split(line, posix=False)
        except ValueError as e:
            print("!", e)
            return True
        if not parts:
            return True
        cmd, args = parts[0].lower(), parts[1:]
        if cmd == "quit":
            return False
        if cmd == "status":
            print(json.dumps(self.last_status, indent=2) if self.last_status else "no status yet")
        elif cmd == "caller" and args:
            self.caller = " ".join(args)
        elif cmd == "cancel" and args:
            self.send({"type": "cancel", "id": args[0]})
        elif cmd == "play" and len(args) >= 2:
            wav = os.path.abspath(args[0].strip('"'))
            if not os.path.isfile(wav):
                print("! no such file:", wav)
                return True
            self.send({
                "type": "play",
                "id": uuid.uuid4().hex[:8],
                "wav_path": wav,
                "caller_label": self.caller,
                "text": " ".join(args[1:]),
                "subs": [],          # empty: the plugin spreads the text over the audio
                "deadline_ms": 600_000,
                "delete_after": False,
            })
        else:
            print(__doc__)
        return True


async def main(port: int) -> None:
    fc = FakeCompanion()
    server = await asyncio.start_server(fc.handle_plugin, "127.0.0.1", port)
    print(f"* waiting for the plugin on 127.0.0.1:{port} (start the game)")
    loop = asyncio.get_running_loop()
    async with server:
        while True:
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if not line or not fc.command(line.strip()):
                break


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=42169)
    asyncio.run(main(p.parse_args().port))
