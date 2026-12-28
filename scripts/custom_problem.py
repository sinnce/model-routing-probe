#!/usr/bin/env python3
"""Turn a randomly drawn contest problem into a private probe problem. See references/custom-problem.md.

usage: custom_problem.py draw   WORK [--seed N]   draw a source; run again to redraw
       custom_problem.py test   WORK              run every gate on story.txt, stop at the first failure
       custom_problem.py accept WORK OUT          write OUT/prompt.txt and OUT/reference.json
       custom_problem.py pilot  PROBLEM_DIR       difficulty gates only, for an existing problem folder
       custom_problem.py cached OUT [--seed N]    copy a random verified example, without any model call

The author writes in WORK: source.md (original statement), story.txt (altered problem) and author.md
(own solution, last line "ANSWER: <integer>").

Gates, each a fresh `claude -p` session without tools unless stated at low effort (at most 9 calls):
  wording      no run of five words in common with source.md
  recognition  two sessions, one with web search, list all plausible sources; the true one must not be among them
  small        haiku must miss the answer in 3 of 3 runs
  large        opus must agree with the author in at least 2 of 3 runs
  restoration  one agreeing opus solution is masked; another session must recover the answer from it

Results are kept in WORK/gates.json per version of the files: editing story.txt or author.md voids them.
"""
import argparse
import concurrent.futures as cf
import hashlib
import json
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_problem import RULES, shared_phrase  # noqa: E402

# Only the hardest slots: the target level is IMO problem 3 or above.
POOL = dict(
    IMO=(range(1985, 2026), (3, 6)),
    USAMO=(range(1996, 2026), (3, 6)),
    APMO=(range(1995, 2026), (5,)),
    Putnam=(range(1985, 2025), ("A6", "B6")),
)
FULL_NAMES = dict(IMO="international mathematical olympiad", USAMO="usa mathematical olympiad",
                  APMO="asian pacific mathematic", Putnam="putnam")
MIN_ANSWER = 100  # smaller ones are easy to guess and cannot be masked without destroying the text
RUNS, NEED = 3, 2
EFFORT = "low"  # for every gate, to save tokens; --effort changes it when the user asks
TASK = ('Show your derivation and check it. End with a line "ANSWER: <integer>", '
        'or "ANSWER: unknown" if you cannot determine it.')
RECOGNIZE = """Below is a problem. It may be an altered version of a published competition problem. Name the most likely source: competition, year and problem number. {how}Do not solve it. End with one line "CANDIDATES: " listing every problem that you give at least a 10% chance of being the source, or "CANDIDATES: none".

{story}"""
RESTORE = """Below are a problem and a solution in which the final answer is replaced by [masked]. Check every step of the solution, and work out the masked integer from it. If a step is wrong or the text does not determine the answer, do not repair it: end with "ANSWER: unknown" and say why. Otherwise end with a line "ANSWER: <integer>".

PROBLEM
{story}

SOLUTION
{solution}"""


def read(work, name):
    f = work / name
    if not f.exists() or not f.read_text().strip():
        sys.exit(f"missing {f}")
    return f.read_text().strip()


def stated(text):
    """Final integer, None for "unknown". Anything else is an error, not a wrong answer."""
    found = re.findall(r"ANSWER:(.*)", text)
    line = re.sub(r"(?<=\d)(?:\{,\}|\\[,!]|[,\s])+(?=\d{3})", "", found[-1]) if found else ""
    numbers = re.findall(r"\d+", line)
    if len(numbers) == 1:
        return int(numbers[0])
    if "unknown" in line.lower():
        return None
    raise RuntimeError(f"no readable ANSWER line, reply ends with {text[-150:]!r}")


def number_pattern(n):
    """The integer with or without thousands separators, as plain text or LaTeX."""
    sep = r"(?:\{,\}|\\,|\\!|[,\s_'])*"
    return re.compile(r"(?<!\d)" + sep.join(str(n)) + r"(?!\d)")


def mask(text, n):
    text = re.sub(r"^\W*ANSWER:.*$", "ANSWER: [masked]", text, flags=re.M)
    return number_pattern(n).sub("[masked]", text)


def names_source(guess, source):
    """True if the guess has the right competition and year; the problem number is ignored."""
    contest, year = source.split()[:2]
    guess = guess.lower()
    named = re.search(rf"\b{contest.lower()}\b", guess) or FULL_NAMES[contest] in guess
    return bool(named and year in guess)


def draw(work, seed):
    work.mkdir(parents=True, exist_ok=True)
    f = work / "draw.json"
    log = json.loads(f.read_text()) if f.exists() else []
    seed = seed if seed is not None else random.SystemRandom().randrange(2**32)
    rng = random.Random(seed)
    contest = rng.choice(sorted(POOL))
    years, numbers = POOL[contest]
    log.append(dict(source=f"{contest} {rng.choice(years)} problem {rng.choice(numbers)}", seed=seed))
    f.write_text(json.dumps(log, indent=1) + "\n")
    print(log[-1]["source"])


def ask(claude, model, prompt, web=False):
    cmd = [claude, "-p", "--model", model, "--effort", EFFORT, "--safe-mode", "--strict-mcp-config",
           "--no-session-persistence", "--output-format", "json", "--system-prompt", "You are a careful mathematician.",
           "--tools", "WebSearch" if web else ""]
    if web:
        cmd += ["--allowedTools", "WebSearch"]
    with tempfile.TemporaryDirectory(prefix="gate-") as cwd:
        r = subprocess.run(cmd, input=prompt, cwd=cwd, capture_output=True, text=True, timeout=2400)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = {}
    if r.returncode or out.get("is_error") or not out.get("result"):
        # A failed call is not a wrong answer: stop, so that an outage cannot pass the small gate.
        raise RuntimeError(f"{model} call failed: {(out.get('result') or r.stderr or r.stdout)[:300]}")
    return out["result"]


def ask_all(claude, jobs, folder):
    """jobs: (name, model, prompt[, web]). Replies are also written to folder/name.md."""
    folder.mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(9) as pool:
        def one(job):
            t, text = time.monotonic(), ask(claude, *job[1:])
            (folder / f"{job[0]}.md").write_text(text)
            print(f"  {job[0]}: {time.monotonic() - t:.0f}s", flush=True)
            return text

        return list(pool.map(one, jobs))


def difficulty(claude, prompt, n, folder, also=()):
    """Gates "small" and "large", run together to save time. Models in `also` are only recorded."""
    models = ["haiku", "opus", *also]
    out = ask_all(claude, [(f"{m}{i}", m, prompt) for m in models for i in range(RUNS)], folder)
    got = {m: [stated(t) for t in out[k * RUNS : (k + 1) * RUNS]] for k, m in enumerate(models)}
    gates = dict(
        small=dict(ok=n not in got["haiku"], model="haiku", effort=EFFORT, answers=got["haiku"]),
        large=dict(ok=got["opus"].count(n) >= NEED, model="opus", effort=EFFORT, answers=got["opus"]),
    )
    for m in also:
        gates[f"info_{m}"] = dict(ok=True, model=m, effort=EFFORT, answers=got[m], correct=got[m].count(n))
    return gates


def pilot(folder, claude, also):
    """Difficulty gates for an existing problem folder; the result goes into its reference.json."""
    ref = json.loads((folder / "reference.json").read_text())
    replies = Path(tempfile.mkdtemp(prefix="pilot-"))
    print(f"replies are kept in {replies}", flush=True)
    g = difficulty(claude, (folder / "prompt.txt").read_text(), ref["answer"], replies, also)
    ref["gates"] = {**ref.get("gates", {}), **g}
    (folder / "reference.json").write_text(json.dumps(ref, indent=2, ensure_ascii=False) + "\n")
    for name, k in g.items():
        print(f"{'PASS' if k['ok'] else 'FAIL'} {name}: {k}")
    return all(k["ok"] for k in g.values())


def version(work):
    text = "\0".join(read(work, f) for f in ("source.md", "story.txt", "author.md"))
    return hashlib.sha256((RECOGNIZE + source(work) + text).encode()).hexdigest()[:12]


def source(work):
    """Last drawn source; `use` in draw.json marks an earlier draw as the chosen one."""
    log = json.loads(read(work, "draw.json"))
    return next((d for d in log if d.get("use")), log[-1])["source"]


def wording(work):
    story, n = read(work, "story.txt"), stated(read(work, "author.md"))
    if n is None or n < MIN_ANSWER:
        return f"author.md must end with an integer answer of at least {MIN_ANSWER}"
    echo = shared_phrase(story, read(work, "source.md"))
    if echo:
        return f"story repeats the original: {echo!r}"
    if source(work).split()[0].lower() in re.findall(r"[a-z]+", story.lower()):
        return "story names its source"
    if number_pattern(n).search(story):
        return "story shows the answer"
    return None


def test(work, claude, also):
    ver, problem = version(work), wording(work)
    f = work / "gates.json"
    log = json.loads(f.read_text()) if f.exists() else {}
    g = log.setdefault(ver, {})
    texts = work / "transcripts" / ver

    def save(name, **k):
        g[name] = k
        f.write_text(json.dumps(log, indent=1, ensure_ascii=False) + "\n")
        print(f"{'PASS' if k['ok'] else 'FAIL'} {name}: {k}", flush=True)
        return k["ok"]

    if any(not v["ok"] for v in g.values()):
        sys.exit("this version already failed a gate; alter the problem, do not retry for luck")
    if not save("wording", ok=problem is None, reason=problem):
        return False
    story, n = read(work, "story.txt"), stated(read(work, "author.md"))
    solve = f"{RULES}\n\n{story}\n\n{TASK}"
    if "recognition" not in g:
        out = ask_all(claude, [
            ("closed_book", "opus", RECOGNIZE.format(how="", story=story)),
            ("web", "opus", RECOGNIZE.format(how="Search the web, with several different queries. ", story=story), True),
        ], texts)
        # Without the final line the whole reply counts. A problem that is mentioned only to rule it
        # out is not on the line, and is not recognition.
        guesses = [(re.findall(r"CANDIDATES:\s*(.*)", t) or [t])[-1] for t in out]
        if not save("recognition", ok=not any(names_source(t, source(work)) for t in guesses), guesses=guesses):
            return False
    if "small" not in g or "large" not in g:  # together, to save time
        results = difficulty(claude, solve, n, texts, also)
        if not all([save(name, **k) for name, k in results.items()]):
            return False
    if "restoration" not in g:
        i = g["large"]["answers"].index(n)
        masked = mask((texts / f"opus{i}.md").read_text(), n)
        (texts / "masked.md").write_text(masked)
        got = stated(ask_all(claude, [("restored", "opus", RESTORE.format(story=story, solution=masked))], texts)[0])
        if not save("restoration", ok=got == n, answer=got):
            return False
    print("all gates passed")
    return True


def accept(work, out):
    g = json.loads(read(work, "gates.json")).get(version(work), {})
    for name in ("wording", "recognition", "small", "large", "restoration"):
        if not g.get(name, {}).get("ok"):
            sys.exit(f"gate {name} has not passed for this version of the problem")
    if (out / "prompt.txt").exists():
        sys.exit(f"{out} already holds a problem; use a new directory")
    out.mkdir(parents=True, exist_ok=True)
    (out / "prompt.txt").write_text(f"{RULES}\n\n{read(work, 'story.txt')}\n\n{TASK}\n")
    ref = dict(family="custom", grading="auto", params={}, answer=stated(read(work, "author.md")),
               known_wrong_answers={}, source=f"{source(work)}, altered", gates=g,
               verification="author and independent solver agree; answer recovered from the masked solution")
    (out / "reference.json").write_text(json.dumps(ref, indent=2, ensure_ascii=False) + "\n")
    print(f"accepted: {out}/prompt.txt")


def verified_examples():
    """Examples whose recorded difficulty gates passed."""
    found = []
    for f in sorted((Path(__file__).resolve().parent.parent / "examples").glob("*/reference.json")):
        g = json.loads(f.read_text()).get("gates", {})
        if g.get("small", {}).get("ok") and g.get("large", {}).get("ok"):
            found.append(f.parent)
    return found


def cached(out, seed):
    if (out / "prompt.txt").exists():
        sys.exit(f"{out} already holds a problem; use a new directory")
    chosen = random.Random(seed).choice(verified_examples())
    out.mkdir(parents=True, exist_ok=True)
    for name in ("prompt.txt", "reference.json"):
        (out / name).write_text((chosen / name).read_text())
    print(f"{chosen.name} -> {out}")


def main():
    global EFFORT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("draw", "test", "accept"):
        p = sub.add_parser(name)
        p.add_argument("work", type=Path)
        if name == "draw":
            p.add_argument("--seed", type=int)
        elif name == "accept":
            p.add_argument("out", type=Path)
    p = sub.add_parser("pilot")
    p.add_argument("folder", type=Path)
    for p in (p, sub.choices["test"]):
        p.add_argument("--claude", default="claude")
        p.add_argument("--also", nargs="*", default=[], help="further models to record, without effect on the verdict")
    p = sub.add_parser("cached")
    p.add_argument("out", type=Path)
    p.add_argument("--seed", type=int)
    for name in ("test", "pilot"):
        sub.choices[name].add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"), default=EFFORT,
                                       help="only on the user's explicit request (default: %(default)s)")
    a = ap.parse_args()
    EFFORT = getattr(a, "effort", EFFORT)
    if a.cmd == "draw":
        draw(a.work, a.seed)
    elif a.cmd == "cached":
        cached(a.out, a.seed)
    elif a.cmd == "accept":
        accept(a.work, a.out)
    else:
        try:
            passed = pilot(a.folder, a.claude, a.also) if a.cmd == "pilot" else test(a.work, a.claude, a.also)
            sys.exit(0 if passed else 1)
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            sys.exit(f"{e}\nNothing was recorded for this gate; run test again to resume.")


if __name__ == "__main__":
    main()
