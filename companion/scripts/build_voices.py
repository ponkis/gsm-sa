"""Create voice packs from the speaker labels made by scripts/label_speakers.py.

For every character with enough clean, trusted lines it writes ``voices/<id>/``:
  ref_01.wav ...  ~30 s of that character's most typical clips (edges trimmed)
  voice.toml      display/subtitle name + refs (existing voice.toml settings are kept)
  refs.md         which game lines were used (gitignored)
and the full per-character list of labeled clips to ``_extracted/datasets/<id>.csv``.

    .venv\\Scripts\\python scripts\\build_voices.py                 # every character with >= 25 s
    .venv\\Scripts\\python scripts\\build_voices.py --only sweet ryder
    .venv\\Scripts\\python scripts\\build_voices.py --list          # show what would be built
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import tomllib
from collections import defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent.parent
EXTRACTED = HERE / "_extracted"
VOICES = HERE / "voices"
sys.path.insert(0, str(HERE))
from gsm_companion.audio_fx import trim_silence  # noqa: E402

NAMES = {
    "sweet": "Sweet", "bigsmoke": "Big Smoke", "ryder": "Ryder", "cesar": "Cesar", "kendl": "Kendl",
    "ogloc": "OG Loc", "catalina": "Catalina", "truth": "The Truth", "zero": "Zero", "woozie": "Woozie",
    "toreno": "Mike Toreno", "tenpenny": "Officer Tenpenny", "pulaski": "Officer Pulaski",
    "hernandez": "Officer Hernandez", "madddogg": "Madd Dogg", "jizzy": "Jizzy B.", "tbone": "T-Bone Mendez",
    "rosenberg": "Ken Rosenberg", "kentpaul": "Kent Paul", "maccer": "Maccer", "salvatore": "Salvatore Leone",
    "maria": "Maria", "ranfali": "Ran Fa Li", "bigbear": "Big Bear", "emmet": "Emmet", "denise": "Denise",
    "millie": "Millie", "jethro": "Jethro", "dwaine": "Dwaine", "bdup": "B Dup", "johnny": "Johnny Sindacco",
    "barbara": "Barbara", "helena": "Helena", "michelle": "Michelle", "katie": "Katie",
    "cj": "CJ",
}
SKIP = {"cj"}  # CJ is the one receiving the call


def load_rows() -> list[dict]:
    path = EXTRACTED / "speakers.csv"
    if not path.is_file():
        sys.exit("run scripts/label_speakers.py first")
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    for r in rows:
        r["dur"] = float(r["dur"])
        r["rate"] = int(r["rate"])
        r["sim_label"] = float(r["sim_label"]) if r["sim_label"] else 0.0
    return rows


def trusted(r: dict) -> bool:
    return r["label"] and r["source"] in ("text", "voice", "phone")


def candidates(rows: list[dict], spk: str, allow_narrowband: bool) -> list[dict]:
    out = [r for r in rows if trusted(r) and r["label"] == spk and 1.5 <= r["dur"] <= 10.0
           and (r["rate"] >= 11000 or allow_narrowband)]

    def score(r: dict) -> float:
        s = r["sim_label"]
        s += 0.03 if r["source"] == "text" else 0.0       # text + voice agree beats voice only
        s -= 0.03 if r["source"] == "phone" else 0.0      # bank-based guess
        s += 0.02 if 2.5 <= r["dur"] <= 7.0 else 0.0       # whole sentences, not grunts
        s -= 0.05 if r["rate"] < 11000 else 0.0            # phone-call banks are 8 kHz
        return s

    return sorted(out, key=score, reverse=True)


def clean_seconds(rows: list[dict], spk: str) -> float:
    return sum(r["dur"] for r in candidates(rows, spk, allow_narrowband=False))


def write_voice(spk: str, picks: list[dict], all_rows: list[dict]) -> float:
    vdir = VOICES / spk
    vdir.mkdir(parents=True, exist_ok=True)
    for old in list(vdir.glob("ref_*.wav")) + list(vdir.glob("*.pt")) + list(vdir.glob("chatterbox_ref.wav")):
        old.unlink()
    refs, total, md = [], 0.0, [f"# {NAMES.get(spk, spk)}: reference clips", "",
                                 "| file | source clip | label | sim | dur | subtitle |", "|---|---|---|---|---|---|"]
    for n, r in enumerate(picks, 1):
        x, sr = sf.read(str(EXTRACTED / r["path"]), dtype="float32")
        x = trim_silence(x, sr, pad_ms=80)
        fn = f"ref_{n:02d}.wav"
        sf.write(str(vdir / fn), x, sr, subtype="PCM_16")
        refs.append(fn)
        total += len(x) / sr
        md.append(f"| {fn} | {r['path']} | {r['source']} | {r['sim_label']:.2f} | {len(x) / sr:.1f} | "
                  f"{r['text'].replace('|', '/')} |")
    (vdir / "refs.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    toml_path = vdir / "voice.toml"
    extra = {}
    if toml_path.is_file():
        try:
            extra = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError:
            extra = {}
    name = NAMES.get(spk, spk.title())
    lines = [f'display_name = "{extra.get("display_name", name)}"',
             f'subtitle_name = "{extra.get("subtitle_name", name)}"',
             "# built by scripts/build_voices.py from speaker-labeled game lines (see refs.md)",
             "refs = [" + ", ".join(f'"{r}"' for r in refs) + "]",
             f'language = "{extra.get("language", "en")}"']
    for k, v in extra.items():
        if k not in ("display_name", "subtitle_name", "refs", "language"):
            lines.append(f"{k} = {v!r}" if not isinstance(v, str) else f'{k} = "{v}"')
    toml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ds = EXTRACTED / "datasets"
    ds.mkdir(exist_ok=True)
    with open(ds / f"{spk}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["path", "rate", "dur", "source", "sim_label", "key", "text"])
        for r in all_rows:
            if trusted(r) and r["label"] == spk:
                w.writerow([r["path"], r["rate"], r["dur"], r["source"], f"{r['sim_label']:.3f}", r["key"], r["text"]])
    return total


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help="voice ids to build")
    ap.add_argument("--min-clean", type=float, default=25.0, help="min seconds of clean lines to make a voice")
    ap.add_argument("--target", type=float, default=30.0, help="seconds of reference audio per voice")
    ap.add_argument("--max-clips", type=int, default=12)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    rows = load_rows()
    speakers = defaultdict(float)
    for r in rows:
        if trusted(r):
            speakers[r["label"]] += r["dur"]
    roster = []
    for spk in sorted(speakers, key=lambda s: -clean_seconds(rows, s)):
        clean = clean_seconds(rows, spk)
        if spk in SKIP or (args.only and spk not in args.only):
            continue
        if clean >= args.min_clean or (args.only and spk in args.only):
            roster.append(spk)
        if args.list:
            narrow = sum(r["dur"] for r in candidates(rows, spk, True)) - clean
            print(f"{spk:12s} clean {clean:6.0f} s  (+{narrow:4.0f} s 8 kHz)  "
                  f"{'BUILD' if spk in roster else ''}")
    if args.list:
        return 0

    for spk in roster:
        cands = candidates(rows, spk, allow_narrowband=False)
        if sum(r["dur"] for r in cands) < args.target * 0.5:
            cands = candidates(rows, spk, allow_narrowband=True)
        picks, total, seen_text = [], 0.0, set()
        for r in cands:
            t = re.sub(r"\W+", "", r["text"].lower())
            if t and t in seen_text:  # same line recorded twice
                continue
            if r["sim_label"] < 0.6 and total >= 15.0:  # atypical (screams, effects) once we have enough
                continue
            seen_text.add(t)
            picks.append(r)
            total += r["dur"]
            if total >= args.target or len(picks) >= args.max_clips:
                break
        secs = write_voice(spk, picks, rows)
        print(f"{spk:12s} {len(picks):2d} refs, {secs:5.1f} s  (min sim {min(p['sim_label'] for p in picks):.2f})")
    print(f"built {len(roster)} voices in {VOICES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
