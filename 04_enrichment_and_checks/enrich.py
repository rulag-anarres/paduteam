#!/usr/bin/env python3
"""Enrich the extractions of step 03 with figures and checks computed from the transcript. No model call.

usage: enrich.py [--show] RUN [VIDEO_ID ...]

RUN is a folder of data/03_extraction/extract/, named <model>_<tag>.
Without VIDEO_ID, every extraction of the run is processed.

Reads   data/03_extraction/extract/<RUN>/<date>_<id>.json
        the transcript the extraction was made from (step 02 when it has speakers, step 01 otherwise)
Writes  data/04_enrichment_and_checks/<RUN>/<date>_<id>.json: the whole extraction with the
        additions below in place, so that it can be read without the step 03 file

For each segment of the extraction:
  speakers    who speaks in it: seconds, share of the speech, turns, interjections, words
  claims, references, events, concepts    those whose timestamp falls in it: id and a short label
                                          (the full item is in the list of the same name)
  discussed   the entities, events and concepts its claims are about, with the number of claims
  mentions    the entities named in its text (by name or by a spelling found in the transcript)
and for the video: the same speaker figures over the whole video, and checks:
  quotes      found word for word in the transcript, at the claim's time, on a line of the claim's speaker
  timestamps  every start and end is a time marker of the transcript
  segments    in order, without gap or overlap
  links       the id problems recorded by step 03

A turn is a run of consecutive lines by one speaker with at least MIN_TURN_WORDS words;
shorter runs ("ouais", "c'est ça") are counted as interjections. Speaker figures need the
speaker-labelled transcript and inherit its errors. --show prints a summary per segment.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "03_extraction"))  # transcript loading is shared with the extraction
import extract  # noqa: E402

MIN_TURN_WORDS = 4      # a run of fewer words by one speaker is an interjection, not a turn
QUOTE_WINDOW = 90       # seconds: a quote found further than this from its claim's start is reported
STAMP = re.compile(r"^\[(\d+):(\d\d):(\d\d)\] (.*)$")


def seconds_of(stamp: str) -> int | None:
    parts = re.findall(r"\d+", stamp or "")
    if not 2 <= len(parts) <= 3:
        return None
    return sum(int(n) * 60 ** k for k, n in enumerate(reversed(parts)))


def stamp_of(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


ELLIPSIS = re.compile(r"\s*(?:\[…\]|\[\.\.\.\]|\(…\)|\(\.\.\.\)|…|\.\.\.)\s*")


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def load_lines(video_id: str, source: str, voices: dict) -> list[dict] | None:
    """The transcript as the extraction saw it: start, end, speaker label (None without speakers), text."""
    if source == "diarized":
        segments = extract.labelled_segments(video_id)
        if segments is None:
            return None
        # a voice renamed since the extraction keeps the label the extraction knew it by
        then = {voice: label for label, voice in voices.items() if voice}
        return [
            {"start": s["start"], "end": s["end"], "text": s["text"], "speaker": then.get(s["voice"], s["label"])}
            for s in segments
        ]
    vtt = extract.find_vtt(video_id)
    if vtt is None:
        return None
    lines = []
    for row in extract.timestamped_transcript(vtt.read_text(encoding="utf-8", errors="replace")).splitlines():
        m = STAMP.match(row)
        if m:
            start = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            lines.append({"start": start, "end": start, "text": m.group(4), "speaker": None})
    for line, nxt in zip(lines, lines[1:]):
        line["end"] = nxt["start"]
    return lines


def speaker_figures(lines: list[dict], start: float, end: float, ids: dict) -> list[dict]:
    """Per speaker, over the lines that start in [start, end)."""
    stats: dict[str, dict] = {}
    run_speaker, run_words = None, 0

    def close_run() -> None:
        if run_speaker is not None:
            stats[run_speaker]["turns" if run_words >= MIN_TURN_WORDS else "interjections"] += 1

    for line in lines:
        if not start <= line["start"] < end or line["speaker"] is None:
            continue
        who = line["speaker"]
        st = stats.setdefault(who, {"seconds": 0.0, "words": 0, "turns": 0, "interjections": 0})
        st["seconds"] += max(0.0, min(line["end"], end) - line["start"])
        words = len(line["text"].split())
        st["words"] += words
        if who != run_speaker:
            close_run()
            run_speaker, run_words = who, 0
        run_words += words
    close_run()
    total = sum(st["seconds"] for st in stats.values()) or 1.0
    return [
        {"id": ids.get(who, ""), "speaker": who, "seconds": round(st["seconds"], 1),
         "share": round(st["seconds"] / total, 3), "turns": st["turns"],
         "interjections": st["interjections"], "words": st["words"]}
        for who, st in sorted(stats.items(), key=lambda kv: -kv[1]["seconds"])
    ]


def enrich(result: dict, lines: list[dict]) -> dict:
    x = result["extraction"]
    has_speakers = any(line["speaker"] is not None for line in lines)
    video_end = max(line["end"] for line in lines)
    markers = {int(line["start"]) for line in lines}
    speaker_ids = {sp["speaker"]: sp["id"] for sp in x.get("speakers", [])}
    names = {}
    for field in ("entities", "events", "concepts"):
        for item in x[field]:
            names[item["id"]] = item["name"]
    problems: list[str] = []

    # one string for the whole transcript, to search quotes in, with the line each character belongs to
    text, owner = "", []
    for n, line in enumerate(lines):
        piece = squash(line["text"]) + " "
        text += piece
        owner += [n] * len(piece)

    # --- timestamps
    stamps_total = stamps_ok = 0
    for field in ("segments", "events", "concepts", "claims", "references", "forecasts"):
        for item in x.get(field, []):
            for key in ("start", "end"):
                if key not in item:
                    continue
                stamps_total += 1
                t = seconds_of(item[key])
                if t is not None and (t in markers or (key == "end" and t >= int(video_end) - 1)):
                    stamps_ok += 1
                else:
                    problems.append(f"{item['id']}: {key} '{item[key]}' is not a time marker of the transcript")

    # --- forecasts: is the quote in the transcript word for word? (extractions before the `forecasts` field have none)
    forecast_quotes = {"total": 0, "verbatim": 0}
    for f in x.get("forecasts", []):
        forecast_quotes["total"] += 1
        f["quote_verbatim"] = bool(squash(f["quote"])) and squash(f["quote"]) in text
        if f["quote_verbatim"]:
            forecast_quotes["verbatim"] += 1
        else:
            problems.append(f"{f['id']}: quote not found word for word: \"{f['quote'][:70]}\"")
        if f["due"] and not re.fullmatch(r"\d{4}(-\d\d){0,2}", f["due"]):
            problems.append(f"{f['id']}: due '{f['due']}' is not a date")
            f["due"] = ""

    # --- concepts: how long each explanation lasts (extractions before the `explanation` field have none)
    for c in x["concepts"]:
        if "explanation" not in c:
            continue
        explained = c["explanation"] != "none"
        if explained != (c["definition_source"] == "video"):
            problems.append(f"{c['id']}: explanation '{c['explanation']}' does not agree with definition_source '{c['definition_source']}'")
        first, last = seconds_of(c["start"]), seconds_of(c.get("end", ""))
        c["explanation_seconds"] = 0.0
        if explained and first is not None and last is not None and last >= first:
            # `end` is the marker of the last line of the explanation: count that line too
            after = min([line["end"] for line in lines if int(line["start"]) == last] + [video_end])
            c["explanation_seconds"] = round(max(after, last) - first, 1)

    # --- segments: windows, order, coverage
    windows = []
    for n, seg in enumerate(x["segments"]):
        start = seconds_of(seg["start"]) or 0
        if n + 1 < len(x["segments"]):
            end = seconds_of(x["segments"][n + 1]["start"]) or start
            if seconds_of(seg["end"]) != end:
                problems.append(f"{seg['id']}: ends at {seg['end']} but {x['segments'][n + 1]['id']} starts at "
                                f"{x['segments'][n + 1]['start']}")
            if end <= start:
                problems.append(f"{seg['id']}: not before {x['segments'][n + 1]['id']}")
        else:
            end = video_end + 1
        windows.append((start, end))
    if windows and windows[0][0] > min(markers):
        problems.append(f"{x['segments'][0]['id']}: starts at {x['segments'][0]['start']}, "
                        f"the transcript at {stamp_of(min(markers))}")

    # --- quotes
    quotes = {"total": 0, "verbatim": 0, "abridged": 0, "at_claim_time": 0, "on_speaker_line": 0, "speaker_checked": 0}
    for claim in x["claims"]:
        quotes["total"] += 1
        quote = squash(claim["quote"])
        pos = text.find(quote) if quote else -1
        if pos < 0 and ELLIPSIS.search(claim["quote"]):
            # the model cut the passage with "[…]": word for word if every piece is in the transcript;
            # the longest piece is then used to place the quote in time and on a speaker's line
            pieces = [squash(piece) for piece in ELLIPSIS.split(claim["quote"]) if piece.strip()]
            if pieces and all(piece in text for piece in pieces):
                quotes["abridged"] += 1
                quote = max(pieces, key=len)
                pos = text.find(quote)
        if pos < 0:
            problems.append(f"{claim['id']}: quote not found word for word: \"{claim['quote'][:70]}\"")
            continue
        quotes["verbatim"] += 1
        start = seconds_of(claim["start"])
        # the same words can occur several times: take the occurrence closest to the claim's start
        best = pos
        while pos >= 0 and start is not None:
            if abs(lines[owner[pos]]["start"] - start) < abs(lines[owner[best]]["start"] - start):
                best = pos
            pos = text.find(quote, pos + 1)
        hit = lines[owner[best]]
        if start is not None and abs(hit["start"] - start) <= QUOTE_WINDOW:
            quotes["at_claim_time"] += 1
        else:
            problems.append(f"{claim['id']}: quote found at {stamp_of(hit['start'])}, claim starts at {claim['start']}")
        if has_speakers and claim["speaker_kind"] in ("hosts", "guest", "clip"):
            quotes["speaker_checked"] += 1
            said_by = {lines[n]["speaker"] for n in set(owner[best:best + len(quote)])}
            if claim["speaker"] in said_by:
                quotes["on_speaker_line"] += 1
            else:
                problems.append(f"{claim['id']}: attributed to {claim['speaker']}, but the quote is on a line of "
                                f"{', '.join(sorted(s or '?' for s in said_by))}")

    # --- speakers of the extraction against the labels of the transcript
    if has_speakers:
        labels = {line["speaker"] for line in lines}
        for label in sorted(labels - set(speaker_ids)):
            problems.append(f"speaker '{label}' of the transcript is missing from the extraction's speakers")
        for label in sorted(set(speaker_ids) - labels):
            problems.append(f"speaker '{label}' ({speaker_ids[label]}) is not a label of the transcript")

    # --- per segment
    patterns = {}
    for ent in x["entities"]:
        forms = {squash(f) for f in [ent["name"], *ent["aliases_in_transcript"]] if len(f.strip()) >= 3}
        if forms:
            patterns[ent["id"]] = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True)) + r")(?!\w)")
    segments = []
    for seg, (start, end) in zip(x["segments"], windows):
        inside = lambda item: start <= (seconds_of(item["start"]) if seconds_of(item["start"]) is not None else -1) < end
        claims = [c for c in x["claims"] if inside(c)]
        discussed: dict[str, int] = {}
        for claim in claims:
            for ref in {target["id"] for target in claim["about"]}:
                discussed[ref] = discussed.get(ref, 0) + 1
        seg_text = squash(" ".join(line["text"] for line in lines if start <= line["start"] < end))
        mentions = [(ident, len(pattern.findall(seg_text))) for ident, pattern in patterns.items()]
        segments.append({
            **seg,  # id, start, end, function, title, summary: as written by the model
            "seconds": round(min(end, video_end) - start, 1),
            "speakers": speaker_figures(lines, start, end, speaker_ids),
            # the items below are given in full further down, in the lists of the same name
            "claims": [{"id": c["id"], "start": c["start"], "speaker": c["speaker"], "claim": c["claim"]}
                       for c in claims],
            "references": [{"id": r["id"], "start": r["start"], "target": r["target"]}
                           for r in x["references"] if inside(r)],
            "events": [{"id": e["id"], "name": e["name"]} for e in x["events"] if inside(e)],
            "concepts": [{"id": c["id"], "name": c["name"]} for c in x["concepts"] if inside(c)],
            "discussed": [{"id": ident, "name": names.get(ident, "?"), "claims": n}
                          for ident, n in sorted(discussed.items(), key=lambda kv: -kv[1])],
            "mentions": [{"id": ident, "name": names[ident], "count": n}
                         for ident, n in sorted(mentions, key=lambda kv: -kv[1]) if n],
        })
    placed = {c["id"] for s in segments for c in s["claims"]}
    outside = [c["id"] for c in x["claims"] if c["id"] not in placed]
    if outside:
        problems.append(f"claims in no segment: {', '.join(outside)}")

    # speakers: the model's entry (name, presence, category) completed with the figures over the video
    figures = {f["speaker"]: f for f in speaker_figures(lines, 0, video_end + 1, speaker_ids)}
    speakers = []
    for sp in x.get("speakers", []):
        f = figures.pop(sp["speaker"], None)
        speakers.append({**sp, **({k: f[k] for k in ("seconds", "share", "turns", "interjections", "words")} if f else {})})
    speakers += [{"id": "", **f} for f in figures.values()]  # heard in the transcript, not listed by the model
    segment_of = {c["id"]: s["id"] for s in segments for c in s["claims"]}

    return {
        "about_this_file": (
            "The extraction of step 03, complete, with what step 04 computed added in place. "
            "Written by the model: summary, speakers (name, presence, category, entity), segments (start, end, "
            "function, title, summary), entities, events, concepts, claims, references, forecasts. "
            "Computed from the transcript: speakers' seconds/share/turns/interjections/words, and in each segment "
            "seconds, speakers, claims, references, events, concepts, discussed, mentions; claims' segment; checks."
        ),
        "video": result["video"],
        "extraction_model": result.get("model"),
        "transcript_source": "diarized" if has_speakers else "captions",
        "summary": x.get("summary", ""),
        "speakers": speakers,
        "segments": segments,
        "entities": x["entities"],
        "events": x["events"],
        "concepts": x["concepts"],
        "claims": [{**c, "segment": segment_of.get(c["id"], "")} for c in x["claims"]],
        "references": x["references"],
        "forecasts": x.get("forecasts", []),
        "checks": {
            "quotes": quotes,
            "forecast_quotes": forecast_quotes,
            "timestamps": {"total": stamps_total, "valid": stamps_ok},
            "links": result.get("link_problems", []),
            "problems": problems,
        },
    }


def show(doc: dict) -> None:
    for seg in doc["segments"]:
        who = ", ".join(f"{s['speaker']} {s['share']:.0%} ({s['turns']}t)" for s in seg["speakers"][:4])
        about = ", ".join(f"{d['name']}×{d['claims']}" for d in seg["discussed"][:4])
        print(f"  {seg['id']:4s} {seg['start']:>7s}  {seg['seconds'] / 60:4.1f} min  {seg['function']:11s} "
              f"{len(seg['claims']):2d} claims | {who}" + (f" | {about}" if about else ""))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", metavar="RUN")
    ap.add_argument("video_ids", nargs="*", metavar="VIDEO_ID")
    ap.add_argument("--show", action="store_true", help="print a summary per segment")
    args = ap.parse_args()

    src = ROOT / "data" / "03_extraction" / "extract" / args.run
    if not src.is_dir():
        print(f"no such run: {src.relative_to(ROOT)}", file=sys.stderr)
        return 1
    files = sorted(src.glob("*.json"))
    if args.video_ids:
        files = [f for f in files if any(f.stem.endswith("_" + v) for v in args.video_ids)]
    out_dir = ROOT / "data" / "04_enrichment_and_checks" / args.run
    out_dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    for path in files:
        result = json.loads(path.read_text(encoding="utf-8"))
        video_id = result["video"]["id"]
        x = result["extraction"]
        if not all("id" in item for field in ("segments", "claims", "entities") for item in x.get(field, [])):
            print(f"{video_id}: extraction made before ids were added, skipped", file=sys.stderr)
            failed += 1
            continue
        lines = load_lines(video_id, result.get("transcript_source", "captions"), result.get("voices", {}))
        if not lines:
            print(f"{video_id}: transcript not found, skipped", file=sys.stderr)
            failed += 1
            continue
        doc = enrich(result, lines)
        (out_dir / path.name).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        q, t = doc["checks"]["quotes"], doc["checks"]["timestamps"]
        print(f"{video_id}: {len(doc['segments'])} segments, quotes {q['verbatim']}/{q['total']} word for word, "
              f"{q['on_speaker_line']}/{q['speaker_checked']} on the speaker's line, "
              f"timestamps {t['valid']}/{t['total']}, {len(doc['checks']['problems']) + len(doc['checks']['links'])} problem(s)")
        if args.show:
            show(doc)
            for problem in doc["checks"]["links"] + doc["checks"]["problems"]:
                print(f"  ! {problem}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
