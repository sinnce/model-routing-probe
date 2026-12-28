---
name: model-routing-probe
description: Gather evidence on whether an LLM API, proxy or gateway is really serving the model you asked for, or silently substituting a smaller one. Runs blinded, repeated requests against trusted reference arms through the Codex CLI and compares served model name, answer quality, random-pick habits, reasoning tokens and generation speed, per request and per route. Use this whenever the user suspects model routing, rerouting, downgrading or model swapping, says a model "feels dumber", "answers like the small one" or is suddenly slow or timing out, asks which model actually answered, or wants to verify a proxy or one account in a pool, even if they never say "probe".
license: MIT
compatibility: Codex CLI signed in or configured with a provider, Python 3.9+. Subagents are used for blinded proof grading.
---

# Model routing probe

The question is always "is the suspect route serving model BIG, or something else?". One bad
answer cannot settle it: large models also give confident wrong proofs. What settles it is
comparing the suspect with **known** references on the same task at the same time.

Read `references/interpretation.md` before you tell the user what any result means. It lists the
false alarms that this method has already produced.

## Modes

- **Default:** `picks`, one verified example, and one new problem that you make from a random source and
  that passes the quality gates (`references/custom-problem.md`). The gates cost up to 9 Claude
  calls per version of the problem, before any probe run.
  They run at low effort; pass `--effort` only if the user explicitly asks for another level.
- **`--cached`:** `picks` and one verified example only. No problem is made and no gate is run. Use it
  when the user passes `--cached` or wants to save tokens. The examples are public, so a model may
  have seen them: say so in the report.

## 1. Start with the free evidence

Look at what exists before spending quota:

- **Requested model and route.** In `~/.codex/sessions/**/rollout-*.jsonl`, read `session_meta`
  (`model_provider`) and `turn_context` (`model`, `effort`). A session keeps the provider it
  started with, whatever the config file says now. The model field in local token records may be
  the requested name, so it does not prove what was served.
- **Auxiliary models.** Approval reviewers and title generators are separate requests to other
  models. They are not substitutions.

## 2. Agree on the design

Three arms, all with the same prompt and reasoning effort:

| role | what it is |
|---|---|
| `suspect` | the route in question, asking for BIG |
| `big` | BIG through the most trusted route, ideally the vendor directly |
| `small` | the model you suspect is being substituted, asked for by name |

If the vendor itself is under suspicion, `big` is not trustworthy either. Say so: the probe can
then show only whether the two routes differ and whether either resembles `small`.

A pooled proxy may send each request to a different account, so a few runs can miss one bad
account. If the proxy can pin an account, give each account its own arm. Otherwise use many short
requests; the analyzer prints the chance of having missed a partial swap.

**Start small.** Begin with one or two runs per arm; that is often enough to see an obvious mismatch or
a broken route. Tell the user the total number of runs and get their agreement before going beyond
about ten, because this spends their quota and hard problems can take 20 minutes per run. If they do
not want repeats, report what the small sample shows and what it cannot show.

## 3. Make the problem

```bash
S=~/.claude/skills/model-routing-probe
python3 $S/scripts/make_problem.py --family count  --n 10 --out W/problem   # numeric, scored automatically
python3 $S/scripts/make_problem.py --family tiling --out W/problem          # proof, needs blinded grading
python3 $S/scripts/make_problem.py --family imo    --out W/imo              # same problems, answer scored automatically
python3 $S/scripts/make_problem.py --family picks  --out W/picks            # random-pick fingerprint
```

The maths problem for each mode:

```bash
python3 $S/scripts/custom_problem.py cached W/example    # both modes: a random verified example
python3 $S/scripts/custom_problem.py draw W/new          # default mode: then follow references/custom-problem.md
```

Give each problem its own config and probe folder. Random picks and maths fail in different ways, so
agreement between them means more than either result alone.

Parameters and wording are randomized and the answer is checked by computation, so a remembered
answer to a published problem does not help. Only `prompt.txt` goes to a model.

- `count` suits many short requests, and so partial or per-account swaps.
- `tiling` shows how a model reasons and whether it admits a gap. It is hard enough that most
  answers score zero, so do not rely on its score alone.
- `imo` gives the `tiling` problems with a short justification and scores only the final answer, so
  it needs no grader. A right answer may still be a guess. Opus recognizes the origin of these problems,
  but the published answer is wrong for them.
- Every problem taken from a publication must differ in all three: **a condition or numbers that
  change the answer, a new setting, and new wording**, so that neither recall nor a web search gives
  the solution. To write one by hand, follow `references/paraphrasing.md`.
- `picks` asks for spontaneous random choices and compares the habits of the arms. Runs are short,
  so use at least five per arm, at low effort.

**Worked example.** `examples/tiling-1800/` holds a fixed `tiling` problem: IMO 2025 problem 6 with an added
condition that changes the answer. At low effort haiku solved it in 0 of 3 runs, sonnet and opus in 3 of 3. Pass that folder wherever a problem folder is expected, and
grade it as in section 5. Its text and answer are published with this skill, so a model may have
seen them: use it for pilots and for comparison with older results, and generate a fresh `tiling`
problem before you report a conclusion. Never show a probed model its `reference.json`.

**Same context for `picks`.** The Codex CLI sends different built-in instructions for each model, which
alone can shift the picks. Give every arm the same file:
`"config": {"model_instructions_file": "~/probe/instructions.md"}`. The analyzer warns if input sizes
still differ.

**Pilot first.** Run the `big` and `small` arms once or twice each. If both always pass or both always
fail, change `--n` before spending the suspect's runs: a problem that cannot separate the
references cannot say anything about the suspect.

## 4. Run

Write the config (the format is in `run_probe.py --help`), check it with `--dry-run`, then run it
in the background:

```bash
python3 $S/scripts/run_probe.py W/config.json W/probe
tail -f W/probe/runs/*/live.md     # reasoning summaries, live, under blinded ids
```

Six runs per arm detects only near-complete separation. Set `timeout_s` well above the longest
`big` pilot run, since a short cap removes exactly the runs that think longest. Runs that called a
tool are excluded, as they no longer measure unaided reasoning.

Vendors send reasoning **summaries**, not the raw chain of thought. Use the stream to see whether
a run is alive, stalled or restarted, not to identify the model.

Write down the primary signal and the decision rule before you look at any answer. Do not open
`KEY.json` until grading is finished.

## 5. Grade blind (proof problems only)

```bash
python3 $S/scripts/pack_blind.py W/probe W/problem G     # G must be outside W/probe
```

Give one fresh subagent the folder `G` and the brief in `references/grading.md`. Grade all answers
in a single batch, and do not tell the grader about models, routes or your suspicion. If the
suspect model is also your usual grader, use a different one.

## 6. Analyze and report

```bash
python3 $S/scripts/analyze.py W/probe W/problem [--scores G/scores.json]
python3 $S/scripts/analyze_picks.py W/picks-probe W/picks
```

A signal counts only if it separates `big` from `small` in this same probe. Report in this order:

1. The verdict in one sentence, with its strength: direct, strong indirect, weak, or inconclusive.
2. A table of the arms: runs, failures, score, reasoning tokens, speed.
3. The per-request view: any runs that look like `small`, and how large a partial swap could have
   been missed.
4. What was not tested, and which findings were noticed only after seeing the data.

"Inconclusive" is a normal result. Do not present it as clearing the route or as proof of a swap.
Never write prompts, credentials, proxy addresses or account details into anything you publish.
