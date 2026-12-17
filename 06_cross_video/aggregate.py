#!/usr/bin/env python3
"""Gather, for each entity, concept and event, what all the videos of a run say. No model call.

usage: aggregate.py RUN

Reads   data/04_enrichment_and_checks/<RUN>/*.json     the enriched extraction of each video
        data/05_canonical_names/<RUN>/canon.json       one identity per thing across videos
Writes  data/06_cross_video/<RUN>/aggregate.json

aggregate.json is what the cross-video pages of the browsing tool (step 07) are made from:

  entities   per entity: the videos, its role in each, the claims ABOUT it and the claims it MAKES
             (when it is heard), with counts of positions (the stance, where `oppose` towards
             one's own side is counted apart as `criticism`)
  concepts   the glossary: per concept, its definition and how each video uses it, and the claims about it
  events     the timeline: per event, its date, the descriptions given and the claims about it

Nothing is summarised or rewritten: this step only regroups, so every line can be traced to a
claim of a video. It is a first, thin version.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "05_canonical_names"))
from hidden import scrub  # noqa: E402  (names never shown)


def position(stance: str, side: str) -> str:
    """Stance and side read together: `oppose` towards one's own side is a criticism, not a rejection."""
    return "criticism" if stance == "oppose" and side == "same" else stance


# words that say nothing about what a concept is about
COMMON_WORDS = set("comme dans deux trois sans entre pour avec contre sous chez plus moins tout tous toute toutes autre autres "
                   "faire etre cette leur leurs vers selon depuis quand aussi tres bien grand grande petit petite nouveau "
                   "nouvelle faux fausse vrai vraie premier premiere second seconde".split())


def word_families(concepts: list[dict], smallest: int = 2, biggest: int = 30) -> list[dict]:
    """Concepts kept apart but named with the same word ("Noisette", "Alerte noisette", "Gauche noisette"), so that
    they can be shown together. A word is the lower-case form without accents or plural; words of 3 letters or less,
    common words and words shared by more than `biggest` concepts ("politique", "classe") make no family."""
    import re
    import unicodedata
    members, spelled = defaultdict(list), defaultdict(Counter)
    for c in concepts:
        seen = set()
        for word in re.findall(r"[^\W\d_]+", c["name"].lower()):
            key = "".join(ch for ch in unicodedata.normalize("NFKD", word) if not unicodedata.combining(ch))
            key = re.sub(r"[sx]$", "", key) if len(key) > 3 else key
            if len(key) <= 3 or key in COMMON_WORDS or key in seen:
                continue
            seen.add(key)
            members[key].append(c)
            spelled[key][re.sub(r"[sx]$", "", word) if len(word) > 3 else word] += 1
    families = [{"id": key, "word": spelled[key].most_common(1)[0][0],
                 "concepts": [c["id"] for c in sorted(cs, key=lambda c: (-c["videos_count"], c["name"]))],
                 "videos_count": sum(c["videos_count"] for c in cs)}
                for key, cs in members.items() if smallest <= len(cs) <= biggest]
    return sorted(families, key=lambda f: (-len(f["concepts"]), -f["videos_count"], f["id"]))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", metavar="RUN")
    args = ap.parse_args()
    canon_path = ROOT / "data" / "05_canonical_names" / args.run / "canon.json"
    if not canon_path.exists():
        print(f"missing {canon_path.relative_to(ROOT)} (run 05_canonical_names/canon.py first)", file=sys.stderr)
        return 1
    canon = json.loads(canon_path.read_text(encoding="utf-8"))
    names = {e["id"]: e["name"] for kind in ("entities", "events", "concepts") for e in canon[kind]}
    kind_of = {e["id"]: kind for kind in ("entities", "events", "concepts") for e in canon[kind]}
    # ids are unique inside a kind; a concept and an entity could share a slug, so key by (kind, id)
    about = defaultdict(list)   # (kind, canonical id) -> claims about it
    made = defaultdict(list)    # canonical entity id -> claims made by it
    spoke = Counter()           # canonical entity id -> seconds heard
    spoke_in = defaultdict(Counter)     # canonical entity id -> video -> seconds heard
    speech = defaultdict(Counter)       # canonical entity id -> turns, interjections, words
    by_function = defaultdict(Counter)  # canonical entity id -> seconds heard per function of segment
    by_function_month = defaultdict(lambda: defaultdict(Counter))  # the same, per month: id -> "YYYYMM" -> function -> seconds

    references, forecasts = [], []
    for v in canon["videos"]:
        doc = json.loads(scrub((ROOT / "data" / "04_enrichment_and_checks" / args.run / f"{v['file']}.json").read_text(encoding="utf-8")))
        local = canon["map"].get(v["id"], {})
        kinds = {i["id"]: k for k in ("entities", "events", "concepts") for i in doc[k]}
        speaker_entity = {sp["id"]: local.get(sp["entity"]) for sp in doc["speakers"] if sp.get("entity")}
        for sp in doc["speakers"]:
            if speaker_entity.get(sp["id"]):
                spoke[speaker_entity[sp["id"]]] += sp.get("seconds", 0)
                spoke_in[speaker_entity[sp["id"]]][v["id"]] += sp.get("seconds", 0)
                for k in ("turns", "interjections", "words"):
                    speech[speaker_entity[sp["id"]]][k] += sp.get(k, 0)
        for r in doc.get("references", []):  # books, articles, media and own videos the speakers point to, as the video names them
            references.append({"video": v["id"], "file": v["file"], "date": v["date"], **{k: r.get(k, "") for k in ("start", "kind", "target", "note")}})
        function_of = {seg["id"]: seg["function"] for seg in doc["segments"]}
        for f in doc.get("forecasts", []):  # what the hosts announce; judged later by 06_cross_video/forecasts.py
            targets = {(kinds[i], local[i]): None for i in f["about"] if i in local and i in kinds}
            forecasts.append({"video": v["id"], "file": v["file"], "date": v["date"], "forecast_id": f["id"],
                              **{k: f.get(k, "") for k in ("start", "speaker", "forecast", "quote", "horizon", "due", "commitment")},
                              "quote_verbatim": f.get("quote_verbatim", False), "speaker_entity": speaker_entity.get(f["speaker_id"]),
                              "about": [{"kind": k, "id": i, "name": names[i]} for k, i in targets]})
        for seg in doc["segments"]:  # how each speaker's time is spent: commentary, development, promo...
            for sp in seg["speakers"]:
                if speaker_entity.get(sp.get("id")):
                    by_function[speaker_entity[sp["id"]]][seg["function"]] += sp["seconds"]
                    by_function_month[speaker_entity[sp["id"]]][v["date"][:6]][seg["function"]] += sp["seconds"]
        for c in doc["claims"]:
            who = speaker_entity.get(c["speaker_id"])
            targets = {}  # (kind, canonical id) -> stance towards it; two local ids can be one canonical thing
            for t in c["about"]:
                if t["id"] in local and t["id"] in kinds:
                    targets.setdefault((kinds[t["id"]], local[t["id"]]), (t["stance"], t.get("side", "none")))
            row = {"video": v["id"], "file": v["file"], "date": v["date"], "claim_id": c["id"], "start": c["start"],
                   "speaker": c["speaker"], "speaker_entity": who, "speaker_kind": c["speaker_kind"],
                   "tone": c["tone"], "justification": c["justification"], "function": function_of.get(c.get("segment"), ""),
                   "claim": c["claim"],
                   "about": [{"kind": k, "id": i, "name": names[i], "stance": s, "side": side, "position": position(s, side)}
                             for (k, i), (s, side) in targets.items()]}
            for target, (stance, side) in targets.items():  # the stance towards this very thing
                about[target].append({**row, "stance": stance, "side": side, "position": position(stance, side)})
            if who:
                made[who].append(row)

    def stances(rows: list[dict]) -> dict:
        return dict(Counter(r["position"] for r in rows))

    out = {"entities": [], "concepts": [], "events": []}
    for e in canon["entities"]:
        rows, by = about[("entities", e["id"])], made[e["id"]]
        hosts = [r for r in rows if r["speaker_kind"] == "hosts"]
        out["entities"].append({
            **{k: e[k] for k in ("id", "name", "type", "category", "videos_count", "variants", "mentions")},
            "heard_seconds": round(spoke[e["id"]], 1),
            "heard_by_video": {video: round(s, 1) for video, s in spoke_in[e["id"]].items() if s},
            "speech": {**{k: speech[e["id"]][k] for k in ("turns", "interjections", "words")},
                       "seconds_by_function": {k: round(v, 1) for k, v in by_function[e["id"]].items()},
                       "seconds_by_function_by_month": {m: {k: round(v, 1) for k, v in f.items()}
                                                        for m, f in sorted(by_function_month[e["id"]].items())}},
            "videos": [{k: v.get(k, "") for k in ("video", "date_of_video", "role", "presence")} for v in e["videos"]],
            "stances_of_hosts": stances(hosts), "claims_about": rows, "claims_by": by})
    classes_path = canon_path.with_name("concept_classes.json")  # written by 05_canonical_names/classify_concepts.py
    classes = json.loads(classes_path.read_text(encoding="utf-8")) if classes_path.exists() else {}
    map_path = canon_path.with_name("concept_map.json")  # written by 05_canonical_names/embed_concepts.py
    placed = json.loads(map_path.read_text(encoding="utf-8"))["concepts"] if map_path.exists() else {}
    current = {c["id"] for c in canon["concepts"]}
    for c in canon["concepts"]:
        spot = placed.get(c["id"], {})
        out["concepts"].append({
            **{k: c[k] for k in ("id", "name", "videos_count", "variants")},
            # nearest concepts by meaning, with their similarity, and the position on the 2D map: empty without the map file
            "near": [n for n in spot.get("near", []) if n[0] in current], "xy": [spot["x"], spot["y"]] if "x" in spot else None,
            "theme": classes.get(c["id"], {}).get("theme", "autre"), "nature": classes.get(c["id"], {}).get("nature", "autre"),
            "explanations": [{**{k: v.get(k, "") for k in ("video", "date_of_video", "start", "definition", "definition_source", "usage")},
                              # runs before the `explanation` field only know whether the video explains the concept
                              "explanation": v.get("explanation") or ("brief" if v.get("definition_source") == "video" else "none"),
                              "end": v.get("end", ""), "explanation_seconds": v.get("explanation_seconds", 0.0)}
                             for v in c["videos"]],
            "claims_about": about[("concepts", c["id"])]})
    out["concept_families"] = word_families(out["concepts"])
    for ev in canon["events"]:
        out["events"].append({
            **{k: ev[k] for k in ("id", "name", "date", "videos_count", "variants")},
            "descriptions": [{k: v.get(k, "") for k in ("video", "date_of_video", "start", "description")} for v in ev["videos"]],
            "claims_about": about[("events", ev["id"])]})
    out["events"].sort(key=lambda ev: (ev["date"] == "", ev["date"], ev["name"]))
    out["concepts"].sort(key=lambda c: (-c["videos_count"], c["name"]))

    out_dir = ROOT / "data" / "06_cross_video" / args.run
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = {"about_this_file": "What all the videos of the run say about each entity, concept and event, regrouped from "
                              "steps 04 and 05 without a model. Every claim keeps its video, id and timestamp.",
           "run": args.run, "videos": canon["videos"], **out, "references": references, "forecasts": forecasts}
    (out_dir / "aggregate.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    with_claims = sum(1 for e in out["entities"] if e["claims_about"])
    print(f"{len(out['entities'])} entities ({with_claims} with claims about them, "
          f"{sum(1 for e in out['entities'] if e['claims_by'])} making claims), {len(out['concepts'])} concepts, "
          f"{len(out['events'])} events ({sum(1 for e in out['events'] if e['date'])} dated)")
    print(f"{len(references)} references, {len(forecasts)} forecasts")
    print(f"written: {(out_dir / 'aggregate.json').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
