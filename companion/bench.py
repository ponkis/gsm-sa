"""TTS bake-off: per voice, synthesize a fixed English and Spanish line and log speed / VRAM.

    .venv\\Scripts\\python bench.py                      # xtts, every voice that has reference clips
    .venv\\Scripts\\python bench.py --engine chatterbox
    .venv\\Scripts\\python bench.py --voices sweet --runs 3
    .venv\\Scripts\\python bench.py --ref some_clip.wav   # ad-hoc voice from any clip(s)

Outputs go to bench_out/<engine>/: raw and phone-filtered WAVs, subtitle JSON, and results.csv.
Run it with the game open to see realistic numbers (the GPU is shared).
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from gsm_companion import audio_fx  # noqa: E402
from gsm_companion.lang import detect_lang  # noqa: E402
from gsm_companion.subtitles import make_subtitles  # noqa: E402
from gsm_companion.tts import get_engine  # noqa: E402
from gsm_companion.voices import Voice, load_voices  # noqa: E402

LINES = {
    "en": "Yo CJ, it's me. Listen, some fool from Discord wants to talk to you. "
          "Get back to the hood, we got business, alright?",
    "es": "Oye CJ, soy yo. Escucha, un tipo de Discord quiere hablar contigo. "
          "Vuelve al barrio, tenemos asuntos pendientes, ¿vale?",
}


def gpu_used_mb() -> int | None:
    """Whole-GPU memory in use (all processes, incl. the game) from nvidia-smi."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return None


def adhoc_voice(refs: list[Path]) -> Voice:
    refs = tuple(p.resolve() for p in refs)
    folder = HERE / "bench_out" / "_adhoc_voice"
    folder.mkdir(parents=True, exist_ok=True)
    return Voice(id="adhoc", display_name="Ad-hoc", subtitle_name="Caller", refs=refs, folder=folder)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", default="xtts", help="xtts | chatterbox | all")
    ap.add_argument("--voices", nargs="*", help="voice ids (default: all with clips)")
    ap.add_argument("--ref", nargs="*", type=Path, help="ad-hoc reference clip(s) instead of voice packs")
    ap.add_argument("--langs", nargs="*", default=["en", "es"])
    ap.add_argument("--runs", type=int, default=2, help="runs per line (first one includes warm-up)")
    ap.add_argument("--device", default=None)
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import torch

    if args.ref:
        voices = [adhoc_voice(args.ref)]
    else:
        allv = load_voices(only_ready=True)
        voices = [allv[v] for v in args.voices] if args.voices else list(allv.values())
    if not voices:
        print("No voice has reference clips yet. Add clips to voices/<id>/ (see voices/README.md) "
              "or pass --ref path/to/clip.wav", file=sys.stderr)
        return 1

    engines = ["xtts", "chatterbox"] if args.engine == "all" else [args.engine]
    rows = []
    for ename in engines:
        out_dir = HERE / "bench_out" / ename
        out_dir.mkdir(parents=True, exist_ok=True)
        cuda = torch.cuda.is_available() and args.device != "cpu"
        if cuda:
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
        gpu_before = gpu_used_mb()
        engine = get_engine(ename, device=args.device)
        t0 = time.perf_counter()
        engine.load()
        load_s = time.perf_counter() - t0
        load_vram = torch.cuda.max_memory_allocated() / 2**20 if cuda else 0
        print(f"[{ename}] loaded in {load_s:.1f} s, VRAM allocated {load_vram:.0f} MB "
              f"(GPU total in use before load: {gpu_before} MB)")

        for voice in voices:
            for lang in args.langs:
                text = LINES[lang]
                assert detect_lang(text) == lang, f"lang detector disagrees on the {lang} line"
                for run in range(args.runs):
                    if cuda:
                        torch.cuda.synchronize()
                        torch.cuda.reset_peak_memory_stats()
                    t0 = time.perf_counter()
                    wav, sr = engine.synthesize(text, lang, voice)
                    if cuda:
                        torch.cuda.synchronize()
                    gen_s = time.perf_counter() - t0
                    peak_mb = torch.cuda.max_memory_allocated() / 2**20 if cuda else 0
                    peak_res = torch.cuda.max_memory_reserved() / 2**20 if cuda else 0
                    gpu_total = gpu_used_mb()
                    dur = len(wav) / sr

                    t1 = time.perf_counter()
                    phone, psr = audio_fx.phone_filter(wav, sr)
                    fx_s = time.perf_counter() - t1
                    stem = f"{voice.id}_{lang}_run{run}"
                    audio_fx.write_wav(out_dir / f"{stem}_raw.wav", wav, sr)
                    path = audio_fx.write_wav(out_dir / f"{stem}_phone.wav", phone, psr)
                    subs = make_subtitles(text, int(len(phone) / psr * 1000))
                    (out_dir / f"{stem}_subs.json").write_text(json.dumps(subs, ensure_ascii=False, indent=1),
                                                              encoding="utf-8")
                    row = dict(engine=ename, voice=voice.id, lang=lang, run=run, gen_s=round(gen_s, 2),
                               audio_s=round(dur, 2), rtf=round(gen_s / dur, 2) if dur else None,
                               fx_ms=round(fx_s * 1000), peak_alloc_mb=round(peak_mb),
                               peak_reserved_mb=round(peak_res), gpu_total_mb=gpu_total,
                               load_s=round(load_s, 1), wav=str(path.relative_to(HERE)))
                    rows.append(row)
                    print(f"[{ename}] {voice.id:10s} {lang} run{run}: {gen_s:5.1f} s for {dur:4.1f} s audio "
                          f"(RTF {row['rtf']}), peak alloc {peak_mb:.0f} MB / reserved {peak_res:.0f} MB, "
                          f"GPU total {gpu_total} MB -> {path.name}")
        engine.unload()
        del engine

    res = HERE / "bench_out" / "results.csv"
    new = not res.exists()
    with open(res, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        if new:
            w.writeheader()
        w.writerows(rows)
    print(f"results appended to {res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
