#!/usr/bin/env python3
"""Copy the finished answers of a probe into a folder that is safe to give a blinded grader.

usage: pack_blind.py PROBE_DIR PROBLEM_DIR GRADING_DIR
"""
import json
import re
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    probe, problem, out = map(Path, sys.argv[1:])
    if out.resolve().is_relative_to(probe.resolve()):
        sys.exit("put the grading folder outside the probe folder, which holds KEY.json")
    cfg = json.loads((probe / "config.json").read_text())
    key = json.loads((probe / "KEY.json").read_text())
    names = {x["model"] for x in cfg["arms"]} | {x["provider"] for x in cfg["arms"] if x.get("provider")}
    # Model families too: "gpt-6-luna" also hides a bare "luna".
    names |= {p for x in cfg["arms"] for p in re.split(r"[-_./:]", x["model"]) if len(p) > 2 and p.isalpha()}
    hide = re.compile("|".join(re.escape(x) for x in sorted(names, key=len, reverse=True)), re.I)
    missing = [r for r in key if not (probe / "runs" / r / "run.json").exists()]
    if missing:
        sys.exit(f"{len(missing)} runs are not finished; grading in batches would reveal the order")
    (out / "answers").mkdir(parents=True)
    kept = 0
    for rid in sorted(key):
        d = probe / "runs" / rid
        if json.loads((d / "run.json").read_text())["status"] == "ok":
            (out / "answers" / f"{rid}.md").write_text(hide.sub("[name]", (d / "final.md").read_text()))
            kept += 1
    (out / "problem.txt").write_text((problem / "prompt.txt").read_text())
    ref = json.loads((problem / "reference.json").read_text())
    (out / "reference.json").write_text(json.dumps({k: ref[k] for k in ("family", "params", "answer")}, indent=1))
    print(f"{kept} answers packed, {len(key) - kept} runs without a gradable answer left out: {out}")


if __name__ == "__main__":
    main()
