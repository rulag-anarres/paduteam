#!/usr/bin/env python3
"""Convert YouTube .vtt caption files to plain-text transcripts.

usage: vtt2txt.py VTT_DIR OUT_DIR

Input files are named <date>_<id>.<lang>.vtt; output is <date>_<id>.txt.
Automatic captions repeat each line across consecutive cues (rolling display);
those repeats are dropped.
"""
import html
import re
import sys
import textwrap
from pathlib import Path

TAG = re.compile(r"<[^>]+>")


def vtt_to_text(raw: str) -> str:
    lines = []
    for block in re.split(r"\n\s*\n", raw.replace("\r\n", "\n")):
        rows = block.strip().split("\n")
        timing = next((i for i, r in enumerate(rows) if "-->" in r), None)
        if timing is None:  # header, NOTE, STYLE blocks
            continue
        for row in rows[timing + 1:]:
            text = html.unescape(TAG.sub("", row)).strip()
            if text and (not lines or lines[-1] != text):
                lines.append(text)
    return textwrap.fill(" ".join(lines), width=100)


def lang_rank(path: Path):
    lang = path.name.split(".")[1] if path.name.count(".") >= 2 else ""
    # prefer the original-language track, then plain "fr", then anything else
    return (0 if lang.endswith("-orig") else 1 if lang == "fr" else 2, lang)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    dst.mkdir(parents=True, exist_ok=True)
    by_video = {}
    for path in sorted(src.glob("*.vtt")):
        by_video.setdefault(path.name.split(".")[0], []).append(path)
    for stem, paths in by_video.items():
        best = min(paths, key=lang_rank)
        text = vtt_to_text(best.read_text(encoding="utf-8", errors="replace"))
        (dst / f"{stem}.txt").write_text(text + "\n", encoding="utf-8")
    print(f"wrote {len(by_video)} transcripts to {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
