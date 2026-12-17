#!/usr/bin/env python3
"""Extract entities, events, concepts and claims from video transcripts, with a language model.

usage: extract.py [--dry-run] [--force] [--source auto|diarized|captions] [--model MODEL] [--tag TAG]
                  [--max-tokens N] [--effort LEVEL] VIDEO_ID [VIDEO_ID ...]

Reads   data/02_diarize_and_speakers/diarized/<id>.json and speakers.json: the transcript with
        speaker names, when the video has been through step 02 (--source diarized, or auto)
        data/01_caption_and_metadata/vtt/<date>_<id>.<lang>.vtt: the plain captions otherwise
        data/01_caption_and_metadata/metadata.jsonl
Writes  data/03_extraction/extract/<model>/<date>_<id>.json
The model, the address of its API and the file holding the key are settings of .local.env at the project root,
which is not published: LLM_MODEL, LLM_API (an OpenAI-compatible address ending in /v1), LLM_KEY_FILE (default
.llm-token; or the key itself in the environment variable LLM_API_KEY).
The instructions are in extract_prompt.md and the output shape in extract_schema.json,
next to this script. --dry-run shows what would be sent without calling the API.
"""
import argparse
import html
import json
import re
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent


def setting(name: str, default: str = "") -> str:
    """A setting of this installation: the environment variable, else the line NAME=value of .local.env (not published)."""
    value = os.environ.get(name, "").strip()
    local = ROOT / ".local.env"
    if not value and local.exists():
        for line in local.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith(name + "="):
                value = line.split("=", 1)[1].strip().strip("'\"")
    return value or default


DEFAULT_MODEL = setting("LLM_MODEL")          # the model used when --model is not given
API_BASE = setting("LLM_API").rstrip("/")     # OpenAI-compatible API, ending in /v1
API_URL = API_BASE + "/chat/completions"
NO_KEY = "No API key: put it in the file named by LLM_KEY_FILE in .local.env (default .llm-token), or set LLM_API_KEY."
CHUNK_SECONDS = 30

TAG = re.compile(r"<[^>]+>")
CUE = re.compile(r"(?:(\d+):)?(\d\d):(\d\d)\.\d+\s+-->")


def timestamped_transcript(vtt: str) -> str:
    """VTT -> lines of '[h:mm:ss] text', one per ~CHUNK_SECONDS, rolling repeats removed."""
    chunks, last = [], None
    for block in re.split(r"\n\s*\n", vtt.replace("\r\n", "\n")):
        rows = block.strip().split("\n")
        timing = next((i for i, r in enumerate(rows) if "-->" in r), None)
        if timing is None:
            continue
        m = CUE.match(rows[timing].strip())
        if not m:
            continue
        start = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        for row in rows[timing + 1:]:
            text = html.unescape(TAG.sub("", row)).strip()
            if not text or text == last:
                continue
            last = text
            if not chunks or start - chunks[-1][0] >= CHUNK_SECONDS:
                chunks.append([start, []])
            chunks[-1][1].append(text)
    return "\n".join(
        f"[{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}] {' '.join(words)}" for s, words in chunks
    )


def find_vtt(video_id: str) -> Path | None:
    paths = sorted((ROOT / "data" / "01_caption_and_metadata" / "vtt").glob(f"*_{video_id}.*.vtt"))
    orig = [p for p in paths if ".fr-orig." in p.name]
    return (orig or paths or [None])[0]


def labelled_segments(video_id: str) -> list[dict] | None:
    """Segments of the step 02 transcript: start, end, text, label, voice, role, category.

    `label` is how the speaker is shown: the person's name when the voice registry
    knows it, the registry ID (V0042) for a voice nobody has named, "?" for
    unidentified speech. `voice` is the registry ID, or None.
    None when the video has not been through step 02.
    """
    step = ROOT / "data" / "02_diarize_and_speakers"
    doc_path, reg_path = step / "diarized" / f"{video_id}.json", step / "speakers.json"
    if not doc_path.exists() or not reg_path.exists():
        return None
    registry = json.loads(reg_path.read_text(encoding="utf-8"))
    mapping = registry["videos"].get(video_id)
    if mapping is None:
        return None
    doc = json.loads(doc_path.read_text(encoding="utf-8"))

    who = {}
    for local, m in mapping.items():
        voice = registry["voices"].get(m["voice"]) if m["voice"] else None
        source = voice.get("name_source") if voice else None
        who[local] = {
            "label": (voice["name"] or m["voice"]) if voice else "?",
            "voice": m["voice"] if voice else None,
            "named": bool(voice and voice["name"]),
            "role": source.get("role", "") if isinstance(source, dict) else "",
            "category": (voice.get("category") or "") if voice else "",
        }
    unknown = {"label": "?", "voice": None, "named": False, "role": "", "category": ""}
    return [
        {"start": seg["start"], "end": seg["end"], "text": seg["text"], **who.get(seg.get("speaker"), unknown)}
        for seg in doc["segments"]
    ]


def speaker_transcript(video_id: str) -> tuple[str, str] | None:
    """Transcript of step 02 as lines of '[h:mm:ss] Speaker: text', and the list of its speakers.

    None when the video has not been through step 02.
    """
    segments = labelled_segments(video_id)
    if segments is None:
        return None
    lines, seconds, roles, categories = [], {}, {}, {}
    for seg in segments:
        who = seg["label"]
        seconds[who] = seconds.get(who, 0.0) + seg["end"] - seg["start"]
        if seg["named"]:
            roles[who], categories[who] = seg["role"], seg["category"]
        t = int(seg["start"])
        lines.append(f"[{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}] {who}: {seg['text']}")

    kinds = {"host": "host of the channel", "guest": "guest", "clip": "heard in a clip", "unknown": "", "": ""}
    speakers = []
    for who in sorted(seconds, key=seconds.get, reverse=True):
        if who == "?":
            what = "speech that could not be attributed"
        elif who in roles:
            category = categories.get(who, "")
            category = "" if category in ("", "unknown", "other") else category.replace("_", " or ")
            category = {"channel or team": "channel team"}.get(category, category)
            what = ", ".join(x for x in (category, kinds.get(roles[who], "")) if x)
        else:
            what = "a voice nobody has named yet"
        speakers.append(f"{who}: {what + ', ' if what else ''}{seconds[who] / 60:.1f} min")
    return "\n".join(lines), "\n".join(speakers)


def load_prompt(source: str) -> str:
    """The instructions, keeping only the passages written for this kind of transcript.

    extract_prompt.md marks them with '<!-- captions -->', '<!-- diarized -->' and '<!-- end -->' lines.
    """
    out, keep = [], True
    for line in (HERE / "extract_prompt.md").read_text(encoding="utf-8").splitlines():
        marker = line.strip()
        if marker in ("<!-- captions -->", "<!-- diarized -->"):
            keep = marker == f"<!-- {source} -->"
        elif marker == "<!-- end -->":
            keep = True
        elif keep:
            out.append(line)
    return "\n".join(out) + "\n"


def video_input(video_id: str, source: str) -> tuple[str, str, str | None] | None:
    """(kind of transcript, transcript, speakers) for a video, or None when there is nothing to read.

    source: 'diarized', 'captions', or 'auto' (diarized when available, captions otherwise).
    """
    if source in ("auto", "diarized"):
        labelled = speaker_transcript(video_id)
        if labelled:
            return "diarized", labelled[0], labelled[1]
        if source == "diarized":
            return None
    vtt = find_vtt(video_id)
    if vtt is None:
        return None
    return "captions", timestamped_transcript(vtt.read_text(encoding="utf-8", errors="replace")), None


def output_name(video_id: str, meta: dict) -> str:
    """<date>_<id>, the same name as the caption file of the video."""
    vtt = find_vtt(video_id)
    if vtt is not None:
        return vtt.name.split(".")[0]
    return f"{meta.get('upload_date') or 'NA'}_{video_id}"


ID_LISTS = {"speakers": "p", "segments": "s", "entities": "e", "events": "v",
            "concepts": "c", "claims": "k", "references": "r", "forecasts": "f"}


def check_links(extraction: dict) -> list[str]:
    """Check the ids the items use to refer to each other; returns the problems found.

    Also adds to each claim `about_names`, the names behind the ids of `about`, so
    that the file can be read without looking every id up. (Not written by the model.)
    """
    problems, names = [], {}
    for field, letter in ID_LISTS.items():
        for n, item in enumerate(extraction.get(field, []), 1):
            ident = item.get("id", "")
            if not re.fullmatch(letter + r"\d+", ident):
                problems.append(f"{field}[{n}]: id '{ident}' is not {letter}<number>")
            elif ident in names:
                problems.append(f"{field}[{n}]: id '{ident}' used twice")
            names[ident] = item.get("name") or item.get("speaker") or item.get("title") or item.get("target") or ident
    for sp in extraction.get("speakers", []):
        if sp["entity"] and not (sp["entity"].startswith("e") and sp["entity"] in names):
            problems.append(f"speaker {sp['id']}: entity '{sp['entity']}' does not exist")
    for claim in extraction.get("claims", []):
        for ref in (target["id"] for target in claim["about"]):
            if not (ref[:1] in "evc" and ref in names):
                problems.append(f"claim {claim['id']}: about '{ref}' does not exist")
        ref = claim["speaker_id"]
        if ref and not (ref[:1] in "pe" and ref in names):
            problems.append(f"claim {claim['id']}: speaker_id '{ref}' does not exist")
        claim["about_names"] = [names.get(target["id"], "?") for target in claim["about"]]
    for forecast in extraction.get("forecasts", []):
        for ref in forecast["about"]:
            if not (ref[:1] in "ev" and ref in names):
                problems.append(f"forecast {forecast['id']}: about '{ref}' does not exist")
        ref = forecast["speaker_id"]
        if ref and not (ref[:1] in "pe" and ref in names):
            problems.append(f"forecast {forecast['id']}: speaker_id '{ref}' does not exist")
        forecast["about_names"] = [names.get(ref, "?") for ref in forecast["about"]]
    return problems


def parse_answer(choice: dict, schema: dict) -> tuple[dict, list[str]]:
    """The extraction held in a model's answer, and its link problems. Raises ValueError when the
    answer is cut off, declined, or not the requested JSON. (Shared with extract_batch.py.)"""
    try:
        if choice.get("finish_reason") != "stop":
            raise ValueError(f"finish_reason '{choice.get('finish_reason')}'")
        extraction = json.loads(choice["message"]["content"])
        missing = [k for k in schema["required"] if k not in extraction]
        if missing:
            raise ValueError(f"missing fields {missing}")
        for field in ("segments", "events", "concepts", "claims", "references", "forecasts"):
            for item in extraction[field]:  # "[[0:00:34]]" or "[0:00:34]" -> "0:00:34"
                item["start"] = str(item.get("start", "")).strip("[] ")
                if "end" in item:
                    item["end"] = str(item["end"]).strip("[] ")
        return extraction, check_links(extraction)
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"{type(e).__name__}: {e}") from e


def voices_of(video_id: str, kind: str) -> dict:
    """Which voice of the registry each speaker label is, at the time of the extraction."""
    return {s["label"]: s["voice"] for s in (labelled_segments(video_id) or [])} if kind == "diarized" else {}


def load_metadata() -> dict:
    path = ROOT / "data" / "01_caption_and_metadata" / "metadata.jsonl"
    rows = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    return {row["id"]: row for row in rows}


def build_user_message(meta: dict, transcript: str, speakers: str | None = None) -> str:
    return (
        "<video>\n"
        f"<id>{meta.get('id', '')}</id>\n"
        f"<title>{meta.get('title', '')}</title>\n"
        f"<upload_date>{meta.get('upload_date', '')}</upload_date>\n"
        f"<description>\n{meta.get('description', '')}\n</description>\n"
        + (f"<speakers>\n{speakers}\n</speakers>\n" if speakers else "")
        + f"<transcript>\n{transcript}\n</transcript>\n"
        "</video>"
    )


def api_key() -> str | None:
    key = os.environ.get("LLM_API_KEY", "").strip()
    token_file = ROOT / setting("LLM_KEY_FILE", ".llm-token")
    if not key and token_file.exists():
        key = token_file.read_text(encoding="utf-8").strip()
    return key or None


def call_model(key: str, body: dict) -> dict:
    if not API_BASE or not body.get("model"):
        raise SystemExit("Set LLM_API and LLM_MODEL in .local.env (or give --model).")
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=900) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video_ids", nargs="+", metavar="VIDEO_ID")
    ap.add_argument("--dry-run", action="store_true", help="show sizes, do not call the API")
    ap.add_argument("--force", action="store_true", help="redo videos that already have an extraction")
    ap.add_argument("--source", choices=["auto", "diarized", "captions"], default="auto",
                    help="transcript to read: with speaker names (step 02), plain captions, "
                         "or auto = with speaker names when the video has them (default)")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="model id (default: LLM_MODEL of .local.env)")
    ap.add_argument("--tag", help="suffix for the output folder, to keep runs with different prompts apart")
    ap.add_argument("--max-tokens", type=int, default=32000, help="output limit (default 32000)")
    ap.add_argument("--retries", type=int, default=2,
                    help="tries again after a failure that may not last: answer cut off, provider or network error (default 2)")
    ap.add_argument("--effort", choices=["low", "medium", "high"],
                    help="reasoning effort, for models that support it (default: the model's own)")
    args = ap.parse_args()

    if not args.model:
        print("Set LLM_MODEL in .local.env or give --model.", file=sys.stderr)
        return 1
    schema = json.loads((HERE / "extract_schema.json").read_text(encoding="utf-8"))
    metadata = load_metadata()
    out_dir = ROOT / "data" / "03_extraction" / "extract" / args.model.replace("/", "_").replace(":", "_")
    if args.tag:
        out_dir = out_dir.with_name(f"{out_dir.name}_{args.tag}")
    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)

    key = api_key()
    if not key and not args.dry_run:
        print(NO_KEY, file=sys.stderr)
        return 1
    totals = {"input": 0, "output": 0, "cost": 0.0}
    failed = []
    for video_id in args.video_ids:
        meta = metadata.get(video_id, {"id": video_id})
        out = out_dir / f"{output_name(video_id, meta)}.json"
        if out.exists() and not args.force and not args.dry_run:
            print(f"{video_id}: already extracted ({out.relative_to(ROOT)}), skipped")
            continue
        found = video_input(video_id, args.source)
        if found is None:
            what = "no speaker-labelled transcript (step 02)" if args.source == "diarized" else "no transcript"
            print(f"{video_id}: {what}, skipped", file=sys.stderr)
            failed.append(video_id)
            continue
        kind, transcript, speakers = found
        system = load_prompt(kind)
        user = build_user_message(meta, transcript, speakers)

        if args.dry_run:
            print(f"{video_id}: {meta.get('title', '?')}\n  {kind} transcript, {len(user):,} characters, "
                  f"{len(user.split()):,} words, {transcript.count(chr(10)) + 1} timestamped lines")
            continue

        body = {
            "model": args.model,
            "max_tokens": args.max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "video_extraction", "strict": True, "schema": schema},
            },
            # only route to providers that honour the schema; report the cost of the call
            "provider": {"require_parameters": True},
            "usage": {"include": True},
        }
        if args.effort:
            body["reasoning"] = {"effort": args.effort}
        # A call can fail for reasons that do not last (answer cut off, provider error, network):
        # try again, up to --retries times. What was spent on failed tries is counted in the total.
        extraction = None
        for attempt in range(1, args.retries + 2):
            why = None
            try:
                reply = call_model(key, body)
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", errors="replace")[:500]
                if e.code in (401, 402, 403):  # bad key or no credit: no point continuing
                    print(f"{video_id}: HTTP {e.code} from the API: {detail}", file=sys.stderr)
                    return 1
                why = f"HTTP {e.code} from the API: {detail}"
                if e.code < 500 and e.code not in (408, 409, 429):  # a refused request stays refused
                    print(f"{video_id}: {why}", file=sys.stderr)
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
                why = f"network error: {e}"
            else:
                usage = reply.get("usage") or {}
                totals["input"] += usage.get("prompt_tokens", 0)
                totals["output"] += usage.get("completion_tokens", 0)
                totals["cost"] += usage.get("cost") or 0.0
                if "error" in reply or not reply.get("choices"):
                    why = f"API error: {json.dumps(reply.get('error', reply))[:500]}"
                else:
                    try:
                        extraction, problems = parse_answer(reply["choices"][0], schema)
                        break
                    except ValueError as e:
                        why = f"unusable answer ({e})"
            last = attempt > args.retries
            print(f"{video_id}: {why}; " + ("nothing written" if last else f"try {attempt + 1} of {args.retries + 1} in {20 * attempt} s"),
                  file=sys.stderr, flush=True)
            if not last:
                time.sleep(20 * attempt)
        if extraction is None:
            failed.append(video_id)
            continue
        result = {
            "video": {k: meta.get(k) for k in ("id", "title", "upload_date", "duration", "webpage_url")},
            "model": reply.get("model", args.model),
            "provider": reply.get("provider"),
            "effort": args.effort,
            "transcript_source": kind,
            # which voice of the registry each speaker label was, at the time of the extraction
            "voices": voices_of(video_id, kind),
            "usage": {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "cost")},
            "link_problems": problems,
            "extraction": extraction,
        }
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{video_id}: {out.relative_to(ROOT)}  "
              + ", ".join(f"{len(extraction[k])} {k}" for k in ("speakers", "entities", "events", "concepts", "claims", "references"))
              + f"  [{usage.get('prompt_tokens', 0):,} in / {usage.get('completion_tokens', 0):,} out, "
              + f"${usage.get("cost") or 0:.4f}, {result['model']}]")
        for problem in problems:
            print(f"  link problem: {problem}", file=sys.stderr)

    if not args.dry_run and (totals["input"] or totals["output"]):
        print(f"total: {totals['input']:,} input + {totals['output']:,} output tokens, ${totals["cost"]:.4f} as reported by the API")
    if failed:
        print(f"{len(failed)} video(s) not extracted: {' '.join(failed)}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
