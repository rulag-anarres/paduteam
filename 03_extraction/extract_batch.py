#!/usr/bin/env python3
"""Same extraction as extract.py, through the Batch API of the provider (asynchronous: the answers come
when the whole batch is done).

usage: extract_batch.py submit [--model MODEL] [--tag TAG] [--source S] [--max-tokens N] [--force] VIDEO_ID [VIDEO_ID ...]
       extract_batch.py fetch  BATCH_ID [--wait]
       extract_batch.py cancel BATCH_ID

submit sends one batch and prints its id; a record is kept in data/03_extraction/batches/<id>.json.
fetch  writes data/03_extraction/extract/<model>_<tag>/<date>_<id>.json for each finished video
       (<model>_batch without --tag): the same folder and the same files as extract.py with the
       same --tag, so both can fill one run. With --wait it polls once a minute until the batch
       is finished. Videos whose answer is unusable are listed with the command to redo them.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract  # noqa: E402  (shared transcript, prompt and key handling)

ROOT = extract.ROOT
API = extract.API_BASE + "/batches"
FINAL = {"completed", "failed", "expired", "cancelled"}


def call(key: str, url: str, body: dict | None = None, method: str | None = None) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method=method or ("POST" if body is not None else "GET"),
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.loads(response.read().decode("utf-8"))


def out_dir_for(model: str, tag: str | None) -> Path:
    return ROOT / "data" / "03_extraction" / "extract" / (model.replace("/", "_").replace(":", "_") + "_" + (tag or "batch"))


def submit(args, key: str) -> int:
    schema = json.loads((extract.HERE / "extract_schema.json").read_text(encoding="utf-8"))
    metadata = extract.load_metadata()
    out_dir = out_dir_for(args.model, args.tag)
    requests, sources, voices = [], {}, {}
    for video_id in args.video_ids:
        meta = metadata.get(video_id, {"id": video_id})
        if (out_dir / f"{extract.output_name(video_id, meta)}.json").exists() and not args.force:
            print(f"{video_id}: already extracted, skipped")
            continue
        found = extract.video_input(video_id, args.source)
        if found is None:
            what = "no speaker-labelled transcript (step 02)" if args.source == "diarized" else "no transcript"
            print(f"{video_id}: {what}, skipped", file=sys.stderr)
            continue
        kind, transcript, speakers = found
        system = extract.load_prompt(kind)
        sources[video_id] = kind
        voices[video_id] = extract.voices_of(video_id, kind)  # as the transcript sent was labelled
        requests.append({
            "custom_id": video_id,
            "body": {
                "max_tokens": args.max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": extract.build_user_message(meta, transcript, speakers)},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "video_extraction", "strict": True, "schema": schema},
                },
            },
        })
    if not requests:
        print("nothing to submit")
        return 0
    # endpoint and model must come before requests in the body
    batch = call(key, API, {"endpoint": "/v1/chat/completions", "model": args.model, "requests": requests})
    record = ROOT / "data" / "03_extraction" / "batches" / f"{batch['id']}.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"id": batch["id"], "model": args.model, "tag": args.tag,
                                  "videos": [r["custom_id"] for r in requests],
                                  "transcript_source": sources, "voices": voices}, indent=2) + "\n")
    kinds = ", ".join(f"{list(sources.values()).count(k)} {k}" for k in sorted(set(sources.values())))
    print(f"submitted {len(requests)} videos ({kinds}) as batch {batch['id']} (status {batch.get('status')})")
    print(f"next: extract_batch.py fetch {batch['id']} --wait")
    return 0


def fetch(args, key: str) -> int:
    while True:
        batch = call(key, f"{API}/{args.batch_id}")
        status, counts = batch.get("status"), batch.get("request_counts") or {}
        print(f"batch {args.batch_id}: {status}  {counts}", flush=True)
        if status in FINAL or not args.wait:
            break
        time.sleep(60)
    if status != "completed":
        if status in FINAL:
            print(f"batch ended as '{status}': {json.dumps(batch.get('error'))}", file=sys.stderr)
            return 1
        return 0  # still running; run fetch again later

    items, cursor = [], None
    while True:
        page = call(key, f"{API}/{args.batch_id}/results?limit=500" + (f"&cursor={cursor}" if cursor else ""))
        items += page.get("data", [])
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            break

    # name the output folder after the model as submitted, not the dated slug the API reports back
    record = ROOT / "data" / "03_extraction" / "batches" / f"{args.batch_id}.json"
    saved = json.loads(record.read_text()) if record.exists() else {}
    model = saved.get("model") or batch.get("model", "unknown")
    sources = saved.get("transcript_source", {})
    schema = json.loads((extract.HERE / "extract_schema.json").read_text(encoding="utf-8"))
    metadata = extract.load_metadata()
    out_dir = out_dir_for(model, saved.get("tag"))
    out_dir.mkdir(parents=True, exist_ok=True)
    failed = []
    for item in items:
        video_id = item.get("custom_id")
        try:
            if item.get("error") or not item.get("response"):
                raise ValueError(json.dumps(item.get("error"))[:300])
            reply = item["response"]["body"]
            extraction, problems = extract.parse_answer(reply["choices"][0], schema)
        except (ValueError, KeyError, TypeError, IndexError) as e:
            print(f"{video_id}: unusable result ({e}), nothing written", file=sys.stderr)
            failed.append(video_id)
            continue
        meta = metadata.get(video_id, {"id": video_id})
        usage = reply.get("usage") or {}
        out = out_dir / f"{extract.output_name(video_id, meta)}.json"
        out.write_text(json.dumps({
            "video": {k: meta.get(k) for k in ("id", "title", "upload_date", "duration", "webpage_url")},
            "model": reply.get("model", model),
            "batch": args.batch_id,
            "transcript_source": sources.get(video_id, "captions"),
            "voices": saved.get("voices", {}).get(video_id, {}),
            "usage": {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "cost")},
            "link_problems": problems,
            "extraction": extraction,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{video_id}: {out.relative_to(ROOT)}  "
              + ", ".join(f"{len(extraction[k])} {k}" for k in ("speakers", "entities", "events", "concepts", "claims", "references"))
              + f"  [{usage.get('prompt_tokens', 0):,} in / {usage.get('completion_tokens', 0):,} out]")
        for problem in problems:
            print(f"  link problem: {problem}", file=sys.stderr)
    total = batch.get("usage") or {}
    print(f"batch total: {total.get('prompt_tokens', 0):,} input + {total.get('completion_tokens', 0):,} output tokens, "
          f"${total.get('cost') or 0:.4f} charged by the API")
    missing = [v for v in saved.get("videos", []) if v not in {i.get("custom_id") for i in items}]
    if missing:
        print(f"{len(missing)} video(s) of the batch have no result: {' '.join(missing)}", file=sys.stderr)
    redo = failed + missing
    if redo:
        tag = f" --tag {saved['tag']}" if saved.get("tag") else " --tag batch"
        print(f"to redo them one by one (with retries):\n  python3 -I 03_extraction/extract.py --model {model}{tag} "
              f"{' '.join(redo)}", file=sys.stderr)
    return 1 if redo else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("submit")
    s.add_argument("video_ids", nargs="+", metavar="VIDEO_ID")
    s.add_argument("--model", default=extract.DEFAULT_MODEL, help="model id (default: LLM_MODEL of .local.env)")
    s.add_argument("--max-tokens", type=int, default=32000)
    s.add_argument("--force", action="store_true")
    s.add_argument("--tag", help="suffix of the output folder, as for extract.py (default: batch)")
    s.add_argument("--source", choices=["auto", "diarized", "captions"], default="auto",
                   help="transcript to read: with speaker names (step 02), plain captions, or auto (default)")
    f = sub.add_parser("fetch")
    f.add_argument("batch_id")
    f.add_argument("--wait", action="store_true")
    c = sub.add_parser("cancel")
    c.add_argument("batch_id")
    args = ap.parse_args()

    if not extract.API_BASE or (args.command == "submit" and not args.model):
        print("Set LLM_API and LLM_MODEL in .local.env (or give --model).", file=sys.stderr)
        return 1
    key = extract.api_key()
    if not key:
        print(extract.NO_KEY, file=sys.stderr)
        return 1
    try:
        if args.command == "submit":
            return submit(args, key)
        if args.command == "fetch":
            return fetch(args, key)
        print(json.dumps(call(key, f"{API}/{args.batch_id}/cancel", method="POST"), indent=2)[:600])
        return 0
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code} from the API: {e.read().decode('utf-8', errors='replace')[:600]}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"network error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
