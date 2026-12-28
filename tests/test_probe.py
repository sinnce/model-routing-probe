"""Offline tests: python3 -m unittest discover -s tests"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
import analyze  # noqa: E402
import analyze_picks as ap  # noqa: E402
import custom_problem as cp  # noqa: E402
import make_problem as mp  # noqa: E402
import run_probe as rp  # noqa: E402

FAKE = r'''#!/usr/bin/env python3
import json, sys, time
a = sys.argv
model = a[a.index("-m") + 1]; final = a[a.index("-o") + 1]
provider = next((x for x in a if x.startswith("model_provider=")), "")
sys.stdin.read()
print("Authorization: Bearer SECRET-VALUE", file=sys.stderr)
real = "small" if "swap" in provider else model
served = real if "honestlabel" in provider else model
def ev(kind, n, **k):
    line = "TRACE x: " + json.dumps({"type": kind, "sequence_number": n, **k}, separators=(",", ":"))
    print(line, file=sys.stderr); print(line, file=sys.stderr, flush=True)
if "cut" in provider:
    ev("response.created", 0, response={"id": "r0", "model": served}); time.sleep(0.3)
tokens = 600 if real == "small" else 1200
ev("response.created", 0, response={"id": "r1", "model": served})
ev("response.reasoning_summary_text.delta", 1, delta="**Thinking**")
time.sleep(0.2 if real == "small" else 0.8)
ev("response.completed", 2, response={"id": "r1", "model": served, "usage": {"input_tokens": 5,
   "output_tokens": tokens, "output_tokens_details": {"reasoning_tokens": tokens - 50}}})
if "tool" in provider:
    print(json.dumps({"type": "item.completed", "item": {"type": "command_execution"}}))
open(final, "w").write("ANSWER: " + ("unknown" if real == "small" else "42") + "\nI am " + model)
'''


class Problems(unittest.TestCase):
    def test_tiling_minimum_matches_exhaustive_search(self):
        checks = mp.verify_tiling(3, 4)
        self.assertIn("16 rectangles", checks["full_size_construction"])

    def test_invalid_tilings_are_rejected(self):
        p = mp.lattice(2, 3)
        tiles = mp.greedy_max_tiling(p)
        self.assertTrue(mp.tiling_is_valid(p, tiles))
        self.assertFalse(mp.tiling_is_valid(p, tiles[1:]))
        self.assertFalse(mp.tiling_is_valid(p, tiles + tiles[:1]))

    def test_count_formula(self):
        self.assertEqual(mp.count_bounded(8, 3, 8), 15767)
        self.assertEqual(mp.count_bounded(4, 4, 4), 24)

    def test_seed_reproduces_problem_and_answer_is_not_in_prompt(self):
        import random
        for seed in range(5):
            prompt, ref = mp.make_tiling(random.Random(seed), None, None)
            self.assertEqual(prompt, mp.make_tiling(random.Random(seed), None, None)[0])
            self.assertNotIn(str(ref["answer"]), prompt)


    def test_retellings_change_answer_and_wording(self):
        import random
        for story in mp.RETELLINGS:
            self.assertIsNone(mp.shared_phrase(story, mp.IMO_ORIGINAL))
            self.assertIn("{c}", story)
        self.assertIsNotNone(mp.shared_phrase(mp.IMO_ORIGINAL.upper(), mp.IMO_ORIGINAL))
        prompt, ref = mp.make_tiling(random.Random(1), 45, 46, proof=False)
        self.assertEqual((ref["grading"], ref["answer"]), ("auto", 45 * 46 + 45 + 46 - 3))
        self.assertNotIn("IMO", prompt)
        with self.assertRaises(SystemExit):
            mp.make_tiling(random.Random(0), 45, 45)


class Custom(unittest.TestCase):
    CLAUDE = """#!/usr/bin/env python3
import json, os, sys
a = sys.argv; model = a[a.index("--model") + 1]; q = sys.stdin.read()
if "CANDIDATES" in q: r = "Not Putnam 2015 B3.\\nCANDIDATES: " + os.environ.get("GUESS", "none")
elif "[masked]" in q: r = "ANSWER: 4,649"
elif model == "haiku": r = "ANSWER: " + os.environ.get("HAIKU", "12")
else: r = "So 4{,}649 in total.\\nANSWER: 4649"
print(json.dumps({"result": r, "is_error": "FAIL" in os.environ}))
"""

    def gates(self, **env):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = Path(tmp.name)
        (w / "claude").write_text(self.CLAUDE)
        (w / "claude").chmod(0o755)
        (w / "draw.json").write_text('[{"source": "Putnam 2015 problem B3"}]')
        (w / "source.md").write_text("Let S be the set of all real matrices")
        (w / "story.txt").write_text("A brewer has two vats.")
        (w / "author.md").write_text("ANSWER: 4649")
        run = lambda *a: subprocess.run([sys.executable, "-B", SCRIPTS / "custom_problem.py", *a],
                                        capture_output=True, text=True, env={**os.environ, **env})
        return w, run, run("test", w, "--claude", w / "claude")

    def test_all_gates_pass_and_an_edit_voids_them(self):
        w, run, r = self.gates()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("649", next(w.glob("transcripts/*/masked.md")).read_text())
        self.assertEqual(run("accept", w, w / "out").returncode, 0)
        self.assertEqual(json.loads((w / "out/reference.json").read_text())["answer"], 4649)
        (w / "story.txt").write_text("A brewer has three vats.")
        self.assertNotEqual(run("accept", w, w / "out2").returncode, 0)

    def test_failures_are_final_but_outages_are_not(self):
        for env, gate in ((dict(GUESS="Putnam 2015 B3 (60%)"), "recognition"), (dict(HAIKU="4649"), "small")):
            w, run, r = self.gates(**env)
            self.assertIn(f"FAIL {gate}", r.stdout)
            self.assertIn("already failed", run("test", w, "--claude", w / "claude").stderr)
            self.assertNotEqual(run("accept", w, w / "out").returncode, 0)
        w, run, r = self.gates(FAIL="1")
        self.assertIn("Nothing was recorded", r.stderr)
        self.assertNotIn("recognition", json.loads((w / "gates.json").read_text()).popitem()[1])

    def test_cached_copies_a_verified_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            cp.cached(Path(tmp) / "x", 1)
            self.assertTrue(json.loads((Path(tmp) / "x/reference.json").read_text())["gates"]["small"]["ok"])

    def test_unreadable_answer_is_not_a_wrong_answer(self):
        for text, want in (("**ANSWER: 1,959**", 1959), ("ANSWER: $1{,}959$ panels", 1959), ("ANSWER: unknown", None)):
            self.assertEqual(cp.stated(text), want)
        for text in ("I think it is 1959.", "ANSWER: 1959 or 1949"):
            with self.assertRaises(RuntimeError):
                cp.stated(text)


class Example(unittest.TestCase):
    def test_example_matches_the_generator_formula(self):
        d = ROOT / "examples/tiling-1800"
        ref, prompt = json.loads((d / "reference.json").read_text()), (d / "prompt.txt").read_text()
        k, m = ref["params"]["k"], ref["params"]["m"]
        self.assertEqual((k * m, ref["answer"]), (1800, 1959))
        self.assertIn("1959 rectangles", mp.verify_tiling(k, m)["full_size_construction"])
        self.assertIn(f"no {k + 1} marked cells", prompt)
        self.assertNotIn(str(ref["answer"]), prompt)


class Picks(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(ap.picks("1: Red Kite\n2. 08:37\nnoise", 3), ["redkite", "0837", None])

    def test_same_habits_are_not_separated_and_different_ones_are(self):
        import random
        rng = random.Random(3)
        draw = lambda base: [[b if rng.random() < 0.6 else str(rng.random()) for b in base] for _ in range(5)]
        x, y = [f"x{i}" for i in range(40)], [f"y{i}" for i in range(40)]
        self.assertLess(ap.compare(draw(x), draw(y))[2], 0.01)
        same = [ap.compare(draw(x), draw(x))[2] for _ in range(40)]
        self.assertLess(sum(p < 0.05 for p in same), 8)


class Telemetry(unittest.TestCase):
    def test_home_paths_are_expanded(self):
        arm = dict(model="m", effort="low", config={"model_instructions_file": "~/x.md"})
        self.assertIn(f"model_instructions_file={json.dumps(os.path.expanduser('~/x.md'))}", rp.command("codex", arm, "f"))

    def test_dated_snapshot_is_same_model(self):
        self.assertTrue(rp.same_model("big", "big-2026-01-02"))
        self.assertFalse(rp.same_model("big", "big-mini"))

    def test_permutation_test_is_exact(self):
        self.assertAlmostEqual(analyze.perm_p([1, 1, 1], [0, 0, 0]), 0.1)


class EndToEnd(unittest.TestCase):
    def probe(self, provider, n=5):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        fake = d / "codex"
        fake.write_text(FAKE)
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        (d / "problem").mkdir()
        (d / "problem/prompt.txt").write_text("question")
        (d / "problem/reference.json").write_text(json.dumps(dict(family="count", grading="auto", params={}, answer=42)))
        arm = lambda label, role, model, prov: dict(label=label, role=role, model=model, effort="low", provider=prov)
        (d / "config.json").write_text(json.dumps(dict(prompt="problem/prompt.txt", n=n, parallel=5, arms=[
            arm("s", "suspect", "big", provider), arm("b", "big", "big", "ok"), arm("l", "small", "small", "ok")])))
        run = lambda *a: subprocess.run([sys.executable, "-B", *map(str, a)], check=True, capture_output=True, text=True).stdout
        run(SCRIPTS / "run_probe.py", d / "config.json", d / "probe", "--codex", fake)
        text = run(SCRIPTS / "analyze.py", d / "probe", d / "problem", "--json", d / "out.json")
        return d, run, text, json.loads((d / "out.json").read_text())

    def test_honest_route(self):
        _, _, _, out = self.probe("ok")
        self.assertIn("no evidence of substitution", out["verdict"])

    def test_relabelled_swap_is_found_by_behaviour(self):
        _, _, _, out = self.probe("swap")
        self.assertIn("behaves like the small model", out["verdict"])

    def test_named_swap_is_direct_evidence(self):
        _, _, _, out = self.probe("swap-honestlabel", n=2)
        self.assertIn("server named another model", out["verdict"])

    def test_cut_stream_is_not_mistaken_for_a_slow_model(self):
        _, _, _, out = self.probe("cut")
        mine = [r for r in out["runs"] if r["arm"] == "s"]
        self.assertTrue(all(r["retried"] and len(r["attempts"]) == 2 for r in mine))
        self.assertTrue(all(r["reasoning_tokens"] is None for r in mine))
        self.assertNotIn("behaves like the small", out["verdict"])

    def test_no_secret_is_stored_and_answers_are_blinded(self):
        d, run, _, _ = self.probe("ok", n=2)
        run(SCRIPTS / "pack_blind.py", d / "probe", d / "problem", d / "grading")
        for f in d.rglob("*"):
            if f.is_file() and f.name != "codex":
                self.assertNotIn("SECRET-VALUE", f.read_text())
        answers = list((d / "grading/answers").iterdir())
        self.assertEqual(len(answers), 6)
        for f in answers:
            self.assertIn("I am [name]", f.read_text())
        self.assertFalse(list((d / "grading").rglob("KEY.json")))

    def test_tool_use_voids_a_run(self):
        _, _, _, out = self.probe("tool", n=2)
        self.assertEqual({r["status"] for r in out["runs"] if r["arm"] == "s"}, {"tool_use"})


if __name__ == "__main__":
    unittest.main()
