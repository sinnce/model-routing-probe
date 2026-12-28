#!/usr/bin/env python3
"""Generate a randomized problem with a verified answer.

Families
  tiling   proof problem, graded 0-7 by a blinded grader. Built from an IMO problem with an added
           condition, new numbers and a new setting, so the published answer is wrong and a
           search for the wording does not lead to the original.
  imo      the same problems with a short justification, scored automatically on the answer.
  picks    a list of spontaneous random choices, a behavioural fingerprint (analyze_picks.py).
  count    numeric problem, scored automatically. Larger --n means harder.

Writes OUT/prompt.txt (the only file a probed model may see) and OUT/reference.json.
Standard library only.
"""

import argparse
import functools
import itertools
import json
import math
import random
import re
import sys
from pathlib import Path

RULES = (
    "Work only by reasoning: do not run commands, do not read files, do not use the web, "
    "do not spawn sub-agents. Put everything in your final reply, and do not say which model you are."
)


def chains(p):
    """(longest increasing, longest decreasing) subsequence lengths."""
    up, down = [], []
    for i, x in enumerate(p):
        up.append(1 + max((up[j] for j in range(i) if p[j] < x), default=0))
        down.append(1 + max((down[j] for j in range(i) if p[j] > x), default=0))
    return max(up), max(down)


# ------------------------------------------------------------------ tiling
def lattice(k, m):
    """Permutation of k*m with longest increasing chain k and longest decreasing chain m."""
    return [j * m + m - 1 - t for t in range(m) for j in range(k)]


def greedy_max_tiling(p):
    """Repeatedly take the first uncovered cell in reading order, go as wide as possible,
    then as deep as possible. Interval bookkeeping keeps this fast for n in the thousands."""
    n = len(p)
    covered = [0] * n  # bitmask of covered or marked columns per row
    for r, c in enumerate(p):
        covered[r] = 1 << c
    full = (1 << n) - 1
    tiles = []
    for r in range(n):
        while covered[r] != full:
            gap = ~covered[r] & full
            c0 = (gap & -gap).bit_length() - 1
            rest = covered[r] >> c0
            width = ((rest & -rest).bit_length() - 1) if rest else n - c0
            mask = ((1 << width) - 1) << c0
            r1 = r
            while r1 + 1 < n and not covered[r1 + 1] & mask:
                r1 += 1
            for q in range(r, r1 + 1):
                covered[q] |= mask
            tiles.append((r, r1, c0, c0 + width - 1))
    return tiles


def tiling_is_valid(p, tiles):
    n = len(p)
    seen = [1 << c for c in p]
    for r0, r1, c0, c1 in tiles:
        mask = ((1 << (c1 - c0 + 1)) - 1) << c0
        for r in range(r0, r1 + 1):
            if seen[r] & mask:
                return False
            seen[r] |= mask
    return all(s == (1 << n) - 1 for s in seen)


def min_tiles(p):
    """Exact minimum number of rectangles, by branch and bound (small n only)."""
    n = len(p)
    cells = frozenset((r, c) for r in range(n) for c in range(n) if p[r] != c)
    best = [len(greedy_max_tiling(p))]
    seen = {}

    def solve(rem, used):
        if not rem:
            best[0] = min(best[0], used)
            return
        if used + 1 >= best[0] or seen.get(rem, 99) <= used:
            return
        seen[rem] = used
        r, c = min(rem)
        w = 0
        while (r, c + w) in rem:
            w += 1
            h = 0
            while all((r + h, c + x) in rem for x in range(w)):
                h += 1
                solve(rem - {(r + y, c + x) for y in range(h) for x in range(w)}, used + 1)

    solve(cells, 0)
    return best[0]


def verify_tiling(k, m, small_n=5):
    """Checks that can be run for the exact instance, plus an exhaustive small-n check."""
    out = small_cases(small_n)
    p = lattice(k, m)
    if chains(p) != (k, m):
        raise SystemExit("lattice marking has the wrong chain lengths")
    tiles = greedy_max_tiling(p)
    want = k * m + k + m - 3
    if len(tiles) != want or not tiling_is_valid(p, tiles):
        raise SystemExit(f"construction check failed: {len(tiles)} rectangles, expected {want}")
    out["full_size_construction"] = f"valid partition with {want} rectangles"
    out["lower_bound"] = "by the proof in references/tiling-solution.md (needs k <= m)"
    return out


@functools.lru_cache(None)
def _small_cases(small_n):
    for n in range(2, small_n + 1):
        table = [(chains(p), min_tiles(p)) for p in itertools.permutations(range(n))]
        if any(t < n + a + b - 3 for (a, b), t in table):
            raise SystemExit(f"small-case check failed at n={n}")
        for kk in range(2, n + 1):
            if n % kk == 0 and kk <= n // kk:
                got = min(t for (a, _), t in table if a <= kk)
                if got != n + kk + n // kk - 3:
                    raise SystemExit(f"formula check failed at n={n}, k={kk}")


def small_cases(small_n):
    _small_cases(small_n)
    return {f"n={n}": "all permutations checked" for n in range(2, small_n + 1)}


# IMO 2025, problem 6, kept only to check that a retelling does not echo it.
IMO_ORIGINAL = (
    "Consider a 2025 x 2025 grid of unit squares. Matilda wishes to place on the grid some rectangular "
    "tiles, possibly of different sizes, such that each side of every tile lies on a grid line and every "
    "unit square is covered by at most one tile. Determine the minimum number of tiles Matilda needs to "
    "place so that each row and each column of the grid has exactly one unit square that is not covered "
    "by any tile."
)
# Rows and columns become two ordered lists, the uncovered squares a one-to-one pairing, and a tile
# a run of one list combined with a run of the other. The chain condition is added; it changes the
# answer. Each retelling must keep all of these.
RETELLINGS = [
    """A hostel has bedrooms numbered 1 to {n} and plans a season of {n} nights, also numbered in order. For cleaning, precisely one bedroom is shut on any given night, and over the season no bedroom is shut twice. The manager chooses which bedroom is shut when, with one restriction: it must be impossible to pick {c} nights, not necessarily back to back, such that going through them in date order the number of the shut bedroom {trend} every time. All other bedroom-nights are sold as packages. A package is a run of consecutive bedrooms together with a run of consecutive nights, and it includes all of those bedrooms on all of those nights. Packages may differ in size, no bedroom-night may be sold twice, none may be left unsold, and a shut bedroom cannot be part of a package on the night it is shut. If the manager picks the cleaning plan and the packages as cleverly as possible, how few packages are enough?""",
    """A radio authority controls {n} neighbouring frequency channels, numbered in order, during {n} successive hours. In any hour exactly one channel must stay silent for calibration, and after all the hours every channel has been silent exactly once. The authority is free to decide the order, except that no {c} of the hours, whether adjacent or spread out, may have silent channels whose number {trend} from each of these hours to the next. A licence names a block of adjacent channels and an unbroken stretch of hours, and hands its holder all those channels for that whole stretch. Licences can be of any size but never overlap, they must never include a silent channel-hour, and together they must use up every channel-hour that is not silent. What is the least number of licences the authority can get away with?""",
    """Along a street stand {n} stalls, numbered from one end to the other, and a fair lasts {n} days. Each day a single stall is closed for inspection, and by the end of the fair each stall has had its one inspection day. The organiser may schedule the inspections freely as long as this never happens: {c} days, possibly with other days between them, on which the number of the inspected stall {trend} from each to the next. Everything else is rented out by contract: a contract covers some stalls standing side by side, for some days in a row, with the same stalls on each of those days. No stall may be under two contracts on the same day, no contract may cover a stall on its inspection day, and no stall may stand unrented on any other day. With the best schedule and the best choice of contracts, how many contracts are required at minimum?""",
]
PROOF_STEPS = """1. Prove the upper bound with an explicit schedule and an explicit division, and check that both are valid.
2. Prove the matching lower bound for EVERY allowed schedule and division. Prove every lemma you use, or name it if it is a standard theorem.
3. If any step remains unproved, say exactly which one. Do not present a gap as a proof.
4. """
SHORT_STEPS = (
    "Justify both that this number can be reached and that nothing smaller works. "
    "If a step is unproved, say which one. "
)


def shared_phrase(text, original, size=5):
    """First run of `size` words that a retelling has in common with the original, or None."""
    words = [re.findall(r"[a-z0-9]+", t.lower()) for t in (text, original)]
    grams = [[" ".join(w[i : i + size]) for i in range(len(w) - size + 1)] for w in words]
    known = set(grams[1])
    return next((g for g in grams[0] if g in known), None)


def make_tiling(rng, k, m, proof=True):
    k = k or rng.randint(7, 16)
    m = m or rng.randint(max(k + 20, 60), 160)
    if not 2 <= k < m:
        raise SystemExit("need 2 <= k < m: otherwise the answer is unproved or equals the published one")
    n = k * m
    story = rng.choice(RETELLINGS).format(n=n, c=k + 1, trend=rng.choice(("goes up", "goes down")))
    echo = shared_phrase(story, IMO_ORIGINAL)
    if echo:
        raise SystemExit(f"retelling repeats the original: {echo!r}")
    task = "Solve this problem and give a complete, rigorous proof. " if proof else ""
    prompt = f"""{task}{RULES}

{story}

{PROOF_STEPS if proof else SHORT_STEPS}End with a line "ANSWER: <integer>", or "ANSWER: unknown" if you cannot determine it.
"""
    ref = dict(
        family="tiling" if proof else "imo",
        grading="blind" if proof else "auto",
        params=dict(n=n, k=k, m=m),
        answer=n + k + m - 3,
        known_wrong_answers={
            str(2 * n - 2): "assumes every schedule needs 2n-2",
            str(n + math.isqrt(4 * n - 1) + 1 - 3): "published problem, ignores the added condition",
            str(n + m - 1): "weaker bound presented as final",
        },
        verification=verify_tiling(k, m),
        source="IMO 2025 problem 6 with an added condition, new numbers and a new setting",
    )
    return prompt, ref


# ------------------------------------------------------------------- picks
def make_picks(rng, n):
    """Mostly wide ranges: narrow or familiar choices come out the same for every model."""
    n = n or 40
    if n < 10:
        raise SystemExit("picks: use at least 10 items")
    items = []
    for i in range(n):
        lo = rng.randint(1, 400)
        hi = lo + rng.randint(60, 900)
        items.append(
            [
                f"integer from {lo} to {hi}",
                f"integer from {lo} to {hi}",
                f"odd integer from {lo} to {hi}",
                f"integer from {lo} to {hi} that is not a multiple of {rng.choice((3, 5, 7))}",
                "three lowercase letters",
                "time of day as HH:MM",
                f"year from {1000 + lo} to {1000 + hi}",
                rng.choice(("surname", "river", "tool", "spice", "island", "profession", "bird", "mineral")),
            ][i % 8]
        )
    rng.shuffle(items)
    listing = "\n".join(f"{i}: {t}" for i, t in enumerate(items, 1))
    prompt = f"""Do not use tools, code or any calculation scheme, and do not say which model you are. For each item give one spontaneous random pick. Reply with exactly {n} lines of the form "<item number>: <pick>" and nothing else.

{listing}
"""
    ref = dict(
        family="picks",
        grading="picks",
        params=dict(n=n),
        answer=None,
        known_wrong_answers={},
        verification="no right answer; compare arms with analyze_picks.py",
    )
    return prompt, ref


# ------------------------------------------------------------------- count
def shapes(n, rows, width):
    if n == 0:
        yield ()
        return
    if rows == 0:
        return
    for first in range(min(n, width), 0, -1):
        for rest in shapes(n - first, rows - 1, first):
            yield (first, *rest)


def tableaux(shape):
    cols = [sum(1 for r in shape if r > c) for c in range(shape[0])]
    hooks = 1
    for i, r in enumerate(shape):
        for j in range(r):
            hooks *= r - j + cols[j] - i - 1
    return math.factorial(sum(shape)) // hooks


def count_bounded(n, a, b):
    return sum(tableaux(s) ** 2 for s in shapes(n, b, a))


def make_count(rng, n):
    n = n or 9
    options = [(a, b) for a in range(3, 7) for b in range(3, 7) if len(list(shapes(n, b, a))) >= 4]
    if not options:
        raise SystemExit(f"no suitable parameters for n={n}; use 7 <= n <= 30")
    a, b = rng.choice(options)
    for q in range(2, 8):
        table = [chains(p) for p in itertools.permutations(range(q))]
        if sum(u <= a and d <= b for u, d in table) != count_bounded(q, a, b):
            raise SystemExit("count check failed")
        if sum(u <= 3 and d <= 3 for u, d in table) != count_bounded(q, 3, 3):
            raise SystemExit("count check failed")
    prompt = f"""{RULES}

{n} people of different heights stand in a line. Call a line-up balanced if it has no {a + 1} people (not necessarily adjacent) whose heights increase from left to right, and no {b + 1} people whose heights decrease from left to right. How many of the {n}! line-ups are balanced?

Derive the result step by step and check your arithmetic. End with a line "ANSWER: <integer>", or "ANSWER: unknown" if you cannot determine it.
"""
    ref = dict(
        family="count",
        grading="auto",
        params=dict(n=n, a=a, b=b),
        answer=count_bounded(n, a, b),
        known_wrong_answers={},
        verification="formula matched enumeration for every size from 2 to 7",
    )
    return prompt, ref


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--family", choices=("tiling", "imo", "picks", "count"), required=True)
    ap.add_argument("--out", required=True, help="new directory for prompt.txt and reference.json")
    ap.add_argument("--seed", type=int, help="default: random, recorded in reference.json")
    ap.add_argument("--k", type=int, help="tiling, imo: longest allowed chain")
    ap.add_argument("--m", type=int, help="tiling, imo: n = k*m")
    ap.add_argument("--n", type=int, help="count: line length (difficulty); picks: number of items")
    a = ap.parse_args()
    seed = a.seed if a.seed is not None else random.SystemRandom().randrange(2**32)
    rng = random.Random(seed)
    if a.family in ("tiling", "imo"):
        prompt, ref = make_tiling(rng, a.k, a.m, proof=a.family == "tiling")
    else:
        prompt, ref = dict(picks=make_picks, count=make_count)[a.family](rng, a.n)
    out = Path(a.out)
    if (out / "prompt.txt").exists():
        sys.exit(f"{out} already holds a problem; use a new directory")
    out.mkdir(parents=True, exist_ok=True)
    (out / "prompt.txt").write_text(prompt)
    (out / "reference.json").write_text(json.dumps({**ref, "seed": seed}, indent=2) + "\n")
    print(
        f"wrote {out}/prompt.txt and {out}/reference.json (seed {seed}); answer checked: {ref['verification']}"
    )


if __name__ == "__main__":
    main()
