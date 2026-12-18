"""WebSocket client to the hennessy bot on the home server. Reconnects forever."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Awaitable, Callable

import websockets

log = logging.getLogger("gsm.bot")

PROTOCOL_VERSION = 1
MessageHandler = Callable[[dict], Awaitable[None]]


class BotLink:
    def __init__(self, url: str, token: str, on_message: MessageHandler,
                 status_provider: Callable[[], dict]) -> None:
        self.url = url
        self.token = token
        self._on_message = on_message
        self._status = status_provider
        self._ws = None
        self._stop = asyncio.Event()
        self._last_status: str = ""

    @property
    def connected(self) -> bool:
        return self._ws is not None

    async def send(self, msg: dict) -> bool:
        ws = self._ws
        if ws is None:
            return False
        try:
            await ws.send(json.dumps(msg, ensure_ascii=False))
            return True
        except websockets.ConnectionClosed:
            return False

    async def push_status(self, force: bool = False) -> None:
        msg = {"type": "status", **self._status()}
        text = json.dumps(msg, sort_keys=True)
        if force or text != self._last_status:
            if await self.send(msg):
                self._last_status = text

    async def run(self) -> None:
        delay = 2.0
        while not self._stop.is_set():
            try:
                async with websockets.connect(self.url, open_timeout=10, ping_interval=20,
                                              max_size=2**20) as ws:
                    await ws.send(json.dumps({"type": "hello", "v": PROTOCOL_VERSION,
                                              "role": "companion", "token": self.token}))
                    reply = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                    if reply.get("type") != "hello.ok":
                        log.error("bot refused the connection: %s", reply)
                        await asyncio.sleep(30)
                        continue
                    self._ws = ws
                    delay = 2.0
                    log.info("connected to bot at %s", self.url)
                    await self.push_status(force=True)
                    heartbeat = asyncio.create_task(self._heartbeat())
                    try:
                        async for raw in ws:
                            try:
                                msg = json.loads(raw)
                            except json.JSONDecodeError:
                                continue
                            if isinstance(msg, dict):
                                await self._on_message(msg)
                    finally:
                        heartbeat.cancel()
                        self._ws = None
            except (OSError, asyncio.TimeoutError, websockets.WebSocketException) as e:
                log.warning("bot link: %s (retrying in %.0f s)", e, delay)
            except websockets.ConnectionClosed:
                pass
            if not self._stop.is_set():
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(5)
            await self.push_status(force=True)

    def stop(self) -> None:
        self._stop.set()
