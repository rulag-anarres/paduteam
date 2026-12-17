#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11,<3.13"
# dependencies = ["fastembed", "umap-learn", "numpy"]
# ///
"""Places the videos of a run by subject: a vector per video, from the same local model as the concepts.

usage: uv run 06_cross_video/embed_videos.py RUN [--near N]

Reads   data/04_enrichment_and_checks/<RUN>/*.json   (enrich.py)
Writes  data/06_cross_video/<RUN>/video_vectors.npz  the vectors, kept from one run to the next
        data/06_cross_video/<RUN>/video_map.json     for each video: its nearest videos with their similarity, and a
                                                     position on a 2D map (UMAP)

A video is described by its title, its summary, the titles of its segments and the names of its concepts, all written by
the extraction. Nothing is sent anywhere (see 05_canonical_names/embed_concepts.py, whose functions are used here).
07_browsing_tool/build.py reads video_map.json: the "Carte des vidéos" tab of the channel page and the "Vidéos proches"
line of each video page. Videos and concepts are not placed on one map: a summary and a definition are texts of different
kinds, which the model would set apart whatever they say.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "05_canonical_names"))
from embed_concepts import MODEL, flatten, vectors_for  # noqa: E402


def text_of(doc: dict) -> str:
    parts = [doc["video"].get("title") or "", doc["summary"], " ; ".join(s["title"] for s in doc["segments"] if s.get("title")),
             "Concepts : " + ", ".join(c["name"] for c in doc["concepts"]) if doc["concepts"] else ""]
    return ("query: " + " ".join(p for p in parts if p)).replace("\n", " ").strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", metavar="RUN")
    ap.add_argument("--near", type=int, default=6, help="nearest videos kept for each video (default 6)")
    args = ap.parse_args()
    docs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "data" / "04_enrichment_and_checks" / args.run).glob("*.json"))]
    if len(docs) < 20:
        print("too few videos for a map", file=sys.stderr)
        return 1
    folder = ROOT / "data" / "06_cross_video" / args.run
    folder.mkdir(parents=True, exist_ok=True)
    ids = [d["video"]["id"] for d in docs]
    vectors = vectors_for(folder / "video_vectors.npz", [text_of(d) for d in docs], "videos")
    similarity = vectors @ vectors.T
    np.fill_diagonal(similarity, -1.0)
    order = np.argsort(-similarity, axis=1)[:, :args.near]
    target = folder / "video_map.json"
    before = json.loads(target.read_text(encoding="utf-8")).get("videos", {}) if target.exists() else {}
    flat = flatten(vectors, similarity, ids, before)
    out = {i: {"near": [[ids[j], round(float(similarity[n, j]), 3)] for j in order[n]],
               "x": round(float(flat[n, 0]), 1), "y": round(float(flat[n, 1]), 1)} for n, i in enumerate(ids)}
    doc = {"about_this_file": "Videos placed by subject (embed_videos.py). near: nearest videos and cosine similarity; "
                              "x, y: position on the 2D map, 0 to 1000.", "model": MODEL, "videos": out}
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)
    print(f"{len(ids)} videos; written: {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
