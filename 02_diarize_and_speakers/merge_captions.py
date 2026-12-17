#!/usr/bin/env python3
"""Combine YouTube captions with speaker turns into a speaker-labelled transcript.

    02_diarize_and_speakers/merge_captions.py VIDEO_ID [VIDEO_ID ...]

Reads   data/01_caption_and_metadata/vtt/<date>_<id>.fr-orig.vtt (or .fr.vtt)   words and their times
        data/02_diarize_and_speakers/turns/<id>.json                            who speaks when (02_diarize_and_speakers/diarize.py --diarize-only)
Writes  data/02_diarize_and_speakers/diarized/<id>.json and <id>.txt

Each caption word takes the speaker of the turn that covers its time.
Automatic captions time every word; manually written captions only time
whole lines, so speaker changes inside a line are missed there.
"""

from __future__ import annotations

import bisect
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUE = re.compile(r"(?:(\d+):)?(\d\d):(\d\d)\.(\d+)\s+-->\s+(?:(\d+):)?(\d\d):(\d\d)\.(\d+)")
INLINE = re.compile(r"<(?:(\d+):)?(\d\d):(\d\d)\.(\d+)>")
TAG = re.compile(r"<[^>]+>")
MAX_SEGMENT = 30.0  # seconds; longer runs of one speaker are cut so timestamps stay useful
SHORT_RUN_WORDS = 2     # a run of at most this many words ...
SHORT_RUN_SECONDS = 1.0  # ... lasting less than this, between two runs of one same voice, is absorbed


def secs(h: str | None, m: str, s: str, frac: str) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(frac) / 10 ** len(frac)


def caption_words(vtt: str) -> tuple[list[tuple[float, str]], bool]:
    """(time, word) pairs, and whether words are timed individually."""
    blocks = re.split(r"\n\s*\n", vtt.replace("\r\n", "\n"))
    word_timed = "<c>" in vtt
    words: list[tuple[float, str]] = []
    last_line = None
    for block in blocks:
        rows = block.strip("\n").split("\n")
        i = next((k for k, r in enumerate(rows) if "-->" in r), None)
        m = CUE.match(rows[i].strip()) if i is not None else None
        if not m:
            continue
        start, end = secs(*m.groups()[:4]), secs(*m.groups()[4:])
        for row in rows[i + 1:]:
            if word_timed:
                if "<c>" not in row:
                    continue  # rolling repeat of the previous line
                t, pos = start, 0
                for tag in INLINE.finditer(row):
                    for w in html.unescape(TAG.sub("", row[pos:tag.start()])).split():
                        words.append((t, w))
                    t, pos = secs(*tag.groups()), tag.end()
                for w in html.unescape(TAG.sub("", row[pos:])).split():
                    words.append((t, w))
            else:
                text = html.unescape(TAG.sub("", row)).strip()
                if not text or text == last_line:
                    continue
                last_line = text
                parts = text.split()
                for k, w in enumerate(parts):  # spread the line's words over its duration
                    words.append((start + (end - start) * k / len(parts), w))
    return words, word_timed


def find_vtt(video: str) -> Path | None:
    paths = sorted((ROOT / "data" / "01_caption_and_metadata" / "vtt").glob(f"*_{video}.fr*.vtt"))
    orig = [p for p in paths if p.name.endswith(".fr-orig.vtt")]
    return (orig or paths or [None])[0]


def fmt(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def merge(video: str) -> str:
    vtt = find_vtt(video)
    turns_file = ROOT / "data" / "02_diarize_and_speakers" / "turns" / f"{video}.json"
    if vtt is None:
        return "no captions"
    if not turns_file.exists():
        return "no speaker turns"
    diar = json.loads(turns_file.read_text(encoding="utf-8"))
    turns = sorted(diar["turns"], key=lambda t: t["start"])
    if not turns:
        return "speaker turns are empty"
    starts = [t["start"] for t in turns]
    words, word_timed = caption_words(vtt.read_text(encoding="utf-8"))

    def speaker_at(t: float) -> str:
        i = bisect.bisect_right(starts, t) - 1
        # latest turn that started before t and still covers it (turns can overlap)
        for k in range(i, max(i - 4, -1), -1):
            if turns[k]["start"] <= t < turns[k]["end"]:
                return turns[k]["speaker"]
        near = [turns[k] for k in (i, i + 1) if 0 <= k < len(turns)]
        return min(near, key=lambda u: min(abs(t - u["start"]), abs(t - u["end"])))["speaker"]

    labels = [speaker_at(t + 0.05) for t, _ in words]
    # one or two words given to another voice in the middle of someone's sentence
    # are nearly always a boundary error of overlapping turns: give them back
    k = 0
    while k < len(labels):
        j = k
        while j + 1 < len(labels) and labels[j + 1] == labels[k]:
            j += 1
        if (0 < k and j + 1 < len(labels) and j - k < SHORT_RUN_WORDS
                and labels[k - 1] == labels[j + 1] and words[j][0] - words[k][0] < SHORT_RUN_SECONDS):
            labels[k:j + 1] = [labels[k - 1]] * (j - k + 1)
        k = j + 1

    segments: list[dict] = []
    for k, (t, w) in enumerate(words):
        sp = labels[k]
        nxt = words[k + 1][0] if k + 1 < len(words) else t + 0.5
        seg = segments[-1] if segments else None
        if seg is None or seg["speaker"] != sp or t - seg["start"] >= MAX_SEGMENT:
            seg = {"start": round(t, 2), "end": round(t, 2), "speaker": sp, "words": []}
            segments.append(seg)
        seg["words"].append(w)
        seg["end"] = round(max(seg["end"], min(nxt, t + 2.0)), 2)
    for seg in segments:
        seg["text"] = " ".join(seg.pop("words"))

    out = ROOT / "data" / "02_diarize_and_speakers" / "diarized"
    out.mkdir(parents=True, exist_ok=True)
    doc = {
        "video": video,
        "text_source": vtt.name,
        "word_timed": word_timed,
        "duration": diar.get("duration"),
        "diarize_model": diar.get("diarize_model"),
        "speaker_embeddings": diar.get("speaker_embeddings"),
        "segments": segments,
    }
    (out / f"{video}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    lines, cur, start, text = [], None, 0.0, []
    for seg in segments:
        if seg["speaker"] != cur:
            if text:
                lines.append(f"[{fmt(start)}] {cur}: {' '.join(text)}")
            cur, start, text = seg["speaker"], seg["start"], []
        text.append(seg["text"])
    if text:
        lines.append(f"[{fmt(start)}] {cur}: {' '.join(text)}")
    (out / f"{video}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    kind = "word timings" if word_timed else "line timings only"
    return f"{len(words):,} words, {len(lines)} turns, {len(diar.get('speaker_embeddings') or {})} speakers ({kind})"


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    failed = 0
    for video in sys.argv[1:]:
        result = merge(video)
        failed += result.startswith(("no ", "speaker turns are"))
        print(f"{video}: {result}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
