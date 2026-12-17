#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11,<3.13"
# dependencies = ["fastembed", "umap-learn", "numpy"]
# ///
"""Places the concepts of a run by meaning: a vector per concept, from a local multilingual model.

usage: uv run 05_canonical_names/embed_concepts.py RUN [--near N] [--pairs-from S] [--no-map]

Reads   data/05_canonical_names/<RUN>/canon.json           (canon.py)
Writes  data/05_canonical_names/<RUN>/concept_vectors.npz  the vectors, kept from one run to the next (only new texts are computed)
        data/05_canonical_names/<RUN>/concept_map.json     for each concept: its nearest concepts with their similarity, and a
                                                           position on a 2D map (UMAP); plus the pairs close enough to be
                                                           the same concept, which suggest_merges.py gives to a model to judge

Nothing is sent anywhere: the embedding model (EMBED_MODEL of .local.env, a model that fastembed
knows, downloaded once) runs on this machine.
It is the only script of the project that needs libraries; `uv run` installs them in a separate environment.

A concept is described by its name and its definition (its usage in a video when no definition is known): the name alone
would not do, since a general model does not know the words of the channel. Nearness is no proof of identity ("Noisette"
and "Alerte noisette" are near): the pairs are candidates, never merges.

The map changes when concepts are added. To limit that, a new map starts from the positions of the previous one.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "03_extraction"))
from extract import setting  # noqa: E402

MODEL = setting("EMBED_MODEL") or sys.exit("Set EMBED_MODEL in .local.env: the embedding model, as fastembed names it.")


def text_of(c: dict) -> str:
    definition = next((v["definition"] for v in c["videos"] if v.get("definition")), "")
    usage = next((v["usage"] for v in c["videos"] if v.get("usage")), "")
    return f"query: {c['name']} : {definition or usage}".replace("\n", " ").strip()


def vectors_for(store: Path, texts: list[str], what: str) -> np.ndarray:
    """One unit vector per text; those already in the store are not computed again. The store keeps the texts in use."""
    keys = [hashlib.sha1((MODEL + "\n" + t).encode("utf-8")).hexdigest() for t in texts]
    known = {}
    if store.exists():
        saved = np.load(store)
        known = dict(zip(saved["keys"].tolist(), saved["vectors"]))
    missing = [i for i, k in enumerate(keys) if k not in known]
    if missing:
        from fastembed import TextEmbedding
        print(f"{len(missing)} of {len(texts)} {what} to compute with {MODEL}", flush=True)
        model = TextEmbedding(MODEL)
        for i, v in zip(missing, model.embed([texts[i] for i in missing], batch_size=32)):
            known[keys[i]] = np.asarray(v, dtype=np.float32)
        tmp = store.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, keys=np.array(keys), vectors=np.stack([known[k] for k in keys]))
        tmp.replace(store)
    vectors = np.stack([known[k] for k in keys]).astype(np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def flatten(vectors: np.ndarray, similarity: np.ndarray, ids: list[str], before: dict) -> np.ndarray:
    """Positions on a plane, 0 to 1000 (UMAP). `before` gives the earlier positions ({id: {"x", "y"}}): the map starts from
    them, and a new point starts where its nearest placed neighbour is, so that the map moves as little as possible."""
    import umap
    start = "spectral"
    placed = [n for n, i in enumerate(ids) if "x" in before.get(i, {})]
    if len(placed) > len(ids) / 2:
        start = np.zeros((len(ids), 2), dtype=np.float32)
        for n in placed:
            start[n] = (before[ids[n]]["x"] / 50, before[ids[n]]["y"] / 50)
        rng = np.random.default_rng(0)
        for n in set(range(len(ids))) - set(placed):
            start[n] = start[placed[int(np.argmax(similarity[n, placed]))]] + rng.normal(0, 0.05, 2)
    flat = umap.UMAP(n_neighbors=15, min_dist=0.25, metric="cosine", random_state=42, init=start).fit_transform(vectors)
    flat -= flat.min(axis=0)
    return flat * (1000 / flat.max())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", metavar="RUN")
    ap.add_argument("--near", type=int, default=8, help="nearest concepts kept for each concept (default 8)")
    ap.add_argument("--pairs-from", type=float, default=0.90, help="similarity from which a pair is a candidate for a merge (default 0.90)")
    ap.add_argument("--no-map", action="store_true", help="skip the 2D map (it takes most of the time)")
    args = ap.parse_args()
    folder = ROOT / "data" / "05_canonical_names" / args.run
    concepts = json.loads((folder / "canon.json").read_text(encoding="utf-8"))["concepts"]
    texts = [text_of(c) for c in concepts]
    vectors = vectors_for(folder / "concept_vectors.npz", texts, "concepts")

    similarity = vectors @ vectors.T
    np.fill_diagonal(similarity, -1.0)
    order = np.argsort(-similarity, axis=1)[:, :args.near]
    ids = [c["id"] for c in concepts]
    out = {i: {"near": [[ids[j], round(float(similarity[n, j]), 3)] for j in order[n]]} for n, i in enumerate(ids)}
    upper = np.argwhere(np.triu(similarity, 1) >= args.pairs_from)
    pairs = sorted(([ids[a], ids[b], round(float(similarity[a, b]), 3)] for a, b in upper), key=lambda p: -p[2])

    target = folder / "concept_map.json"
    if not args.no_map:
        before = json.loads(target.read_text(encoding="utf-8")).get("concepts", {}) if target.exists() else {}
        flat = flatten(vectors, similarity, ids, before)
        for n, i in enumerate(ids):
            out[i]["x"], out[i]["y"] = round(float(flat[n, 0]), 1), round(float(flat[n, 1]), 1)

    doc = {"about_this_file": "Concepts placed by meaning (embed_concepts.py). near: nearest concepts and cosine similarity; x, y: "
                              "position on the 2D map, 0 to 1000; pairs: candidates for a merge, to be judged.",
           "model": MODEL, "pairs_from": args.pairs_from, "concepts": out, "pairs": pairs}
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)
    print(f"{len(ids)} concepts, {len(pairs)} pairs at {args.pairs_from} or more; written: {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
