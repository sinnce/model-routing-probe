# model-routing-probe

A Claude Code skill that gathers evidence on whether an API, proxy or gateway really serves the
model you asked for. It drives the [Codex CLI](https://github.com/openai/codex).

- **Fresh problems.** Randomized problems with computationally checked answers, so recall of a
  published solution does not help.
- **Altered olympiad problem.** An IMO problem with an added condition, new numbers and a new setting:
  the published answer is wrong for it, and a search for the wording does not lead to the original.
- **New problems on demand.** Draws a random contest problem, has the agent alter it, and accepts it only
  if models cannot name the source, haiku fails, opus succeeds and the answer can be recovered from a
  masked solution. `--cached` skips this and uses the verified examples.
- **Random-pick fingerprint.** Compares the habits of the arms when they choose "at random".
- **Reference arms.** The suspect route is compared with the large model on a trusted route and with
  the small model by name, in interleaved, blinded runs.
- **Several signals.** Served model name, answer quality, whether gaps are admitted, reasoning tokens
  and generation speed. A signal counts only if it separates the two references.
- **Restarts are not slowness.** Each generation attempt is timed on its own, so a proxy that cuts
  long streams is not mistaken for a slower model.
- **Per-request view.** Looks for routes that swap only some requests, and states how likely a
  partial swap was missed.

## Install

```bash
git clone https://github.com/sinnce/model-routing-probe ~/.claude/skills/model-routing-probe
```

Then ask Claude something like "is my proxy really serving the model I asked for?". Python 3.9+ and
a working `codex` are required; there are no Python dependencies.

## Use without Claude

```bash
python3 scripts/make_problem.py --family count --n 9 --out work/problem
python3 scripts/run_probe.py --help            # config format
python3 scripts/run_probe.py work/config.json work/probe --dry-run
python3 scripts/run_probe.py work/config.json work/probe
python3 scripts/analyze.py work/probe work/problem
python3 scripts/analyze_picks.py work/picks-probe work/picks   # for --family picks
```

## Limits

- It shows whether a route **behaves like** a reference. It cannot see inside a vendor, and a served
  model name can be rewritten on the way.
- Vendors stream reasoning summaries, not the raw chain of thought.
- Small samples give leads, not proof. "Inconclusive" is a normal result.
- Every run spends your quota. The runner never stores the raw trace, which can hold credentials.

Read [references/interpretation.md](references/interpretation.md) before you accuse anyone.

## Tests

```bash
python3 -m unittest discover -s tests          # offline, uses a fake codex
```

## License

MIT
