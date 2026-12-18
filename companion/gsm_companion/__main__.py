"""gsm-sa companion for Discord calls and local voice synthesis.

    python -m gsm_companion                      normal mode (needs config.toml with the bot URL/token)
    python -m gsm_companion --exit-with-game     same, but quit when the game closes (used by auto-start)
    python -m gsm_companion --no-bot --say "Ey CJ" --voice sweet [--lang es]
                                                 one local test call, no Discord
    python -m gsm_companion --render-only "Hola CJ" --voice sweet
                                                 just write the WAV and print its path
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import random
import sys
import time
import uuid
from pathlib import Path

from .bot_link import BotLink
from .config import ROOT, CompanionConfig, load_config
from .game_link import GameLink
from .pipeline import Synthesizer

log = logging.getLogger("gsm")

MAX_CALLS = 2              # the call CJ is on + one whose voice is made in advance
EXIT_AFTER_GAME_S = 20     # --exit-with-game: grace period for a game restart


class Companion:
    def __init__(self, cfg: CompanionConfig, use_bot: bool = True, exit_with_game: bool = False) -> None:
        self.cfg = cfg
        self.synth = Synthesizer(cfg)
        self.game = GameLink(cfg.game_port, self.on_game_update, self.on_game_status)
        self.bot = BotLink(cfg.bot_url, cfg.bot_token, self.on_bot_message, self.status) if use_bot else None
        # id -> {id, stage: preparing|game, wav, cancelled}; insertion order = call order
        self.calls: dict[str, dict] = {}
        self.exit_with_game = exit_with_game
        self._game_seen = False
        self._quit = asyncio.Event()
        self._exit_timer: asyncio.Task | None = None
        self._engine_ready = False

    # -- status reported to the bot -----------------------------------------------------------
    def status(self) -> dict:
        g = self.game.status if self.game.connected else {}
        game = g.get("game", "menu") if self.game.connected else "offline"
        mod_enabled = bool(g.get("mod_enabled", False))
        plugin_state = g.get("state", "idle")
        preparing = any(c["stage"] == "preparing" for c in self.calls.values())
        in_game = [c for c in self.calls.values() if c["stage"] == "game"]
        busy = bool(self.calls) or plugin_state != "idle" or int(g.get("queue", 0)) > 0
        can_accept = (self._engine_ready and game == "ingame" and mod_enabled and not preparing
                      and len(self.calls) < MAX_CALLS and int(g.get("queue", 0)) == 0)
        return {
            "game": game,
            "mod_enabled": mod_enabled,
            "state": plugin_state if in_game or not preparing else "preparing",
            "busy": busy,
            "can_accept": can_accept,
            "paused": bool(g.get("paused", False)),
            "block": g.get("block", "none"),
            "call_id": in_game[0]["id"] if in_game else None,
            "voices": self.synth.voice_list(),
            "engine": self.synth.engine.name if self.synth.engine else "sapi",
            "loading": not self._engine_ready,
        }

    async def push_status(self) -> None:
        if self.bot:
            await self.bot.push_status()

    async def report(self, call_id: str, state: str, **extra) -> None:
        log.info("call %s: %s %s", call_id, state, extra or "")
        if self.bot:
            await self.bot.send({"type": "call.update", "id": call_id, "state": state, **extra})

    def _drop(self, call_id: str) -> None:
        call = self.calls.pop(call_id, None)
        if call and call.get("wav"):
            Path(call["wav"]).unlink(missing_ok=True)

    # -- bot -> companion -----------------------------------------------------------------------
    async def on_bot_message(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "call.offer":
            await self.start_call(msg)
        elif kind == "call.cancel":
            await self.cancel_call(str(msg.get("id", "")))

    async def start_call(self, offer: dict) -> None:
        call_id = str(offer.get("id") or uuid.uuid4().hex[:8])
        st = self.status()
        why = None
        if st["game"] != "ingame":
            why = "game_" + st["game"]
        elif not st["mod_enabled"]:
            why = "mod_disabled"
        elif not st["can_accept"]:
            why = "busy"
        if why:
            await self.report(call_id, "ended", reason="failed", detail=why)
            return

        voices = self.synth.usable_voices()
        voice_id = offer.get("voice") or (random.choice(voices).id if voices else "")
        voice = self.synth.voices.get(voice_id)
        self.calls[call_id] = {"id": call_id, "stage": "preparing", "wav": None, "cancelled": False}
        started = time.monotonic()
        await self.report(call_id, "preparing", voice=voice_id)
        await self.push_status()
        asyncio.create_task(self._prepare_and_play(call_id, offer, voice_id, voice, started))

    async def _prepare_and_play(self, call_id: str, offer: dict, voice_id: str, voice, started: float) -> None:
        try:
            rendered = await self.synth.render(str(offer.get("text", "")), voice_id, offer.get("lang"))
        except Exception as e:  # noqa: BLE001
            log.exception("render failed")
            self._drop(call_id)
            await self.report(call_id, "ended", reason="failed", detail=f"tts_error: {e}")
            await self.push_status()
            return

        call = self.calls.get(call_id)
        if call is None or call["cancelled"]:
            rendered.wav_path.unlink(missing_ok=True)
            self.calls.pop(call_id, None)
            await self.report(call_id, "ended", reason="cancelled")
            await self.push_status()
            return

        call["stage"], call["wav"] = "game", rendered.wav_path
        deadline_ms = int(offer.get("deadline_ms") or 600_000) - int((time.monotonic() - started) * 1000)
        # the plugin queues it if CJ is still on the previous call
        sent = await self.game.send({
            "type": "play",
            "id": call_id,
            "wav_path": str(rendered.wav_path),
            "caller_label": voice.subtitle_name if voice else voice_id or "Unknown",
            "text": str(offer.get("text", "")),
            "subs": rendered.subs,
            "deadline_ms": max(deadline_ms, 1000),
            "delete_after": True,
        })
        if not sent:
            self._drop(call_id)
            await self.report(call_id, "ended", reason="failed", detail="game_offline")
        await self.push_status()

    async def cancel_call(self, call_id: str) -> None:
        call = self.calls.get(call_id)
        if not call:
            return
        if call["stage"] == "preparing":
            call["cancelled"] = True  # handled when rendering finishes
        else:
            await self.game.send({"type": "cancel", "id": call_id})

    # -- game -> companion ----------------------------------------------------------------------
    async def on_game_update(self, msg: dict) -> None:
        call_id = str(msg.get("id", ""))
        state = str(msg.get("state", ""))
        extra = {k: msg[k] for k in ("reason", "talk_ms", "detail") if k in msg}
        if state == "ended":
            self._drop(call_id)
        await self.report(call_id, state, **extra)
        await self.push_status()

    async def on_game_status(self) -> None:
        if self.game.connected:
            self._game_seen = True
            if self._exit_timer:
                self._exit_timer.cancel()
                self._exit_timer = None
        else:
            for call_id in [c["id"] for c in self.calls.values() if c["stage"] == "game"]:
                self._drop(call_id)
                await self.report(call_id, "ended", reason="interrupted", detail="game_closed")
            if self.exit_with_game and self._game_seen and not self._exit_timer:
                self._exit_timer = asyncio.create_task(self._exit_later())
        await self.push_status()

    async def _exit_later(self) -> None:
        await asyncio.sleep(EXIT_AFTER_GAME_S)
        if not self.game.connected:
            log.info("game closed, exiting (--exit-with-game)")
            self._quit.set()

    # -- run ------------------------------------------------------------------------------------
    async def run(self, say: str | None = None, voice: str | None = None, lang: str | None = None) -> None:
        await self.game.start()
        tasks = [asyncio.create_task(self._quit.wait())]
        if self.bot:  # connect right away; can_accept stays false until the voice engine is ready
            tasks.append(asyncio.create_task(self.bot.run()))
        await self.synth.load()
        self._engine_ready = True
        await self.push_status()
        if say:
            tasks.append(asyncio.create_task(self._local_test(say, voice, lang)))
        log.info("companion running (voices: %s)", ", ".join(v["id"] for v in self.synth.voice_list()) or "none")
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in tasks:
            t.cancel()
        if self.bot:
            self.bot.stop()
        await self.game.stop()

    async def _local_test(self, text: str, voice: str | None, lang: str | None) -> None:
        log.info("local test: waiting until the game is loaded and Discord calls are on")
        while not self.status()["can_accept"]:
            await asyncio.sleep(1)
        await self.start_call({"id": "local-" + uuid.uuid4().hex[:6], "text": text, "voice": voice, "lang": lang})
        await asyncio.Event().wait()


def main() -> None:
    p = argparse.ArgumentParser(prog="gsm_companion", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", type=Path)
    p.add_argument("--no-bot", action="store_true", help="don't connect to Discord (local testing)")
    p.add_argument("--exit-with-game", action="store_true", help="quit once the game has been closed")
    p.add_argument("--say", help="queue one local test call with this text")
    p.add_argument("--render-only", metavar="TEXT", help="render TEXT to a WAV and exit")
    p.add_argument("--voice", help="voice id (folder name in voices/), default random")
    p.add_argument("--lang", choices=["auto", "en", "es"], default="auto")
    args = p.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    if not args.render_only and not _single_instance():
        print("The gsm-sa companion is already running.")
        return
    log_path = ROOT / "gsm-companion.log"
    if not args.render_only and log_path.exists():
        try:
            log_path.replace(ROOT / "gsm-companion.prev.log")  # keep the last session for debugging
        except OSError:
            pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(log_path, mode="a", encoding="utf-8")],
    )
    try:
        cfg = load_config(args.config)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    log.info("config: %s", cfg.source or "defaults")

    if args.render_only:
        synth = Synthesizer(cfg)

        async def render() -> None:
            await synth.load()
            voice = args.voice or (synth.usable_voices()[0].id if synth.usable_voices() else "")
            r = await synth.render(args.render_only, voice, args.lang)
            print(r.wav_path)
            for s in r.subs:
                print(f"  {s['start_ms']:>6}-{s['end_ms']:<6} {s['text']}")

        asyncio.run(render())
        return

    use_bot = not args.no_bot
    if use_bot and (not cfg.bot_url or cfg.bot_token in ("", "change-me")):
        p.error("set [bot] url and token in companion/config.toml, or use --no-bot")
    companion = Companion(cfg, use_bot=use_bot, exit_with_game=args.exit_with_game)
    try:
        asyncio.run(companion.run(args.say, args.voice, args.lang))
    except KeyboardInterrupt:
        pass
    log.info("companion stopped")
    logging.shutdown()
    os._exit(0)  # don't let a busy TTS/torch thread keep a zombie process alive


_instance_mutex = None


def _single_instance() -> bool:
    """One companion per PC: a second one would fight over the game port and the bot link."""
    global _instance_mutex
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _instance_mutex = kernel32.CreateMutexW(None, False, "Local\\GSM-SA-companion")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


if __name__ == "__main__":
    main()
