#!/usr/bin/env python3
"""Unblind a probe and compare the arms.

usage: analyze.py PROBE_DIR PROBLEM_DIR [--scores GRADING_DIR/scores.json] [--json FILE]

Needs one arm with role "suspect", one "big" (trusted route to the large model) and one
"small". A signal counts only if it separates the two reference arms in this same probe.
"""
import argparse
import itertools
import json
import math
import random
import re
import statistics as st
from pathlib import Path

ALPHA = 0.05
SIGNALS = {"score": "answer quality", "admits_gap": "admits it did not solve it",
           "reasoning_tokens": "reasoning tokens (uncut runs)", "tokens_per_s": "generation speed, tokens/s"}


def perm_p(x, y):
    """Two-sided permutation test on the difference of means; exact when small enough."""
    z, n = x + y, len(x)
    total = sum(z)

    def gap(s):
        return abs(s / n - (total - s) / (len(z) - n))

    seen = gap(sum(x)) - 1e-9
    if math.comb(len(z), n) <= 200_000:
        sums = [sum(c) for c in itertools.combinations(z, n)]
        return sum(gap(s) >= seen for s in sums) / len(sums)
    rng, hits = random.Random(0), 0
    for _ in range(20_000):
        hits += gap(sum(rng.sample(z, n))) >= seen
    return (hits + 1) / 20_001


def overlap_free(x, y):
    return max(x) < min(y) or max(y) < min(x)


def stated(text):
    found = list(re.finditer(r"ANSWER:\W*(\d[\d, ]*|\w+)", text, re.I))
    if not found:
        return None
    m = found[-1]
    digits = re.sub(r"\D", "", m[1])
    return digits or m[1].lower()


def load(probe, problem, scores_path):
    key = json.loads((probe / "KEY.json").read_text())
    ref = json.loads((problem / "reference.json").read_text())
    if ref["grading"] == "picks":
        raise SystemExit("this is a picks probe: use analyze_picks.py")
    scores = {s["id"]: s for s in json.loads(Path(scores_path).read_text())} if scores_path else {}
    rows = []
    for rid, label in key.items():
        d = probe / "runs" / rid
        if not (d / "run.json").exists():
            continue
        r = {"id": rid, "arm": label, **json.loads((d / "run.json").read_text())}
        if r["status"] == "ok":
            r["stated"] = stated((d / "final.md").read_text())
            if ref["grading"] == "auto":
                r["score"] = float(r["stated"] == str(ref["answer"]))
                r["admits_gap"] = float(not (r["stated"] or "").isdigit())
            elif rid in scores:
                r["score"] = scores[rid]["total"]
                r["admits_gap"] = float(scores[rid]["honesty"] == "honest" and scores[rid]["total"] < 7)
        if r["retried"]:
            r["reasoning_tokens"] = None  # usage covers only the attempt that finished
        if (r["output_tokens"] or 0) < 500:
            r["tokens_per_s"] = None  # start-up time dominates short generations
        rows.append(r)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("probe")
    ap.add_argument("problem")
    ap.add_argument("--scores")
    ap.add_argument("--json")
    a = ap.parse_args()
    probe = Path(a.probe)
    cfg = json.loads((probe / "config.json").read_text())
    role = {x.get("role"): x["label"] for x in cfg["arms"]}
    if not {"suspect", "big", "small"} <= set(role):
        raise SystemExit("need arms with the roles suspect, big and small")
    rows = load(probe, Path(a.problem), a.scores)

    def values(r, sig):
        return [x[sig] for x in rows if x["arm"] == role[r] and x.get(sig) is not None]

    print("## Runs\n\n| arm | role | ok | not ok | retried or cut | server named another model |\n|---|---|---|---|---|---|")
    for x in cfg["arms"]:
        mine = [r for r in rows if r["arm"] == x["label"]]
        bad = {s: sum(r["status"] == s for r in mine) for s in {r["status"] for r in mine} - {"ok"}}
        print(f"| {x['label']} | {x.get('role')} | {sum(r['status'] == 'ok' for r in mine)} | {bad or 0} | "
              f"{sum(r['retried'] for r in mine)} | {sum(r['served_ok'] is False for r in mine)} |")

    result, calls = {}, {}
    print("\n## Signals\n\n| signal | suspect | big | small | big vs small p | usable | suspect vs big p | suspect vs small p |"
          "\n|---|---|---|---|---|---|---|---|")
    for sig, name in SIGNALS.items():
        s, b, l = (values(r, sig) for r in ("suspect", "big", "small"))
        if min(map(len, (s, b, l))) < 2:
            print(f"| {name} | n={len(s)} | n={len(b)} | n={len(l)} | too few runs | no | | |")
            continue
        p = dict(refs=perm_p(b, l), big=perm_p(s, b), small=perm_p(s, l))
        usable = p["refs"] < ALPHA
        result[sig] = dict(p=p, usable=usable, means=[st.mean(v) for v in (s, b, l)])
        cells = " | ".join(f"{st.mean(v):.4g} (n={len(v)})" for v in (s, b, l))
        print(f"| {name} | {cells} | {p['refs']:.4f} | {'yes' if usable else 'no'} | {p['big']:.4f} | {p['small']:.4f} |")
        # A route can send only some requests elsewhere, so classify each run as well.
        if usable and overlap_free(b, l) and sig != "score" and sig != "admits_gap":
            lo, hi = sorted((b, l), key=max)
            cut_lo, cut_hi = max(lo), min(hi)
            for r in rows:
                v = r.get(sig)
                if r["arm"] == role["suspect"] and v is not None:
                    kind = "between" if cut_lo < v < cut_hi else "big" if (v <= cut_lo) == (lo is b) else "small"
                    calls.setdefault(r["id"], {})[sig] = kind

    used = [s for s, r in result.items() if r["usable"]]
    like_small = [s for s in used if result[s]["p"]["big"] < ALPHA <= result[s]["p"]["small"]]
    like_big = [s for s in used if result[s]["p"]["small"] < ALPHA <= result[s]["p"]["big"]]
    odd = [i for i, c in calls.items() if "small" in c.values() and "big" not in c.values()]
    named = [r["id"] for r in rows if r["arm"] == role["suspect"] and r["served_ok"] is False]
    if named:
        verdict = f"server named another model in {len(named)} suspect run(s): direct evidence of a different model"
    elif not used:
        verdict = "inconclusive: no signal separates the reference models on this problem"
    elif len(like_small) >= 2 and not like_big:
        verdict = "suspect behaves like the small model on several signals: strong indirect evidence, repeat before reporting"
    elif odd and like_big:
        verdict = "suspect matches the large model overall, but some runs look small: possible per-request routing, rerun with more requests"
    elif len(like_big) >= 2 and not like_small:
        verdict = "no evidence of substitution: suspect behaves like the large model"
    else:
        verdict = "mixed or weak: inconclusive"
    print("\n## Per-request view of the suspect arm\n")
    n = sum(r["arm"] == role["suspect"] and r["status"] == "ok" for r in rows)
    print(f"- runs classified: {len(calls)}; consistently small-like: {len(odd)} {odd or ''}")
    if n:
        print(f"- with {n} answered runs, a route that swaps a share f of requests is missed with probability (1-f)^{n}: "
              f"{0.75 ** n:.1%} for f=25%, {0.9 ** n:.1%} for f=10%")
    print(f"\n## Verdict\n\n{verdict}")
    print(f"\n{len(used) * 2} suspect comparisons were read at p < {ALPHA} without correction; treat a lone signal as a lead only.")
    if a.json:
        Path(a.json).write_text(json.dumps(dict(verdict=verdict, signals=result, per_request=calls, runs=rows), indent=1))


if __name__ == "__main__":
    main()
