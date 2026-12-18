#!/usr/bin/env python3
"""Dump GTA San Andreas SFX bank samples to WAV files (read-only on the game folder).

Format (gtamods wiki "SFX (SA)"):
  audio/CONFIG/PakFiles.dat  52-byte null-terminated package names (FEET, GENRL, PAIN_A, SCRIPT, ...)
  audio/CONFIG/BankLkup.dat  12-byte entries: u8 pak, 3 pad, u32 header_offset, u32 bank_size
  bank header in pak file    u16 num_sounds, u16 pad, 400 x {u32 buf_off, i32 loop, u16 rate, i16 headroom}
  sample data                raw signed 16-bit LE mono PCM at header_offset + 4804 + buf_off

Script audio events (gta-reversed CAEAudioUtility::GetBankAndSoundFromScriptSlotAudioEvent):
  event >= 2000  ->  bank = 147 + (event - 2000) // 200,  sound = (event - 2000) % 200
  e.g. AE_SCRIPT_SLOT_MOBRING (23000) -> bank 252, sound 0.

Usage:
  python tools/extract_sfx.py                      # whole SCRIPT pak -> companion/_extracted/SCRIPT/
  python tools/extract_sfx.py --banks 252 253      # only some banks (global bank index)
  python tools/extract_sfx.py --event 23000 --out-file companion/_extracted/ring.wav
  python tools/extract_sfx.py --list               # print banks of the pak and exit
"""
from __future__ import annotations

import argparse
import csv
import os
import struct
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO / "companion" / "_extracted"

HEADER_SIZE = 4 + 400 * 12  # 4804
SCRIPT_BANK_FIRST = 147
SCRIPT_SLOT_FIRST = 2000
EVENT_MOBRING = 23000

# Script bank identifiers used by the local speaker-labeling tool.
_PHONE_BANK_NAMES = {
    261: "SCRIPT_MBARB",
    262: "SCRIPT_MCAT",
    263: "SCRIPT_MCES",
    264: "SCRIPT_MDEN",
    268: "SCRIPT_MHEL",
    269: "SCRIPT_MHRZ",
    270: "SCRIPT_MJET",
    271: "SCRIPT_MJIZ",
    272: "SCRIPT_MKND",
    273: "SCRIPT_MKP",
    274: "SCRIPT_MLOC",
    275: "SCRIPT_MMICH",
    276: "SCRIPT_MMILL",
    279: "SCRIPT_MROS",
    280: "SCRIPT_MSAL",
    281: "SCRIPT_MSMK",
    282: "SCRIPT_MSWE",
    283: "SCRIPT_MTEN",
    285: "SCRIPT_MTOR",
    286: "SCRIPT_MTRU",
    287: "SCRIPT_MWUZ",
    288: "SCRIPT_MZAHN",
    289: "SCRIPT_MZER",
}


@dataclass
class Bank:
    index: int
    pak: int
    header_offset: int
    size: int

    @property
    def name(self) -> str:
        return _PHONE_BANK_NAMES.get(self.index, f"BANK_{self.index}")


@dataclass
class Sound:
    bank: int
    index: int
    rate: int
    loop: int
    headroom: int
    data_offset: int  # absolute offset in the pak file
    length: int       # bytes


def read_paks(cfg: Path) -> list[str]:
    raw = (cfg / "PakFiles.dat").read_bytes()
    return [raw[i:i + 52].split(b"\0", 1)[0].decode("ascii") for i in range(0, len(raw) - 51, 52)]


def read_banks(cfg: Path) -> list[Bank]:
    raw = (cfg / "BankLkup.dat").read_bytes()
    banks = []
    for i in range(len(raw) // 12):
        pak, off, size = struct.unpack_from("<B3xII", raw, i * 12)
        banks.append(Bank(i, pak, off, size))
    return banks


def read_sounds(f, bank: Bank) -> list[Sound]:
    f.seek(bank.header_offset)
    hdr = f.read(HEADER_SIZE)
    (num,) = struct.unpack_from("<H", hdr, 0)
    metas = [struct.unpack_from("<IiHh", hdr, 4 + i * 12) for i in range(min(num, 400))]
    sounds = []
    for i, (buf, loop, rate, headroom) in enumerate(metas):
        end = metas[i + 1][0] if i + 1 < len(metas) else bank.size
        sounds.append(Sound(bank.index, i, rate, loop, headroom,
                            bank.header_offset + HEADER_SIZE + buf, max(0, end - buf)))
    return sounds


def write_wav(path: Path, pcm: bytes, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm[: len(pcm) & ~1])


def event_to_bank_sound(event: int) -> tuple[int, int]:
    if event < SCRIPT_SLOT_FIRST:
        raise ValueError("only script slot events (>= 2000) are supported")
    rel = event - SCRIPT_SLOT_FIRST
    return SCRIPT_BANK_FIRST + rel // 200, rel % 200


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    game_dir = os.getenv("GTA_SA_DIR")
    ap.add_argument("--game", type=Path, default=game_dir, required=not game_dir,
                    help="GTA San Andreas directory (defaults to GTA_SA_DIR)")
    ap.add_argument("--pak", default="SCRIPT", help="package name (default SCRIPT)")
    ap.add_argument("--banks", type=int, nargs="*", help="global bank indices to extract (default: all in pak)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output root")
    ap.add_argument("--event", type=int, help="extract the sample for one script audio event id")
    ap.add_argument("--out-file", type=Path, help="with --event: output WAV path")
    ap.add_argument("--list", action="store_true", help="list banks and exit")
    ap.add_argument("--min-ms", type=int, default=0, help="skip samples shorter than this")
    args = ap.parse_args(argv)

    cfg = args.game / "audio" / "CONFIG"
    paks = read_paks(cfg)
    banks = read_banks(cfg)

    if args.event is not None:
        b, s = event_to_bank_sound(args.event)
        bank = banks[b]
        pak_path = args.game / "audio" / "SFX" / paks[bank.pak]
        with open(pak_path, "rb") as f:
            sounds = read_sounds(f, bank)
            snd = sounds[s]
            f.seek(snd.data_offset)
            pcm = f.read(snd.length)
        out = args.out_file or (args.out / f"event_{args.event}.wav")
        write_wav(out, pcm, snd.rate)
        print(f"event {args.event} -> pak {paks[bank.pak]} bank {b} ({bank.name}) sound {s}: "
              f"{snd.rate} Hz, {snd.length / 2 / snd.rate:.2f} s, loop={snd.loop} -> {out}")
        return 0

    try:
        pak_idx = paks.index(args.pak.upper())
    except ValueError:
        print(f"unknown pak {args.pak}; known: {paks}", file=sys.stderr)
        return 2
    selected = [b for b in banks if b.pak == pak_idx]
    if args.banks:
        wanted = set(args.banks)
        selected = [b for b in selected if b.index in wanted]

    pak_path = args.game / "audio" / "SFX" / paks[pak_idx]
    out_root = args.out / paks[pak_idx]
    rows = []
    with open(pak_path, "rb") as f:
        for bank in selected:
            sounds = read_sounds(f, bank)
            if args.list:
                total = sum(s.length for s in sounds) / 2 / max(1, sounds[0].rate if sounds else 1)
                print(f"{bank.index:4d} {bank.name:40s} {len(sounds):3d} sounds  ~{total:7.1f} s")
                continue
            bank_dir = out_root / f"{bank.index:03d}_{bank.name}"
            for snd in sounds:
                if snd.length == 0 or snd.rate == 0:
                    continue
                dur_ms = snd.length / 2 / snd.rate * 1000
                if dur_ms < args.min_ms:
                    continue
                f.seek(snd.data_offset)
                pcm = f.read(snd.length)
                path = bank_dir / f"{snd.index:03d}.wav"
                write_wav(path, pcm, snd.rate)
                rows.append([bank.index, bank.name, snd.index, snd.rate, round(dur_ms), snd.loop,
                             snd.headroom, SCRIPT_SLOT_FIRST + (bank.index - SCRIPT_BANK_FIRST) * 200 + snd.index
                             if paks[pak_idx] == "SCRIPT" and snd.index < 200 else "",
                             str(path.relative_to(args.out))])
            print(f"bank {bank.index:3d} {bank.name}: {len(sounds)} sounds", flush=True)

    if rows:
        index = out_root / "index.csv"
        index.parent.mkdir(parents=True, exist_ok=True)
        with open(index, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["bank", "bank_name", "sound", "rate", "dur_ms", "loop", "headroom", "script_event", "path"])
            w.writerows(rows)
        print(f"wrote {len(rows)} WAVs, index: {index}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
