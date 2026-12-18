# Local voice packs

Each directory contains a voice manifest, `voice.toml`. The directory name is the voice ID accepted by `--voice` and sent to the bot. The public manifests contain labels and reference filenames. Add only local reference audio you have permission to use. Keep recordings, game audio, transcripts, generated speech, and conditioning caches private.

~~~toml
display_name = "Example caller"
subtitle_name = "Example caller"
refs = ["ref_01.wav", "ref_02.wav"]
language = "en"
~~~

Put reference WAVs next to the manifest. For best results use clean speech from one speaker with minimal music and background noise. Set `[tts] engine = "xtts"` in `companion/config.toml`, then render a line locally.

~~~powershell
.\companion\run_companion.bat --render-only "This is a voice test." --voice sweet
~~~

The command prints the generated file path. With the SAPI fallback enabled, missing or failed references use Windows speech.

## Optional local tools

If you have permission to use the source material, the extraction and labeling tools can build references locally. Set `GTA_SA_DIR` to the game directory or pass `--game` to both tools. The labeler uses the XTTS environment and fetches transcript metadata and audio event names on its first run. Generated indices, transcript caches, and extracted audio stay under `companion/_extracted/`.

~~~powershell
.\companion\.venv\Scripts\python.exe tools\extract_sfx.py
.\companion\.venv\Scripts\python.exe companion\scripts\label_speakers.py
.\companion\.venv\Scripts\python.exe companion\scripts\build_voices.py --list
.\companion\.venv\Scripts\python.exe companion\scripts\build_voices.py --only sweet
~~~

Inspect each generated `refs.md` and listen to the clips before use. Rebuilding a pack replaces its generated reference clips and conditioning cache. The optional Chatterbox backend uses `requirements-chatterbox.txt` in a separate Python environment because its dependencies differ from XTTS. See [third-party notices](../../THIRD_PARTY_NOTICES.md) for the upstream projects and model terms.
