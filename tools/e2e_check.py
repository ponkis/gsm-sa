"""End-to-end check of everything except Discord and the game itself:

    bot GsmLink (from the hennessy repo)  <-WS->  real companion  <-TCP->  fake plugin

It queues a call like /call would, lets the real companion render it (Windows voices,
no GPU needed), and has a fake plugin "answer" it. Run with the companion's venv:

    companion\\.venv\\Scripts\\python.exe -I tools\\e2e_check.py --hennessy C:\\path\\to\\hennessy
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOT_PORT, GAME_PORT = 18766, 42199


async def fake_plugin(log: list[str], seen: dict) -> None:
    """Acts like gsm-sa.asi: connects to the companion and answers every call."""
    while True:
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", GAME_PORT)
            break
        except OSError:
            await asyncio.sleep(0.3)

    def send(msg: dict) -> None:
        writer.write((json.dumps(msg) + "\n").encode())

    state = "idle"

    def status() -> None:
        send({"type": "status", "game": "ingame", "mod_enabled": True, "paused": False, "state": state,
              "call_id": "", "queue": 0, "block": "none"})

    send({"type": "hello", "v": 1, "plugin": "fake", "version": "test"})
    status()
    while line := await reader.readline():
        msg = json.loads(line)
        log.append("plugin got " + msg["type"])
        if msg["type"] != "play":
            continue
        seen["play"] = msg
        seen["wav_existed"] = Path(msg["wav_path"]).is_file()
        for st in ("waiting", "ringing", "answered"):
            state = st if st != "answered" else "talking"
            send({"type": "update", "id": msg["id"], "state": st})
            status()
            await writer.drain()
            await asyncio.sleep(3.0 if st == "answered" else 0.2)
        Path(msg["wav_path"]).unlink(missing_ok=True)  # the real plugin deletes it (delete_after)
        state = "idle"
        send({"type": "update", "id": msg["id"], "state": "ended", "reason": "completed", "talk_ms": 3000})
        status()
        await writer.drain()


async def main(hennessy: Path) -> int:
    # gsm_link.py has no package imports; load it alone so the bot's other deps aren't needed
    import importlib.util

    spec = importlib.util.spec_from_file_location("gsm_link", hennessy / "src" / "hennessy" / "gsm_link.py")
    gsm_link = importlib.util.module_from_spec(spec)
    sys.modules["gsm_link"] = gsm_link  # dataclasses look the module up while decorating
    spec.loader.exec_module(gsm_link)
    GsmLink = gsm_link.GsmLink

    link = GsmLink(token="e2e-token", host="127.0.0.1", port=BOT_PORT, global_cooldown=0)
    states: list[str] = []

    async def on_update(t):
        states.append(f"{t.user_name}:" + (t.state if t.state != "ended" else f"ended:{t.reason}"))

    link.on_update = on_update
    await link.start()

    temp_dir = tempfile.TemporaryDirectory(prefix="gsm-e2e-")
    tmp = Path(temp_dir.name)
    cfg = tmp / "config.toml"
    cfg.write_text(
        f'[bot]\nurl = "ws://127.0.0.1:{BOT_PORT}/gsm"\ntoken = "e2e-token"\n'
        f'[game]\nport = {GAME_PORT}\n[tts]\nengine = "sapi"\nfallback_to_sapi = true\n'
        f'[calls]\ndir = "{(tmp / "calls").as_posix()}"\n', encoding="utf-8")
    companion = subprocess.Popen(
        [sys.executable, "-m", "gsm_companion", "--config", str(cfg)], cwd=ROOT / "companion",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    plugin_log: list[str] = []
    seen: dict = {}
    plugin = asyncio.create_task(fake_plugin(plugin_log, seen))
    ok = True
    try:
        end = time.time() + 30
        while time.time() < end and not (link.online and link.status.get("game") == "ingame"):
            await asyncio.sleep(0.2)
        print("companion online, game ingame:", link.online, link.status.get("game"), "voices:",
              [v["id"] for v in link.voices])
        r = link.try_enqueue(user_id=1, user_name="first", text="Ey CJ, ¿qué pasa? Test from Discord.",
                             voice_id=None, lang="auto")
        r2 = link.try_enqueue(user_id=2, user_name="second", text="Hey CJ, it's me again. Second call.",
                              voice_id=None, lang="auto")
        print("enqueue:", r.error or f"ok as {r.ticket.voice_name}", "/", r2.error or f"ok as {r2.ticket.voice_name}")
        end = time.time() + 90
        while time.time() < end and not (r2.ticket and r2.ticket.state == "ended"):
            await asyncio.sleep(0.2)
        print("bot saw states:", states)
        play = seen.get("play", {})
        print("last play:", {k: play.get(k) for k in ("caller_label", "text", "deadline_ms", "delete_after")})
        print("subs:", play.get("subs"))
        prefetched = ("second:preparing" in states and "first:ended:completed" in states
                      and states.index("second:preparing") < states.index("first:ended:completed"))
        print("second voice made while the first call was in progress:", prefetched)
        ok = (bool(r.ticket) and r.ticket.reason == "completed" and bool(r2.ticket)
              and r2.ticket.reason == "completed" and seen.get("wav_existed") and bool(play.get("subs"))
              and prefetched)
    finally:
        plugin.cancel()
        companion.terminate()
        out, _ = companion.communicate(timeout=10)
        await link.stop()
        temp_dir.cleanup()
    if not ok:
        print("---- companion log ----\n" + out)
    print("E2E", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--hennessy", type=Path, default=Path(os.environ.get(
        "HENNESSY_DIR", str(ROOT.parent / "hennessy"))))
    args = p.parse_args()
    if not (args.hennessy / "src" / "hennessy" / "gsm_link.py").is_file():
        p.error("point --hennessy to a Hennessy checkout with the gsm link")
    raise SystemExit(asyncio.run(main(args.hennessy)))
