<div align="center">

# gsm-sa

Discord calls on CJ's phone in Grand Theft Auto: San Andreas.

[![Windows](https://img.shields.io/badge/platform-Windows-0078D4)](#requirements)
[![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)](#companion)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

</div>

Use `/call` in Discord to send a message to CJ. His phone rings when the game can accept a call. Pick up to hear the message with subtitles, or let it ring out. The Windows companion can synthesize a character-style voice locally from reference clips you have permission to use. It also supports Windows speech synthesis for setup and testing.

## Architecture

| Component | Responsibility |
| --- | --- |
| [Hennessy](https://github.com/ponkis/hennessy) | Discord slash commands, permissions, cooldowns, and call queue |
| [Companion](companion/gsm_companion/) | Connects to the bot over WebSocket, renders speech, applies the phone filter, and times subtitles |
| [ASI plugin](plugin/src/) | Connects to the companion over loopback TCP and handles in-game ringing, input, playback, and subtitles |

The [protocol reference](docs/protocol.md) describes both links. [tools/](tools/) contains smoke tests and utilities. [companion/scripts/](companion/scripts/) contains optional local voice-pack tools.

## Requirements

- Windows, the classic PC release of GTA San Andreas **1.0 US**, an ASI loader, and ModLoader. SA-MP and the Definitive Edition are unsupported.
- Visual Studio 2026 or Build Tools with Desktop development with C++ and Win32 support to build the ASI.
- 64-bit Python 3.12 and Windows PowerShell for the companion. Voice cloning can use the CPU or a supported NVIDIA GPU.
- A Hennessy checkout with GSM support, currently on its `dev` branch, or a bot implementing the [WebSocket protocol](docs/protocol.md#bot--companion-websocket).

## Setup

### Plugin

From the repository root in PowerShell, clone and generate the tested [plugin-sdk](https://github.com/DK22Pac/plugin-sdk) revision.

~~~powershell
git clone https://github.com/DK22Pac/plugin-sdk.git
git -C plugin-sdk checkout 15f15b60bbf74c106e1b496ff92c98764abf4605
$env:PLUGIN_SDK_DIR = (Resolve-Path .\plugin-sdk).Path
& "$env:PLUGIN_SDK_DIR\tools\premake\premake5.exe" vs2026 "--file=$env:PLUGIN_SDK_DIR\tools\premake\premake5.lua"
~~~

Open `plugin-sdk\plugin_sa\Plugin_SA.vcxproj` and build **Release | Win32**. This produces `plugin-sdk\output\lib\Plugin.lib`. Then build and install the mod from the repository root.

~~~powershell
$env:GTA_SA_DIR = 'C:\path\to\GTA San Andreas'
.\plugin\build.cmd
~~~

With `GTA_SA_DIR` set, the script installs to `modloader\gsm-sa\` and preserves an existing `gsm-sa.ini`. For a build only, run with `GTA_SA_DIR` unset. The ASI is in `plugin\build\gsm-sa.asi`. The plugin has a built-in ringtone and can also play a local `ring.wav` from its install folder.

### Companion

Start with Windows voices to check setup without downloading a model.

~~~powershell
py -3.12 -m venv companion\.venv
.\companion\.venv\Scripts\python.exe -m pip install -r companion\requirements-sapi.txt
Copy-Item .\companion\config.example.toml .\companion\config.toml
~~~

Set `[bot] url` to `ws://<bot-host>:8765/gsm` and `[bot] token` to the bot's `GSM_TOKEN`. Keep the shared token in the local config files. Plain `ws://` is for a trusted private network. Use `wss://` through a TLS reverse proxy if the connection crosses an untrusted network.

Run `.\companion\run_companion.bat` before starting the game. For optional game-driven startup, set `[Companion] Command` in the installed `gsm-sa.ini` to the absolute path of that launcher. With the default `--exit-with-game` argument, the companion exits 20 seconds after the game disconnects.

### Discord bot

For Hennessy, follow its bot setup and add the following to its local `.env`. Restart the bot after editing the file. `GSM_TOKEN` is a separate secret from the Discord bot token.

~~~dotenv
GSM_TOKEN=<long random shared secret>
GSM_PORT=8765
~~~

Use `/call message [character] [language]` to place a call, `/callstatus` to see the connection and queue, and `/calladmin pause|resume|skip|clear` to manage calls as a bot admin.

### Local voice cloning

Install [PyTorch and TorchAudio 2.8.0](https://pytorch.org/get-started/previous-versions/) into the companion environment. For an NVIDIA CUDA 12.6 setup, run the following from the repository root. For CPU, use the PyTorch `cpu` index in the first command and set `[tts] device = "cpu"`.

~~~powershell
.\companion\.venv\Scripts\python.exe -m pip install torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu126
.\companion\.venv\Scripts\python.exe -m pip install -r companion\requirements.txt
~~~

Set `[tts] engine = "xtts"` and prepare at least one [local voice pack](companion/voices/README.md). Run the companion manually for the first model download so you can review the [Coqui Public Model License](https://huggingface.co/coqui/XTTS-v2/blob/main/LICENSE.txt) and respond to Coqui's prompt. XTTS-v2 and its outputs are subject to that model license. Voices without references can fall back to Windows speech.

## In-game controls

| Control | Action |
| --- | --- |
| Tab by default | Answer a ringing call |
| Enter/exit vehicle control on foot, or Tab in a vehicle | Hang up |
| Shift+F9 | Toggle Discord calls |
| Ctrl+Shift+T | Play a local test call from `test_call.wav` |

A call waits while CJ is busy, including during cutscenes, swimming, or mission dialogue. See `gsm-sa.log` next to the installed plugin for the current blocking reason.

## Local checks

Use the example config to check Windows speech synthesis independently of your bot settings.

~~~powershell
Push-Location companion
.\.venv\Scripts\python.exe -m gsm_companion --config config.example.toml --render-only "This is a test call."
.\.venv\Scripts\python.exe -m gsm_companion --config config.example.toml --no-bot --say "This is a local call."
Pop-Location
~~~

For the ASI-only smoke test, generate a synthetic test WAV in the installed mod directory, then press Ctrl+Shift+T with a save loaded.

~~~powershell
powershell.exe -File .\tools\make_test_wav.ps1 -OutDir "$env:GTA_SA_DIR\modloader\gsm-sa"
~~~

For a bot-to-companion integration check with a simulated game, install `aiohttp` into the companion environment, close the running companion, then run `.\companion\.venv\Scripts\python.exe -I tools\e2e_check.py --hennessy ..\hennessy` from the repository root. The check uses Windows speech synthesis and the GSM link from that Hennessy checkout.

## License and assets

The original gsm-sa source is [MIT licensed](LICENSE). [Third-party notices](THIRD_PARTY_NOTICES.md) cover dependencies and model terms.

Game files, original dialogue and transcripts, voice recordings, model weights, and generated audio belong outside the public repository. The bundled voice manifests contain character labels and reference filenames. This is an unofficial fan project.
