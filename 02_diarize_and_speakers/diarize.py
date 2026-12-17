#!/usr/bin/env python3
"""Transcribe audio files with WhisperX and label who speaks when.

For each input file writes <out>/<name>.json (segments with start, end,
speaker, text, words; per-speaker voice embeddings when available; time
spent in each step) and <out>/<name>.txt (readable, one line per turn).

    HF_TOKEN=hf_... python 02_diarize_and_speakers/diarize.py data/02_diarize_and_speakers/audio/*.webm

With --diarize-only nothing is transcribed: the output holds only the
speaker turns (who speaks from when to when) and the voice embeddings, to be
combined with existing captions by 02_diarize_and_speakers/merge_captions.py.

Speaker labels (SPEAKER_00, ...) are local to one file. HF_TOKEN must belong
to an account that accepted the conditions of the pyannote diarization
model on huggingface.co. Use --no-diarize to transcribe only.
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
import time
from pathlib import Path


def fmt_ts(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def write_txt(path: Path, segments: list[dict]) -> None:
    """Merge consecutive segments of the same speaker into one line."""
    lines: list[str] = []
    cur_speaker, cur_start, cur_text = None, 0.0, []
    for seg in segments:
        speaker = seg.get("speaker", "?")
        if speaker != cur_speaker:
            if cur_text:
                lines.append(f"[{fmt_ts(cur_start)}] {cur_speaker}: {' '.join(cur_text)}")
            cur_speaker, cur_start, cur_text = speaker, seg["start"], []
        cur_text.append(seg["text"].strip())
    if cur_text:
        lines.append(f"[{fmt_ts(cur_start)}] {cur_speaker}: {' '.join(cur_text)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("audio", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, default=Path("data/pilot/whisperx"))
    ap.add_argument("--model", default="large-v3")
    ap.add_argument("--language", default="fr")
    ap.add_argument("--device", default=None, help="cuda or cpu (default: cuda if available)")
    ap.add_argument("--compute-type", default=None, help="default: float16 on cuda, int8 on cpu")
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--no-diarize", action="store_true")
    ap.add_argument("--diarize-only", action="store_true", help="speaker turns only, no transcription")
    ap.add_argument("--diarize-model", default=None, help="pyannote model (default: WhisperX's own)")
    ap.add_argument("--force", action="store_true", help="redo files that already have output")
    args = ap.parse_args()

    import torch

    if sys.platform == "win32":
        # faster-whisper needs the CUDA libraries shipped inside torch, and
        # WhisperX calls the ffmpeg placed next to this Python
        extra = [str(Path(torch.__file__).parent / "lib"), str(Path(sys.executable).parent)]
        os.environ["PATH"] = os.pathsep.join(extra + [os.environ["PATH"]])
    import whisperx

    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    compute_type = args.compute_type or ("float16" if device == "cuda" else "int8")
    token = os.environ.get("HF_TOKEN")
    if not args.no_diarize and not token:
        print("HF_TOKEN is not set (needed for diarization; or pass --no-diarize)", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)

    t0 = time.monotonic()
    if not args.diarize_only:
        asr = whisperx.load_model(args.model, device, compute_type=compute_type, language=args.language)
        align_model, align_meta = whisperx.load_align_model(language_code=args.language, device=device)
    diarizer = None
    if not args.no_diarize:
        from whisperx.diarize import DiarizationPipeline

        # the token argument was renamed between WhisperX releases
        params = inspect.signature(DiarizationPipeline.__init__).parameters
        key = "token" if "token" in params else "use_auth_token"
        kwargs = {key: token, "device": device}
        if args.diarize_model:
            kwargs["model_name"] = args.diarize_model
        diarizer = DiarizationPipeline(**kwargs)
    print(f"models loaded on {device} ({compute_type}) in {time.monotonic() - t0:.0f}s", flush=True)

    for number, path in enumerate(args.audio, 1):
        tag = f"[{number}/{len(args.audio)}] {time.strftime('%H:%M:%S')}  "
        out_json = args.out / f"{path.stem}.json"
        if out_json.exists() and not args.force:
            print(f"{tag}{path.name}: already done, skipped", flush=True)
            continue
        timing: dict[str, float] = {}

        t = time.monotonic()
        audio = whisperx.load_audio(str(path))
        duration = len(audio) / 16000
        timing["decode"] = time.monotonic() - t

        if args.diarize_only:
            t = time.monotonic()
            turns, embeddings = diarizer(audio, return_embeddings=True)
            timing["diarize"] = time.monotonic() - t
            total = sum(timing.values())
            doc = {
                "file": path.name,
                "duration": round(duration, 1),
                "device": device,
                "diarize_model": args.diarize_model or "whisperx default",
                "timing": {k: round(v, 1) for k, v in timing.items()},
                "speaker_embeddings": embeddings,
                "turns": [
                    {"start": round(float(r.start), 2), "end": round(float(r.end), 2), "speaker": r.speaker}
                    for r in turns.itertuples()
                ],
            }
            out_json.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            print(f"{tag}{path.name}: {duration / 60:.0f} min in {total:.0f}s = {duration / total:.1f}x real time "
                  f"(diarize {timing['diarize']:.0f}s, {len(doc['turns'])} turns)", flush=True)
            continue

        t = time.monotonic()
        result = asr.transcribe(audio, batch_size=args.batch_size, language=args.language)
        timing["transcribe"] = time.monotonic() - t

        t = time.monotonic()
        result = whisperx.align(result["segments"], align_model, align_meta, audio, device)
        timing["align"] = time.monotonic() - t

        embeddings = None
        if diarizer is not None:
            t = time.monotonic()
            if "return_embeddings" in inspect.signature(diarizer.__call__).parameters:
                turns, embeddings = diarizer(audio, return_embeddings=True)
            else:
                turns = diarizer(audio)
            result = whisperx.assign_word_speakers(turns, result)
            timing["diarize"] = time.monotonic() - t

        total = sum(timing.values())
        doc = {
            "file": path.name,
            "duration": round(duration, 1),
            "model": args.model,
            "device": device,
            "timing": {k: round(v, 1) for k, v in timing.items()},
            "speed": round(duration / total, 1),
            "speaker_embeddings": embeddings,
            "segments": result["segments"],
        }
        out_json.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        write_txt(args.out / f"{path.stem}.txt", result["segments"])
        steps = ", ".join(f"{k} {v:.0f}s" for k, v in timing.items())
        print(f"{tag}{path.name}: {duration / 60:.0f} min in {total:.0f}s = {duration / total:.1f}x real time ({steps})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
