#!/usr/bin/env python3
"""Give one identity to each entity, concept and event across the videos of a run. No model call.

usage: canon.py [--show] RUN

RUN is a folder of data/04_enrichment_and_checks/, named <model>_<tag>.

Reads   data/04_enrichment_and_checks/<RUN>/*.json   entities, events, concepts, speakers of each video
        data/03_extraction/extract/<RUN>/*.json      which voice of the registry each speaker was
        05_canonical_names/merges.txt                names to treat as one, written by hand (optional)
        data/05_canonical_names/<RUN>/merges_model.txt   the same, proposed by a model (suggest_merges.py, optional)
Writes  data/05_canonical_names/<RUN>/canon.json

In each video the extraction names things on its own, so the same person can be "Mélenchon" in
one video and "Jean-Luc Mélenchon" in another. This step groups them:

  same name      after lowering case and removing accents, punctuation and a leading article
  same voice     two people heard with the same voice of the registry (step 02) are one person, when their
                 names are compatible (the registry confuses voices heard in short excerpts)
  surname        a person named by one word joins the only person whose name ends with that word
  by hand        the lines of merges.txt: "Name to keep = other name | other name"
  by a model     the lines of merges_model.txt, same format, for events and concepts worded differently

This is a first, deliberately simple version: it only merges what is safe to merge without
understanding the text. Names that look alike but were not merged are listed in `candidates`,
for a person or a model to decide later.

canon.json holds, for entities, concepts and events: an `id` (a slug of the name, stable from one
run to the next), the name kept, the variants met, and every video where it appears with its id
there; and `map`, giving for each video the canonical id of each local id (e3 -> jean-luc-melenchon).
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "05_canonical_names"))
from hidden import scrub  # noqa: E402  (names never shown)
ARTICLES = ("le ", "la ", "les ", "l ", "un ", "une ", "des ")


def norm(name: str) -> str:
    """Key used to decide that two names are the same."""
    s = unicodedata.normalize("NFKD", name.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    for article in ARTICLES:
        if s.startswith(article) and len(s) > len(article) + 2:
            s = s[len(article):]
            break
    return s


def slug(name: str) -> str:
    return norm(name).replace(" ", "-") or "x"


class Groups:
    """Union-find over keys, to merge groups as rules find they are the same thing."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, key: str) -> str:
        self.parent.setdefault(key, key)
        while self.parent[key] != key:
            self.parent[key] = self.parent[self.parent[key]]
            key = self.parent[key]
        return key

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def load_merges(run: str) -> list[tuple[str, list[str]]]:
    """merges.txt (by hand), then the run's merges_model.txt (written by suggest_merges.py)."""
    merges = []
    for path in (Path(__file__).resolve().parent / "merges.txt",
                 ROOT / "data" / "05_canonical_names" / run / "merges_model.txt"):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if "=" in line:
                keep, others = line.split("=", 1)
                merges.append((keep.strip(), [o.strip() for o in others.split("|") if o.strip()]))
    return merges


def similar(a: str, b: str) -> bool:
    """Two normalised names that share most of their words, or where one contains the other."""
    ta, tb = set(a.split()), set(b.split())
    if len(ta) < 2 and len(tb) < 2:
        return False
    common = ta & tb
    return (len(common) >= 2 and len(common) / len(ta | tb) >= 0.6) or (min(len(ta), len(tb)) >= 2 and (ta <= tb or tb <= ta))


def same_person(a: str, b: str) -> bool:
    """Two normalised names that can be one person: one holds all the words of the other ("Dani" and "Dani
    Caligula"), a single word starts or ends a word of the other ("Chris" and "Christophe"), or the spellings
    are close ("Croc Blanc" and "Kroc Blanc"). The voice registry confuses voices heard in short excerpts, so a
    shared voice alone does not make "Polska" and "Alice Cordier" one person."""
    ta, tb = set(a.split()), set(b.split())
    if ta <= tb or tb <= ta:
        return True
    for one, other in ((a, tb), (b, ta)):
        if " " not in one and len(one) >= 4 and any(w.startswith(one) or w.endswith(one) for w in other):
            return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def build(kind: str, items: list[dict], merges: list[tuple[str, list[str]]], notes: list[str]) -> tuple[list[dict], dict]:
    """items: {video, local_id, name, ...}. Returns the canonical list and {(video, local_id): id}."""
    groups = Groups()
    for it in items:
        it["key"] = norm(it["name"])
        groups.find(it["key"])
    by_key = defaultdict(list)
    for it in items:
        by_key[it["key"]].append(it)
    # same letters once the spaces are removed ("BFM TV" and "BFMTV", "Poll Buster" and "Pollbuster")
    glued = defaultdict(list)
    for key in sorted(by_key):
        glued[key.replace(" ", "")].append(key)
    for keys in glued.values():
        for other in keys[1:]:
            groups.union(keys[0], other)
        if len(keys) > 1:
            notes.append(f"same without spaces: {', '.join(keys)}")
    if kind != "entities":
        # singular and plural of a concept or an event ("Noisette" and "Noisettes"); not for entities, where
        # "Le Média" and "Médias" are two things
        plural = defaultdict(list)
        for key in sorted(by_key):
            plural[" ".join(re.sub(r"[sx]$", "", w) if len(w) > 3 else w for w in key.split())].append(key)
        for keys in plural.values():
            for other in keys[1:]:
                groups.union(keys[0], other)
            if len(keys) > 1:
                notes.append(f"singular and plural: {', '.join(keys)}")

    if kind == "entities":
        # same voice of the registry -> same person
        by_voice = defaultdict(set)
        for it in items:
            if it.get("voice"):
                by_voice[it["voice"]].add(it["key"])
        for voice, keys in by_voice.items():
            keys = sorted(keys)
            apart = []
            for n, a in enumerate(keys):
                for b in keys[n + 1:]:
                    if same_person(a, b):
                        groups.union(a, b)
                        notes.append(f"same voice {voice}: {a}, {b}")
                    else:
                        apart.append(f"{a} / {b}")
            if apart:
                notes.append(f"same voice {voice} but names too different, not merged: {'; '.join(apart)}")
        # a person named by a single word joins the only person whose name ends with it
        persons = {k for k, its in by_key.items() if Counter(i["type"] for i in its).most_common(1)[0][0] == "person"}
        for key in sorted(persons):
            if " " in key or len(key) < 3:  # an initial ("P") is not a surname
                continue
            full = sorted({groups.find(k) for k in persons if k.endswith(" " + key)})
            if len(full) == 1:
                groups.union(full[0], key)
                notes.append(f"surname: {key} -> {full[0]}")
    forced_name = {}
    for keep, others in merges:
        k = norm(keep)
        if k in groups.parent or any(norm(o) in groups.parent for o in others):
            groups.find(k)
            for other in others:
                if norm(other) in groups.parent:
                    groups.union(k, norm(other))
            if not any(groups.find(r) == groups.find(k) for r in forced_name):  # a group named by an earlier line keeps that name
                forced_name[groups.find(k)] = keep
    forced_name = {groups.find(k): v for k, v in reversed(forced_name.items())}  # the first line wins: merges.txt comes first

    members = defaultdict(list)
    for it in items:
        members[groups.find(it["key"])].append(it)
    canon, mapping, used = [], {}, set()
    for root, its in members.items():
        names = Counter(i["name"] for i in its)
        # the name kept: by hand, else the longest of the most frequent spellings (full name over surname)
        top = names.most_common()
        name = forced_name.get(root) or max((n for n, c in top if c >= top[0][1] * 0.5), key=lambda n: (len(n.split()), names[n]))
        ident = slug(name)
        while ident in used:
            ident += "-2"
        used.add(ident)
        entry = {"id": ident, "name": name, "videos_count": len({i["video"] for i in its}),
                 "variants": [{"name": n, "count": c} for n, c in top]}
        if kind == "entities":
            types = Counter(i["type"] for i in its)
            cats = Counter(i["category"] for i in its if i["category"] not in ("unknown", "not_applicable"))
            entry["type"] = types.most_common(1)[0][0]
            entry["category"] = cats.most_common(1)[0][0] if cats else ("not_applicable" if entry["type"] != "person" else "unknown")
            entry["disagreements"] = {k: dict(v) for k, v in (("type", types), ("category", cats)) if len(v) > 1}
            entry["aliases_in_transcript"] = sorted({a for i in its for a in i["aliases"]})
            entry["voices"] = sorted({i["voice"] for i in its if i.get("voice")})
            entry["heard_in"] = sorted({i["video"] for i in its if i.get("presence")})
            entry["claims_about"] = sum(i["claims_about"] for i in its)
            entry["mentions"] = sum(i["mentions"] for i in its)
        elif kind == "events":
            dates = Counter(i["date"] for i in its if i["date"])
            entry["date"] = max(dates, key=lambda d: (dates[d], len(d))) if dates else ""
            entry["dates_given"] = dict(dates)
            entry["claims_about"] = sum(i["claims_about"] for i in its)
        elif kind == "concepts":
            entry["explained_in"] = sorted({i["video"] for i in its if i["definition_source"] == "video"})
            entry["claims_about"] = sum(i["claims_about"] for i in its)
        entry["videos"] = sorted(
            ({k: i[k] for k in i if k in ("video", "date_of_video", "local_id", "role", "presence", "description",
                                           "definition", "definition_source", "usage", "start",
                                           "explanation", "end", "explanation_seconds")} for i in its),
            key=lambda v: (v.get("date_of_video", ""), v["video"]))
        canon.append(entry)
        for i in its:
            mapping[(i["video"], i["local_id"])] = ident
    canon.sort(key=lambda e: (-e["videos_count"], -e.get("claims_about", 0), e["name"]))
    return canon, mapping


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", metavar="RUN")
    ap.add_argument("--show", action="store_true", help="print the most frequent entities and what was merged")
    args = ap.parse_args()
    src = ROOT / "data" / "04_enrichment_and_checks" / args.run
    if not src.is_dir():
        print(f"no such run: {src.relative_to(ROOT)}", file=sys.stderr)
        return 1

    raw = {"entities": [], "events": [], "concepts": []}
    videos = []
    for path in sorted(src.glob("*.json")):
        doc = json.loads(scrub(path.read_text(encoding="utf-8")))
        vid, date = doc["video"]["id"], doc["video"].get("upload_date") or ""
        videos.append({"id": vid, "file": path.stem, "date": date, "title": doc["video"].get("title")})
        step3 = ROOT / "data" / "03_extraction" / "extract" / args.run / path.name
        voices = json.loads(step3.read_text(encoding="utf-8")).get("voices", {}) if step3.exists() else {}
        heard = {sp["entity"]: sp for sp in doc["speakers"] if sp.get("entity")}
        about, named = Counter(), Counter()
        for seg in doc["segments"]:
            for d in seg["discussed"]:
                about[d["id"]] += d["claims"]
            for m in seg["mentions"]:
                named[m["id"]] += m["count"]
        base = {"video": vid, "date_of_video": date}
        for e in doc["entities"]:
            sp = heard.get(e["id"])
            raw["entities"].append({**base, "local_id": e["id"], "name": e["name"], "type": e["type"],
                                    "category": e["category"], "aliases": e["aliases_in_transcript"], "role": e["role"],
                                    "presence": sp["presence"] if sp else "", "voice": voices.get(sp["speaker"]) if sp else None,
                                    "claims_about": about[e["id"]], "mentions": named[e["id"]]})
        for e in doc["events"]:
            raw["events"].append({**base, "local_id": e["id"], "name": e["name"], "date": e["date"],
                                  "description": e["description"], "start": e["start"], "claims_about": about[e["id"]]})
        for c in doc["concepts"]:
            raw["concepts"].append({**base, "local_id": c["id"], "name": c["name"], "definition": c["definition"],
                                    "definition_source": c["definition_source"], "usage": c["usage"], "start": c["start"], "claims_about": about[c["id"]],
                                    **{k: c[k] for k in ("explanation", "end", "explanation_seconds") if k in c}})

    merges, notes, out, mapping = load_merges(args.run), [], {}, defaultdict(dict)
    candidates = {}
    for kind, items in raw.items():
        canon, kind_map = build(kind, items, merges, notes)
        out[kind] = canon
        for (vid, local), ident in kind_map.items():
            mapping[vid][local] = ident
        keys = [(norm(e["name"]), e) for e in canon]
        pairs = []
        for n, (ka, a) in enumerate(keys):
            for kb, b in keys[n + 1:]:
                if similar(ka, kb) and not (kind == "entities" and a["type"] != b["type"]):
                    pairs.append({"a": a["id"], "a_name": a["name"], "b": b["id"], "b_name": b["name"]})
        candidates[kind] = pairs

    out_dir = ROOT / "data" / "05_canonical_names" / args.run
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = {
        "about_this_file": (
            "One identity per entity, concept and event across the videos of the run, made without a model: "
            "same name after normalisation, same voice, surname alone, and merges written by hand. "
            "`map` gives, per video, the canonical id of each local id. `candidates` lists names that look "
            "alike and were NOT merged. `merged` says which rule merged what."
        ),
        "run": args.run, "videos": videos,
        "counts": {k: {"in_videos": len(raw[k]), "distinct": len(out[k])} for k in raw},
        **out, "map": mapping, "candidates": candidates, "merged": notes,
    }
    (out_dir / "canon.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for kind in raw:
        several = sum(1 for e in out[kind] if e["videos_count"] > 1)
        print(f"{kind}: {len(raw[kind])} in {len(videos)} videos -> {len(out[kind])} distinct, "
              f"{several} in more than one video, {len(candidates[kind])} look-alike pairs not merged")
    print(f"written: {(out_dir / 'canon.json').relative_to(ROOT)}")
    if args.show:
        for kind in raw:
            print(f"\n{kind}, most frequent:")
            for e in out[kind][:12]:
                extra = f"  variants: {', '.join(v['name'] for v in e['variants'][1:4])}" if len(e["variants"]) > 1 else ""
                print(f"  {e['videos_count']:3d} videos  {e['name']}{extra}")
        print("\nmerged by a rule:")
        for note in notes[:25]:
            print(f"  {note}")
        for kind in raw:
            print(f"\n{kind}, look-alikes not merged (first 12 of {len(candidates[kind])}):")
            for c in candidates[kind][:12]:
                print(f"  {c['a_name']}  ~  {c['b_name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
