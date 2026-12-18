"""Label who speaks every SCRIPT-bank dialogue clip.

1. Text: each clip's subtitle (GXT key = script event name, text from american.gxt) is matched
   against the speaker-tagged mission transcripts on the GTA wiki ("Mission Transcripts in GTA
   San Andreas", cached in _extracted/wiki/).
2. Voice: XTTS speaker embeddings (cached in _extracted/embeddings.npz) build a centroid per
   speaker from the text labels. Text labels that clearly disagree with the voice are flagged,
   and unmatched clips (e.g. missions without a transcript, phone calls) get a label only when
   one speaker is a clear nearest match.

Output: _extracted/speakers.csv (one row per clip) and a per-speaker summary on stdout.
Then run scripts/build_voices.py to create voice packs from it.

    .venv\\Scripts\\python scripts\\label_speakers.py
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import struct
import sys
import time
import urllib.parse
import urllib.request
import zlib
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
EXTRACTED = HERE / "_extracted"
WIKI_DIR = EXTRACTED / "wiki"
API = "https://gta.fandom.com/api.php"
CATEGORY = "Category:Mission Transcripts in GTA San Andreas"
EVENTS_URL = ("https://raw.githubusercontent.com/gta-reversed/gta-reversed/master/"
              "source/game_sa/Enums/eAudioEvents.h")
UA = "gsm-sa-voice-tools/0.1 (private hobby script)"
MIN_S = 0.8

# Wiki speaker names -> voice id. Unlisted names become a slug of the name.
ALIASES = {
    "cj": "cj", "carl": "cj", "carl johnson": "cj",
    "sweet": "sweet", "sean johnson": "sweet", "sean 'sweet' johnson": "sweet",
    "big smoke": "bigsmoke", "smoke": "bigsmoke", "melvin harris": "bigsmoke",
    "ryder": "ryder", "lance wilson": "ryder",
    "cesar": "cesar", "cesar vialpando": "cesar",
    "kendl": "kendl", "kendl johnson": "kendl",
    "og loc": "ogloc", "jeffrey": "ogloc", "jeffrey cross": "ogloc",
    "catalina": "catalina",
    "the truth": "truth", "truth": "truth",
    "zero": "zero",
    "wu zi mu": "woozie", "woozie": "woozie",
    "mike toreno": "toreno", "toreno": "toreno",
    "frank tenpenny": "tenpenny", "officer tenpenny": "tenpenny", "tenpenny": "tenpenny",
    "eddie pulaski": "pulaski", "officer pulaski": "pulaski", "pulaski": "pulaski",
    "jimmy hernandez": "hernandez", "officer hernandez": "hernandez", "hernandez": "hernandez",
    "madd dogg": "madddogg",
    "jizzy b": "jizzy", "jizzy": "jizzy",
    "t-bone mendez": "tbone", "t-bone": "tbone",
    "ken rosenberg": "rosenberg", "rosenberg": "rosenberg", "ken": "rosenberg",
    "kent paul": "kentpaul",
    "maccer": "maccer",
    "salvatore leone": "salvatore", "salvatore": "salvatore",
    "maria latore": "maria", "maria": "maria",
    "ran fa li": "ranfali",
    "big bear": "bigbear",
    "emmet": "emmet",
    "denise robinson": "denise", "denise": "denise",
    "millie perkins": "millie", "millie": "millie",
    "jethro": "jethro", "dwaine": "dwaine",
    "claude": "claude",
    "b dup": "bdup", "b-dup": "bdup",
    "guppy": "guppy", "freddy": "freddy",
    "rosie": "rosie", "johnny sindacco": "johnny", "paul": "kentpaul",
}


# Phone-call banks (8 kHz): who calls CJ in each.
PHONE_BANKS = {
    "MBARB": "barbara", "MCAT": "catalina", "MCES": "cesar", "MDEN": "denise", "MHEL": "helena",
    "MHRZ": "hernandez", "MJET": "jethro", "MJIZ": "jizzy", "MKND": "kendl", "MKP": "kentpaul",
    "MLOC": "ogloc", "MMICH": "michelle", "MMILL": "millie", "MROS": "rosenberg", "MSAL": "salvatore",
    "MSMK": "bigsmoke", "MSWE": "sweet", "MTEN": "tenpenny", "MTOR": "toreno", "MTRU": "truth",
    "MWUZ": "woozie", "MZAHN": "katie", "MZER": "zero",
}


def slug(name: str) -> str:
    key = re.sub(r"\(.*?\)", "", name).strip().lower()                 # "Sweet (voice only)"
    key = re.sub(r"\s+(voice only|on phone|on the phone|\(phone\))$", "", key).strip()
    if key in ALIASES:
        return ALIASES[key]
    return re.sub(r"[^a-z0-9]+", "", key) or "unknown"


# --- wiki -------------------------------------------------------------------------------------
def _get(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json"})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_wiki(refresh: bool = False) -> dict[str, str]:
    """Return {page title: wikitext} for every transcript page (cached on disk)."""
    WIKI_DIR.mkdir(parents=True, exist_ok=True)
    cache = WIKI_DIR / "transcripts.json"
    if cache.is_file() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))
    titles, cont = [], {}
    while True:
        d = _get({"action": "query", "list": "categorymembers", "cmtitle": CATEGORY, "cmlimit": 500, **cont})
        titles += [m["title"] for m in d["query"]["categorymembers"]]
        if "continue" not in d:
            break
        cont = d["continue"]
    pages: dict[str, str] = {}
    for i in range(0, len(titles), 40):
        d = _get({"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                  "titles": "|".join(titles[i:i + 40])})
        for p in d["query"]["pages"].values():
            rev = p.get("revisions", [{}])[0]
            text = rev.get("slots", {}).get("main", {}).get("*") or rev.get("*", "")
            pages[p["title"]] = text
        time.sleep(1.0)
    cache.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    print(f"downloaded {len(pages)} transcript pages")
    return pages


def clean_wiki(s: str) -> str:
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s)   # [[link|text]] -> text
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)                         # leftover templates
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("'''", "").replace("''", "")
    return html.unescape(s).strip()


def parse_transcripts(pages: dict[str, str]) -> list[tuple[str, str, str]]:
    """[(mission, speaker_id, dialogue)] from ``{{line |name=... |dialogue=...}}`` templates."""
    out = []
    for title, text in pages.items():
        mission = title.removesuffix("/Transcript")
        for m in re.finditer(r"\{\{\s*line\s*\|", text, re.I):
            # scan the template body, splitting on top-level '|' (not inside [[...]] / {{...}})
            i, depth_t, depth_l, parts, cur = m.end(), 0, 0, [], []
            while i < len(text):
                two = text[i:i + 2]
                if two == "{{":
                    depth_t += 1; cur.append(two); i += 2; continue
                if two == "}}":
                    if depth_t == 0:
                        break
                    depth_t -= 1; cur.append(two); i += 2; continue
                if two == "[[":
                    depth_l += 1; cur.append(two); i += 2; continue
                if two == "]]":
                    depth_l = max(0, depth_l - 1); cur.append(two); i += 2; continue
                ch = text[i]
                if ch == "|" and depth_t == 0 and depth_l == 0:
                    parts.append("".join(cur)); cur = []
                else:
                    cur.append(ch)
                i += 1
            parts.append("".join(cur))
            params = {}
            for part in parts:
                k, eq, v = part.partition("=")
                if eq:
                    params[k.strip().lower()] = v.strip()
            speaker, line = clean_wiki(params.get("name", "")), clean_wiki(params.get("dialogue", ""))
            if speaker and line:
                out.append((mission, slug(speaker), line))
    return out


# --- GXT --------------------------------------------------------------------------------------
def gxt_hash(key: str) -> int:
    return zlib.crc32(key.upper().encode("ascii")) ^ 0xFFFFFFFF


def read_gxt(path: Path) -> dict[int, str]:
    d = path.read_bytes()
    (size,) = struct.unpack_from("<I", d, 8)
    out: dict[int, str] = {}
    for i in range(size // 12):
        name = d[12 + i * 12:20 + i * 12].rstrip(b"\0").decode()
        (off,) = struct.unpack_from("<I", d, 20 + i * 12)
        p = off if name == "MAIN" else off + 8
        if d[p:p + 4] != b"TKEY":
            continue
        (ks,) = struct.unpack_from("<I", d, p + 4)
        base = p + 8 + ks + 8
        for j in range(ks // 8):
            o, h = struct.unpack_from("<II", d, p + 8 + j * 8)
            out.setdefault(h, d[base + o:d.index(b"\0", base + o)].decode("latin1"))
    return out


def event_names() -> dict[int, str]:
    header = EXTRACTED / "eAudioEvents.h"
    if not header.is_file():
        req = urllib.request.Request(EVENTS_URL, headers={"User-Agent": UA})
        header.write_bytes(urllib.request.urlopen(req, timeout=30).read())
    names = {}
    for m in re.finditer(r"AE_SCRIPT_SLOT_(\w+)\s*=\s*(\d+)", header.read_text(encoding="utf-8", errors="replace")):
        names.setdefault(int(m.group(2)), m.group(1))
    return names


def norm(s: str) -> str:
    s = re.sub(r"~[a-zA-Z]~", " ", s.lower())
    s = s.replace("*", "")
    s = re.sub(r"[^a-z0-9' ]+", " ", s).replace("'", "")
    return " ".join(s.split())


# --- embeddings -------------------------------------------------------------------------------
def embed_all(paths: list[Path]) -> np.ndarray:
    cache = EXTRACTED / "embeddings.npz"
    have: dict[str, np.ndarray] = {}
    if cache.is_file():
        z = np.load(cache, allow_pickle=False)
        have = dict(zip(z["keys"].tolist(), z["emb"]))
    todo = [p for p in paths if str(p) not in have]
    if todo:
        import soundfile as sf
        import torch
        from TTS.api import TTS

        dev = "cuda" if torch.cuda.is_available() else "cpu"
        model = TTS("tts_models/multilingual/multi-dataset/xtts_v2", progress_bar=False).to(dev).synthesizer.tts_model
        t0 = time.perf_counter()
        for n, p in enumerate(todo, 1):
            x, sr = sf.read(str(p), dtype="float32")
            with torch.inference_mode():
                e = model.get_speaker_embedding(torch.from_numpy(x).unsqueeze(0), sr).squeeze().float().cpu().numpy()
            have[str(p)] = e / (np.linalg.norm(e) + 1e-9)
            if n % 500 == 0:
                print(f"  embedded {n}/{len(todo)} ({time.perf_counter() - t0:.0f} s)", flush=True)
        keys = np.array(list(have.keys()))
        np.savez(cache, keys=keys, emb=np.stack([have[k] for k in keys]))
        del model
    return np.stack([have[str(p)] for p in paths])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    game_dir = os.getenv("GTA_SA_DIR")
    ap.add_argument("--game", type=Path, default=game_dir, required=not game_dir,
                    help="GTA San Andreas directory (defaults to GTA_SA_DIR)")
    ap.add_argument("--refresh-wiki", action="store_true")
    ap.add_argument("--fuzzy", type=float, default=88.0, help="min rapidfuzz partial_ratio for a text match")
    ap.add_argument("--propagate-sim", type=float, default=0.80, help="min cosine to label an unmatched clip")
    ap.add_argument("--propagate-margin", type=float, default=0.08, help="min lead over the 2nd-best speaker")
    args = ap.parse_args()
    from rapidfuzz import fuzz, process

    index = EXTRACTED / "SCRIPT" / "index.csv"
    if not index.is_file():
        print("run tools/extract_sfx.py first", file=sys.stderr)
        return 1

    # 1. transcripts
    lines = parse_transcripts(fetch_wiki(args.refresh_wiki))
    print(f"{len(lines)} transcript lines, {len(set(l[0] for l in lines))} missions, "
          f"top speakers: {Counter(l[1] for l in lines).most_common(25)}")
    wiki_norm = [norm(l[2]) for l in lines]

    # 2. clips + subtitles
    subs = read_gxt(args.game / "text" / "american.gxt")
    names = event_names()
    clips = []
    for r in csv.DictReader(open(index, encoding="utf-8")):
        dur = int(r["dur_ms"]) / 1000
        if dur < MIN_S or not r["script_event"]:
            continue
        key = names.get(int(r["script_event"]), "")
        text = subs.get(gxt_hash(key), "") if key else ""
        clips.append(dict(path=EXTRACTED / r["path"], bank=r["bank_name"].removeprefix("SCRIPT_"),
                          sound=int(r["sound"]), rate=int(r["rate"]), dur=dur, key=key,
                          text=re.sub(r"~[a-zA-Z]~", "", text).strip()))
    print(f"{len(clips)} clips >= {MIN_S}s, {sum(1 for c in clips if c['text'])} with subtitle text")

    # 3. text matching (exact substring first, then fuzzy)
    by_word = defaultdict(set)
    for i, w in enumerate(wiki_norm):
        for tok in set(w.split()):
            by_word[tok].add(i)
    for c in clips:
        c.update(label="", source="", match=0.0)
        t = norm(c["text"])
        if len(t) < 6:
            continue
        hits = [i for i in set().union(*(by_word.get(tok, set()) for tok in t.split()[:3])) if t in wiki_norm[i]]
        if not hits:
            toks = sorted(set(t.split()), key=lambda w: len(by_word.get(w, ())) or 1e9)[:4]
            cand = set().union(*(by_word.get(tok, set()) for tok in toks)) if toks else set()
            if cand:
                cand = list(cand)
                best = process.extract(t, [wiki_norm[i] for i in cand], scorer=fuzz.partial_ratio, limit=3)
                hits = [cand[b[2]] for b in best if b[1] >= args.fuzzy]
                c["match"] = best[0][1] if best else 0.0
        else:
            c["match"] = 100.0
        speakers = Counter(lines[i][1] for i in hits)
        if speakers:
            spk, n = speakers.most_common(1)[0]
            if n == sum(speakers.values()):  # unanimous
                c["label"], c["source"] = spk, "text"
    print(f"text-labeled: {sum(1 for c in clips if c['source'] == 'text')}/{len(clips)}")

    # 4. voice cross-check + propagation
    print("embedding clips (cached after the first run)...")
    E = embed_all([c["path"] for c in clips])
    labeled = defaultdict(list)
    for i, c in enumerate(clips):
        if c["source"] == "text":
            labeled[c["label"]].append(i)
    cents = {}
    for spk, idx in labeled.items():
        if len(idx) < 5:
            continue
        m = E[idx].mean(0)
        # robust centroid: re-centre on the 80% most typical clips
        sims = E[idx] @ (m / np.linalg.norm(m))
        keep = [idx[j] for j in np.argsort(-sims)[: max(5, int(len(idx) * 0.8))]]
        m = E[keep].mean(0)
        cents[spk] = m / np.linalg.norm(m)
    spk_list = list(cents)
    C = np.stack([cents[s] for s in spk_list])
    S = E @ C.T  # clip x speaker cosine
    order = np.argsort(-S, axis=1)
    agree = conflicts = propagated = 0
    for i, c in enumerate(clips):
        best, second = spk_list[order[i, 0]], spk_list[order[i, 1]]
        c["voice_best"] = best
        c["sim"] = float(S[i, order[i, 0]])
        c["margin"] = float(S[i, order[i, 0]] - S[i, order[i, 1]])
        if c["source"] == "text":
            own = float(S[i, spk_list.index(c["label"])]) if c["label"] in cents else None
            c["sim_label"] = own
            if own is not None and best != c["label"] and c["sim"] - own > 0.10:
                c["source"] = "text?"  # voice says someone else: keep but don't trust
                conflicts += 1
            else:
                agree += 1
        elif c["sim"] >= args.propagate_sim and c["margin"] >= args.propagate_margin:
            c["label"], c["source"], c["sim_label"] = best, "voice", c["sim"]
            propagated += 1
        else:
            c["sim_label"] = None
    print(f"text labels agreeing with voice: {agree}, conflicts: {conflicts}, voice-propagated: {propagated}")

    # 5. phone-call banks: one caller + CJ. Split each bank in two voice groups; the group closer to
    #    CJ's centroid is CJ, the other one is the bank's caller.
    from sklearn.cluster import KMeans

    cj_col = spk_list.index("cj")
    phone = 0
    for bank, caller in PHONE_BANKS.items():
        idx = [i for i, c in enumerate(clips) if c["bank"] == bank]
        if len(idx) < 6:
            continue
        km = KMeans(n_clusters=2, n_init=10, random_state=0).fit(E[idx])
        g = km.labels_
        cj_group = int(np.argmax([S[[idx[j] for j in range(len(idx)) if g[j] == k], cj_col].mean() for k in (0, 1)]))
        cent = E[[idx[j] for j in range(len(idx)) if g[j] != cj_group]].mean(0)
        cent /= np.linalg.norm(cent)
        for j, i in enumerate(idx):
            c = clips[i]
            if c["source"] == "text" or g[j] == cj_group:
                continue
            sim = float(E[i] @ cent)
            if sim >= 0.55:
                c["label"], c["source"], c["sim_label"] = caller, "phone", sim
                phone += 1
    print(f"phone-bank callers labeled: {phone}")

    out = EXTRACTED / "speakers.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["path", "bank", "sound", "rate", "dur", "key", "text", "label", "source", "match",
                    "sim_label", "voice_best", "sim", "margin"])
        for c in clips:
            w.writerow([c["path"].relative_to(EXTRACTED), c["bank"], c["sound"], c["rate"], f"{c['dur']:.2f}",
                        c["key"], c["text"], c["label"], c["source"], f"{c['match']:.0f}",
                        "" if c.get("sim_label") is None else f"{c['sim_label']:.3f}", c["voice_best"],
                        f"{c['sim']:.3f}", f"{c['margin']:.3f}"])
    # summary
    print(f"\n{'speaker':12s} {'clips':>5s} {'secs':>6s} {'clean s':>7s}  (clean = trusted label, >= 11 kHz, 1.5-10 s)")
    stats = defaultdict(lambda: [0, 0.0, 0.0])
    for c in clips:
        if c["source"] in ("text", "voice"):
            st = stats[c["label"]]
            st[0] += 1
            st[1] += c["dur"]
            if c["rate"] >= 11000 and 1.5 <= c["dur"] <= 10:
                st[2] += c["dur"]
    for spk, (n, s, clean) in sorted(stats.items(), key=lambda kv: -kv[1][2]):
        if s >= 10:
            print(f"{spk:12s} {n:5d} {s:6.0f} {clean:7.0f}")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
