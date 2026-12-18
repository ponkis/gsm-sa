"""Local TCP server the in-game plugin connects to (127.0.0.1, newline-delimited JSON)."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Awaitable, Callable

log = logging.getLogger("gsm.game")

UpdateHandler = Callable[[dict], Awaitable[None]]
StatusHandler = Callable[[], Awaitable[None]]


class GameLink:
    def __init__(self, port: int, on_update: UpdateHandler, on_status_change: StatusHandler) -> None:
        self.port = port
        self._on_update = on_update
        self._on_status_change = on_status_change
        self._writer: asyncio.StreamWriter | None = None
        self.status: dict = {}
        self.plugin_version = ""
        self._server: asyncio.base_events.Server | None = None

    @property
    def connected(self) -> bool:
        return self._writer is not None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", self.port)
        log.info("waiting for the game plugin on 127.0.0.1:%d", self.port)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def send(self, msg: dict) -> bool:
        w = self._writer
        if w is None:
            return False
        try:
            w.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
            await w.drain()
        except OSError:
            return False
        return True

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._writer is not None:
            log.warning("second plugin connection refused")
            writer.close()
            return
        self._writer = writer
        log.info("game plugin connected")
        try:
            while line := await reader.readline():
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    log.warning("bad line from plugin: %r", line[:200])
                    continue
                if not isinstance(msg, dict):
                    continue
                kind = msg.get("type")
                if kind == "hello":
                    self.plugin_version = str(msg.get("version", ""))
                    log.info("plugin %s (protocol v%s)", self.plugin_version, msg.get("v"))
                elif kind == "status":
                    changed = {k: v for k, v in msg.items() if k != "paused"} != {
                        k: v for k, v in self.status.items() if k != "paused"}
                    self.status = msg
                    if changed:
                        await self._on_status_change()
                elif kind == "update":
                    await self._on_update(msg)
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()
            self._writer = None
            self.status = {}
            log.info("game plugin disconnected (game closed?)")
            await self._on_status_change()
