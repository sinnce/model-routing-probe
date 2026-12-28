# Reading the evidence

## Strength of evidence

| evidence | strength | why |
|---|---|---|
| Server response names another model for the main request | direct | it is the server's own statement |
| Several signals match `small` and differ from `big`, repeated in a second probe | strong indirect | hard to explain without a different model, though a config difference could do it |
| One signal looks like `small` | lead only | load, effort or chance can cause it |
| Server response names the requested model | weak support | a proxy can rewrite the field, and a vendor can label what it likes |
| One bad or strange answer | almost none | see the first case below |

## False alarms seen in practice

**A confident wrong proof.** A suspect route produced a proof built on a false lemma. It looked
like a small model. The trusted route gave the same wrong answer in half of its runs, while the
small model admitted it could not finish. Always check what `big` does on the same problem.

**Timeouts and slow answers.** Runs through a proxy took far longer and some never finished. The
proxy was closing every stream after a fixed time, and the client restarted from zero. Signs of
this: several attempts in `run.json`, with the cut at nearly the same elapsed time in each run.
Speed measured over wall-clock time was then three to seven times too low; measured inside the
attempt that finished, it matched the trusted route. So:

- compare `tokens_per_s`, which the runner computes per finished attempt, not `wall_s`;
- do not compare `reasoning_tokens` for restarted runs, as the count covers only the last attempt;
- report the cut as a finding of its own. It costs quota and harms long tasks.

Delay can still be a clue. Look for a different speed inside single attempts, a long wait before
the first event (`created_s`), or capacity errors followed by an answer in another style.

**An answer demanded too early.** A prompt that asked for the answer on the first line made the small
model guess without reasoning, while the large one still reasoned. That separates models, but it
measures obedience to a format, not ability. The generated prompts ask for the answer last.

**A model that ran out of arithmetic.** On a counting problem both models found the right method and
still got wrong totals. All-zero scores do not mean the reference is wrong or the models are equal;
pick a smaller size and look at the reasoning tokens.

**A solver with a calculator.** A chat website solved a counting problem that the Codex route kept
getting wrong by hand. The website may run code unseen, so the two results are not comparable.
Compare routes only with the same client, effort and tools.

**Random picks that every model shares.** In one probe four models all chose the same animal, fruit
and small numbers, and the test could not tell most pairs apart. No difference then means no power, not
the same model. A difference shows only that the arms behave differently, and unequal instructions
can cause that too.

**A different model in the trace.** Approval reviewers, warm-up requests and title generation use
their own models. The runner switches the approval reviewer off. Tools that flag any other model
name will report these as rerouting; look at the row for the main turn.

**Wrong route tested.** The session in question may have used another provider than the current
config default. Check the session record first.

## Partial and per-account swaps

Averages hide a route that swaps some requests. Use the per-request view, which is available when
the references do not overlap on speed or reasoning tokens. If a share f of requests is swapped,
n requests all miss it with probability (1-f)^n: at f=10%, 30 requests still miss it 4% of the
time. This assumes each request is routed independently. A proxy that keeps a client on one
account breaks that assumption, so ask for account pinning or compare the proxy's own logs with
the start times (`started_at`) of the odd runs.

## Speed

Generation speed is often very stable per model, so it can separate models better than answer
quality does. It is also set by hardware, load and service tier, so it can change from one day to
the next. Compare it only with references from the same probe, and only for answers of at least
several hundred tokens.

## Limits

This method cannot rule out a substitute that matches the references in quality, length and speed,
and it cannot see inside the vendor. It shows whether a route behaves like a reference.
