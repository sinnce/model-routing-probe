#!/usr/bin/env python3
"""Compare the arms of a random-pick probe (make_problem.py --family picks).

usage: analyze_picks.py PROBE_DIR PROBLEM_DIR [--json FILE]

Similarity of two runs is the share of items with the same pick. For each pair of arms the
statistic is mean similarity within the arms minus mean similarity between them, with an exact
permutation test. Five runs per arm give a smallest possible p of 1/126.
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


def picks(text, n):
    found = {int(i): re.sub(r"\W+", "", v).lower() for i, v in re.findall(r"^\s*(\d+)\s*[:.]\s*(.+)$", text, re.M)}
    return [found.get(i) or None for i in range(1, n + 1)]


def similarity(a, b):
    return sum(x is not None and x == y for x, y in zip(a, b)) / len(a)


def compare(x, y):
    """(similarity between arms, statistic, p)"""
    z, n = x + y, len(x)
    sim = [[similarity(a, b) for b in z] for a in z]

    def stat(left):
        right = [i for i in range(len(z)) if i not in left]
        within = [sim[i][j] for g in (left, right) for i, j in itertools.combinations(g, 2)]
        return st.mean(within) - st.mean(sim[i][j] for i in left for j in right)

    seen = stat(range(n))
    if math.comb(len(z), n) <= 50_000:
        null = [stat(c) for c in itertools.combinations(range(len(z)), n)]
        p = sum(v >= seen - 1e-9 for v in null) / len(null)
    else:
        rng = random.Random(0)
        p = (1 + sum(stat(rng.sample(range(len(z)), n)) >= seen - 1e-9 for _ in range(10_000))) / 10_001
    return st.mean(sim[i][j] for i in range(n) for j in range(n, len(z))), seen, p


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("probe")
    ap.add_argument("problem")
    ap.add_argument("--json")
    a = ap.parse_args()
    probe = Path(a.probe)
    cfg = json.loads((probe / "config.json").read_text())
    n = json.loads((Path(a.problem) / "reference.json").read_text())["params"]["n"]
    arms = {x["label"]: [] for x in cfg["arms"]}
    inputs = {k: set() for k in arms}
    print("## Runs\n")
    for rid, label in json.loads((probe / "KEY.json").read_text()).items():
        d = probe / "runs" / rid
        if not (d / "run.json").exists():
            continue
        r = json.loads((d / "run.json").read_text())
        got = picks((d / "final.md").read_text(), n) if r["status"] == "ok" else []
        inputs[label] |= {t["usage"]["input"] for t in r["attempts"] if t.get("usage")}
        if r["served_ok"] is False:
            print(f"- {label} {rid}: server named another model (direct evidence)")
        if sum(v is not None for v in got) < 0.9 * n:
            print(f"- {label} {rid}: left out, status {r['status']}, too few picks")
        else:
            arms[label].append(got)
    for k, v in arms.items():
        print(f"- {k}: {len(v)} usable runs, input tokens {sorted(x for x in inputs[k] if x is not None)}")
    sizes = [x for v in inputs.values() for x in v if x]
    if sizes and max(sizes) > 1.05 * min(sizes):
        print("- WARNING: input sizes differ by more than 5%, so the arms did not get the same context")

    same = sum(len({r[i] for v in arms.values() for r in v}) == 1 for i in range(n))
    print(f"- items picked identically in every run, which carry no information: {same} of {n}")
    print("\n## Pairs\n\n| arms | same picks | statistic | p | distinguishable |\n|---|---|---|---|---|")
    pairs = {}
    for x, y in itertools.combinations(arms, 2):
        if min(len(arms[x]), len(arms[y])) < 4:
            print(f"| {x} / {y} | | | | too few runs |")
            continue
        between, stat, p = compare(arms[x], arms[y])
        pairs[x, y] = p
        print(f"| {x} / {y} | {between:.3f} | {stat:+.3f} | {p:.4f} | {'yes' if p < ALPHA else 'no'} |")

    role = {x.get("role"): x["label"] for x in cfg["arms"]}

    def differs(r, s):
        p = pairs.get((role.get(r), role.get(s)), pairs.get((role.get(s), role.get(r))))
        return None if p is None else p < ALPHA

    refs, small, big = differs("big", "small"), differs("suspect", "small"), differs("suspect", "big")
    if refs is None:
        verdict = "no trusted big reference: the table shows only which arms differ, not which model any of them is"
    elif not refs:
        verdict = "inconclusive: the picks do not separate the two reference models"
    elif small is None or big is None:
        verdict = "inconclusive: too few suspect runs"
    elif big and not small:
        verdict = "suspect picks like the small model: a lead, combine with another signal"
    elif small and not big:
        verdict = "suspect picks like the large model: evidence against a full swap to the small one"
    elif small and big:
        verdict = "suspect differs from both references: another model, or another context"
    else:
        verdict = "inconclusive: suspect is not separated from either reference"
    print(f"\n## Verdict\n\n{verdict}\n\n{len(pairs)} pairs were tested at p < {ALPHA} without correction.")
    if a.json:
        out = dict(verdict=verdict, pairs={f"{x}/{y}": p for (x, y), p in pairs.items()})
        Path(a.json).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
