#!/usr/bin/env python3
"""Keep a registry of voices across videos and give them names.

Diarization labels (SPEAKER_00, ...) are local to one video. This script
compares each speaker's voice print with the voices already known, reuses
the known voice when it matches and registers a new one otherwise. Names
are given by hand, once per voice.

    02_diarize_and_speakers/speakers.py update data/02_diarize_and_speakers/diarized/*.json   # match or register
    02_diarize_and_speakers/speakers.py suggest                       # ask a model to name new voices
    02_diarize_and_speakers/speakers.py list                          # voices, unnamed first
    02_diarize_and_speakers/speakers.py accept V0002                  # take the suggested name
    02_diarize_and_speakers/speakers.py category V0002 politician     # set what kind of public figure it is
    02_diarize_and_speakers/speakers.py categorize                    # ask a model for the missing categories
    02_diarize_and_speakers/speakers.py name V0001 "Some Name"
    02_diarize_and_speakers/speakers.py merge V0007 V0001             # V0007 was V0001 all along
    02_diarize_and_speakers/speakers.py show oOOKEVzftw4              # labels of one video

`suggest` sends each video that has unnamed voices to a language model, with the
speaker-labelled transcript, title and description. A name is applied when
the transcript states it and the quoted evidence is found verbatim;
otherwise it is kept as a suggestion to accept or ignore.

The registry is data/02_diarize_and_speakers/speakers.json.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import urllib.error
from pathlib import Path

REGISTRY = Path("data/02_diarize_and_speakers/speakers.json")
MATCH = 0.65       # cosine similarity above which two voice prints are the same voice
MIN_NEW = 30.0     # seconds of speech needed to register an unknown voice
N_EXAMPLES = 3
SUGGEST_MODEL = None  # LLM_MODEL of .local.env, read when a model step runs
MAX_TRIES = 3      # videos tried per voice before giving up on naming it

# what kind of public figure a person is: the list is the one of the extraction schema
# (entities.category), so that people heard and people talked about are on one scale
CATEGORIES = [
    c for c in json.loads(
        (Path(__file__).resolve().parent.parent / "03_extraction" / "extract_schema.json").read_text(encoding="utf-8")
    )["properties"]["entities"]["items"]["properties"]["category"]["enum"]
    if c != "not_applicable"
]
CATEGORY_HELP = """\
- category: what kind of public figure the person is, whatever they do in this video: \
"channel_team" (hosts and members of PaduTeam), "politician" (elected officials, candidates, \
party leaders and staff), "journalist_media" (journalists, presenters, columnists, media owners), \
"influencer_creator" (people known for their own online channel or account), "activist_union" \
(union and association figures, activists), "expert_academic" (researchers, academics, authors \
invited for their expertise), "other" (a known kind that fits none of these), "unknown" (you \
cannot tell, or name is null). Choose the activity the person is mainly known for."""

SUGGEST_SYSTEM = """You identify speakers in a French political commentary video from the \
PaduTeam YouTube channel. Hosts comment on clips (TV, radio, social media) of other people.

The transcript is labelled by voice. Labels like V0007 are voices nobody has named yet; \
labels that are names are already identified; "other" is unidentified short speech. \
For every voice listed under "Voices to identify", say who it is.

- role: "host" for the channel's own presenters, "guest" for someone invited in the video, \
"clip" for a person heard in a commented clip, "unknown" otherwise.
- confidence "explicit": the transcript itself states the name in direct relation to this \
voice: another speaker addresses it by name, it gives its own name, or the hosts announce \
by name whose clip is about to play (or just played) and this voice is that clip.
- confidence "inferred": deduced from the title, the description, the topic, or what the \
voice says about itself, without the name being tied to it in the transcript.
- confidence "unknown": name is null. Prefer this to a guess. Never name someone only \
from their opinions. A journalist or interviewer in a clip is usually unknown.
- evidence: a short quote copied exactly from the transcript (one line, at most 25 words) \
that contains the name as written there, with evidence_at the timestamp of its line. \
Empty strings when there is none.
- name: as commonly written ("Raphaël Glucksmann"), or the name the hosts use for each \
other. The transcript is automatic and misspells names ("Montpadu" is "mon Padu"): correct \
the spelling in name, but keep the quote exactly as in the transcript.
- reason: one sentence, in English.
""" + CATEGORY_HELP

SUGGEST_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["voices"],
    "properties": {
        "voices": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["voice", "name", "role", "category", "confidence", "evidence_at", "evidence", "reason"],
                "properties": {
                    "voice": {"type": "string"},
                    "name": {"type": ["string", "null"]},
                    "role": {"type": "string", "enum": ["host", "guest", "clip", "unknown"]},
                    "category": {"type": "string", "enum": CATEGORIES},
                    "confidence": {"type": "string", "enum": ["explicit", "inferred", "unknown"]},
                    "evidence_at": {"type": "string"},
                    "evidence": {"type": "string"},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}


def unit(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def load() -> dict:
    if REGISTRY.exists():
        return json.loads(REGISTRY.read_text(encoding="utf-8"))
    return {"voices": {}, "videos": {}}


def save(reg: dict) -> None:
    REGISTRY.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")


def fmt(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def youtube_url(video: str, at: str) -> str:
    """Link that opens the video at a '[h:mm:ss]' timestamp (at its start when there is none)."""
    parts = [int(x) for x in re.findall(r"\d+", at)][-3:]
    seconds = sum(n * 60 ** k for k, n in enumerate(reversed(parts)))
    return f"https://www.youtube.com/watch?v={video}" + (f"&t={seconds}s" if parts else "")


def label(reg: dict, vid: str | None) -> str:
    if vid is None:
        return "other"
    return reg["voices"][vid]["name"] or vid


def cmd_update(reg: dict, files: list[Path], force: bool) -> None:
    for path in sorted(files):
        video = path.stem
        if video in reg["videos"] and not force:
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        embeddings = doc.get("speaker_embeddings") or {}
        speech: dict[str, float] = {}
        segs: dict[str, list[dict]] = {}
        for seg in doc["segments"]:
            sp = seg.get("speaker")
            if sp:
                speech[sp] = speech.get(sp, 0.0) + seg["end"] - seg["start"]
                segs.setdefault(sp, []).append(seg)
        mapping: dict[str, dict] = {}
        # longest speakers first, so the registry is built from the best voice prints
        for sp in sorted(speech, key=speech.get, reverse=True):
            if sp not in embeddings:
                mapping[sp] = {"voice": None, "seconds": round(speech[sp], 1)}
                continue
            emb = unit(embeddings[sp])
            best, score = None, -1.0
            for vid, voice in reg["voices"].items():
                s = cos(emb, voice["embedding"])
                if s > score:
                    best, score = vid, s
            if best is not None and score >= MATCH:
                voice = reg["voices"][best]
                w_old, w_new = voice["seconds"], speech[sp]
                voice["embedding"] = unit(
                    [(a * w_old + b * w_new) for a, b in zip(voice["embedding"], emb)]
                )
                voice["seconds"] = round(w_old + w_new, 1)
                if video not in voice["videos"]:
                    voice["videos"].append(video)
                mapping[sp] = {"voice": best, "score": round(score, 2), "seconds": round(speech[sp], 1)}
            elif speech[sp] >= MIN_NEW:
                vid = f"V{len(reg['voices']) + 1:04d}"
                longest = sorted(segs[sp], key=lambda s: s["end"] - s["start"], reverse=True)
                reg["voices"][vid] = {
                    "name": None,
                    "seconds": round(speech[sp], 1),
                    "videos": [video],
                    "first_seen": {"video": video, "speaker": sp},
                    "examples": [
                        {
                            "url": f"https://www.youtube.com/watch?v={video}&t={int(s['start'])}s",
                            "at": fmt(s["start"]),
                            "text": s["text"].strip()[:200],
                        }
                        for s in sorted(longest[:N_EXAMPLES], key=lambda s: s["start"])
                    ],
                    "embedding": emb,
                }
                mapping[sp] = {"voice": vid, "new": True, "seconds": round(speech[sp], 1)}
            else:
                near = round(score, 2) if best else None
                mapping[sp] = {"voice": None, "nearest": best, "score": near, "seconds": round(speech[sp], 1)}
        reg["videos"][video] = mapping
        parts = []
        for sp, m in mapping.items():
            tag = label(reg, m["voice"]) + (" (new)" if m.get("new") else "")
            parts.append(f"{sp[-2:]}={tag} {m['seconds'] / 60:.1f}min")
        print(f"{video}: " + ", ".join(parts))


def labelled_transcript(reg: dict, video: str, directory: Path) -> str:
    """One line per turn, labelled with the voice's name or registry ID."""
    doc = json.loads((directory / f"{video}.json").read_text(encoding="utf-8"))
    mapping = reg["videos"][video]
    lines: list[str] = []
    cur, start, text = None, 0.0, []
    for seg in doc["segments"]:
        who = label(reg, mapping.get(seg.get("speaker"), {}).get("voice"))
        if who != cur:
            if text:
                lines.append(f"[{fmt(start)}] {cur}: {' '.join(text)}")
            cur, start, text = who, seg["start"], []
        text.append(seg["text"].strip())
    if text:
        lines.append(f"[{fmt(start)}] {cur}: {' '.join(text)}")
    return "\n".join(lines)


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def cmd_suggest(reg: dict, directory: Path, model: str, dry_run: bool) -> int:
    # the model call and the metadata reader live with the extraction step
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "03_extraction"))
    from extract import DEFAULT_MODEL, NO_KEY, api_key, call_model, load_metadata
    model = model or DEFAULT_MODEL

    key = api_key()
    if not key and not dry_run:
        print(NO_KEY, file=sys.stderr)
        return 1
    metadata = load_metadata()
    cost = 0.0
    for video, mapping in reg["videos"].items():
        todo = []
        for m in mapping.values():
            v = reg["voices"].get(m["voice"]) if m["voice"] else None
            tried = v.get("tried", []) if v else []
            if v and v["name"] is None and video not in tried and len(tried) < MAX_TRIES:
                todo.append(m["voice"])
        todo = sorted(set(todo))
        if not todo:
            continue
        meta = metadata.get(video, {})
        transcript = labelled_transcript(reg, video, directory)
        known = sorted({label(reg, m["voice"]) for m in mapping.values()
                        if m["voice"] and reg["voices"][m["voice"]]["name"]})
        user = (
            f"Title: {meta.get('title', '?')}\nUpload date: {meta.get('upload_date', '?')}\n"
            f"Description:\n{(meta.get('description') or '')[:800]}\n\n"
            f"Already identified in this video: {', '.join(known) or 'nobody'}\n"
            f"Voices to identify: {', '.join(todo)}\n\nTranscript:\n{transcript}"
        )
        if dry_run:
            print(f"{video}: would ask about {', '.join(todo)} ({len(user):,} characters)")
            continue
        body = {
            "model": model,
            "max_tokens": 4000,
            "messages": [{"role": "system", "content": SUGGEST_SYSTEM}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "voice_names", "strict": True, "schema": SUGGEST_SCHEMA},
            },
            "provider": {"require_parameters": True},
            "usage": {"include": True},
        }
        try:
            reply = call_model(key, body)
            answer = json.loads(reply["choices"][0]["message"]["content"])
        except urllib.error.HTTPError as e:
            print(f"{video}: HTTP {e.code} from the API: {e.read().decode('utf-8', 'replace')[:300]}", file=sys.stderr)
            if e.code in (401, 402, 403):
                break
            continue
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, json.JSONDecodeError) as e:
            print(f"{video}: no usable answer: {e}", file=sys.stderr)
            continue
        cost += (reply.get("usage") or {}).get("cost") or 0.0
        haystack = squash(transcript)
        by_voice = {a["voice"]: a for a in answer["voices"]}
        for vid in todo:
            voice = reg["voices"][vid]
            voice.setdefault("tried", []).append(video)
            a = by_voice.get(vid)
            if not a or not a["name"] or a["confidence"] == "unknown":
                print(f"{video}  {vid}  no name found")
                continue
            quote_ok = bool(a["evidence"]) and squash(a["evidence"]) in haystack
            proposal = {
                "name": a["name"], "role": a["role"], "category": a["category"], "confidence": a["confidence"],
                "video": video, "at": a["evidence_at"], "url": youtube_url(video, a["evidence_at"]),
                "evidence": a["evidence"],
                "evidence_verified": quote_ok, "reason": a["reason"], "model": model,
            }
            if a["confidence"] == "explicit" and quote_ok:
                voice["name"], voice["name_source"] = a["name"], proposal
                voice["category"] = a["category"]
                voice.pop("suggestion", None)
                state = "named"
            else:
                voice["suggestion"] = proposal
                state = "suggested" if quote_ok or not a["evidence"] else "suggested (quote not found in transcript)"
            same = [o for o, ov in reg["voices"].items() if o != vid and ov["name"] == a["name"]]
            hint = f"  -- same name as {', '.join(same)}: merge?" if same else ""
            print(f"{video}  {vid}  {state}: {a['name']} ({a['category']}, {a['role']}) [{a['evidence_at']}] \"{a['evidence']}\"{hint}")
        save(reg)
    if not dry_run:
        print(f"cost: ${cost:.4f} as reported by the API")
    return 0


CATEGORIZE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["voices"],
    "properties": {"voices": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["voice", "category"],
        "properties": {"voice": {"type": "string"}, "category": {"type": "string", "enum": CATEGORIES}},
    }}},
}


def cmd_categorize(reg: dict, model: str, dry_run: bool) -> int:
    """One model call for all named voices that have no category yet."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "03_extraction"))
    from extract import DEFAULT_MODEL, NO_KEY, api_key, call_model
    model = model or DEFAULT_MODEL

    todo = {vid: v for vid, v in reg["voices"].items() if v["name"] and not v.get("category")}
    if not todo:
        print("every named voice has a category")
        return 0
    lines = []
    for vid, v in todo.items():
        src = v.get("name_source") if isinstance(v.get("name_source"), dict) else {}
        context = "; ".join(x for x in (src.get("role", ""), src.get("reason", ""), src.get("evidence", "")) if x)
        lines.append(f"{vid} | {v['name']} | {context}")
    if dry_run:
        print("\n".join(lines))
        return 0
    key = api_key()
    if not key:
        print(NO_KEY, file=sys.stderr)
        return 1
    system = (
        "These people are heard in videos of PaduTeam, a French YouTube channel of political commentary. "
        "Each line gives a voice ID, the person's name, and how the name was found (role in the video, "
        "reason, quote). Give each voice a category.\n" + CATEGORY_HELP
    )
    body = {
        "model": model, "max_tokens": 8000,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": "\n".join(lines)}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "voice_categories", "strict": True, "schema": CATEGORIZE_SCHEMA}},
        "provider": {"require_parameters": True}, "usage": {"include": True},
    }
    try:
        reply = call_model(key, body)
        answer = json.loads(reply["choices"][0]["message"]["content"])
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, KeyError, IndexError, json.JSONDecodeError) as e:
        print(f"no usable answer: {e}", file=sys.stderr)
        return 1
    for a in answer["voices"]:
        if a["voice"] in todo:
            reg["voices"][a["voice"]]["category"] = a["category"]
            reg["voices"][a["voice"]]["category_source"] = model
            print(f"{a['voice']}  {todo[a['voice']]['name']:28s} {a['category']}")
    save(reg)
    print(f"cost: ${(reply.get('usage') or {}).get('cost') or 0:.4f} as reported by the API")
    return 0


def cmd_list(reg: dict, show_all: bool) -> None:
    voices = sorted(reg["voices"].items(), key=lambda kv: (kv[1]["name"] is not None, -kv[1]["seconds"]))
    for vid, v in voices:
        print(f"{vid}  {v['name'] or '(unnamed)':24s} {v.get('category') or '-':18s} "
              f"{v['seconds'] / 60:6.1f} min  {len(v['videos'])} video(s)")
        if v["name"] is None and v.get("suggestion"):
            sg = v["suggestion"]
            print(f"       suggested: {sg['name']} ({sg['role']}, {sg['confidence']}) -- {sg['reason']}")
        if v["name"] is None or show_all:
            for ex in v["examples"]:
                print(f"       {ex['url']}  [{ex['at']}] {ex['text'][:110]}")


def cmd_show(reg: dict, video: str) -> None:
    for sp, m in reg["videos"][video].items():
        extra = f" score {m['score']}" if m.get("score") is not None else ""
        print(f"{sp}  {label(reg, m['voice']):20s} {m['seconds'] / 60:5.1f} min{extra}")


def cmd_merge(reg: dict, src: str, dst: str) -> None:
    a, b = reg["voices"].pop(src), reg["voices"][dst]
    b["embedding"] = unit([x * a["seconds"] + y * b["seconds"] for x, y in zip(a["embedding"], b["embedding"])])
    b["seconds"] = round(a["seconds"] + b["seconds"], 1)
    b["videos"] = sorted(set(a["videos"]) | set(b["videos"]))
    for mapping in reg["videos"].values():
        for m in mapping.values():
            if m["voice"] == src:
                m["voice"] = dst
    print(f"{src} merged into {dst} ({label(reg, dst)})")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("update")
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--force", action="store_true", help="redo videos already in the registry")
    p = sub.add_parser("list")
    p.add_argument("--all", action="store_true", help="show examples for named voices too")
    p = sub.add_parser("suggest")
    p.add_argument("--dir", type=Path, default=Path("data/02_diarize_and_speakers/diarized"), help="folder of the diarized JSON files")
    p.add_argument("--model", default=SUGGEST_MODEL)
    p.add_argument("--dry-run", action="store_true", help="show what would be asked, without calling the model")
    p = sub.add_parser("accept")
    p.add_argument("voice")
    p = sub.add_parser("category")
    p.add_argument("voice")
    p.add_argument("category", choices=CATEGORIES)
    p = sub.add_parser("categorize")
    p.add_argument("--model", default=SUGGEST_MODEL)
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("name")
    p.add_argument("voice")
    p.add_argument("name")
    p = sub.add_parser("merge")
    p.add_argument("src")
    p.add_argument("dst")
    p = sub.add_parser("show")
    p.add_argument("video")
    args = ap.parse_args()

    reg = load()
    if args.cmd == "update":
        cmd_update(reg, args.files, args.force)
    elif args.cmd == "list":
        cmd_list(reg, args.all)
        return 0
    elif args.cmd == "show":
        cmd_show(reg, args.video)
        return 0
    elif args.cmd == "suggest":
        return cmd_suggest(reg, args.dir, args.model, args.dry_run)
    elif args.cmd == "accept":
        voice = reg["voices"][args.voice]
        if not voice.get("suggestion"):
            print(f"{args.voice} has no suggestion", file=sys.stderr)
            return 1
        voice["name_source"] = voice.pop("suggestion")
        voice["name"] = voice["name_source"]["name"]
        if voice["name_source"].get("category"):
            voice["category"] = voice["name_source"]["category"]
        print(f"{args.voice} named {voice['name']}")
    elif args.cmd == "category":
        reg["voices"][args.voice]["category"] = args.category
        reg["voices"][args.voice]["category_source"] = "manual"
    elif args.cmd == "categorize":
        return cmd_categorize(reg, args.model, args.dry_run)
    elif args.cmd == "name":
        reg["voices"][args.voice]["name"] = args.name
        reg["voices"][args.voice]["name_source"] = "manual"
    elif args.cmd == "merge":
        cmd_merge(reg, args.src, args.dst)
    save(reg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
