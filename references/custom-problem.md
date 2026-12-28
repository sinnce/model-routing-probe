# Making a new problem from a random source

The probing agent does this itself. Work in a private folder, not in the skill folder.

**Level: IMO problem 3 or harder, after the alteration.** The solver must find an idea that is not
visible in the statement, and the obvious approach must lead to a definite wrong number. Long
arithmetic or many cases do not replace that. A counting problem that was only a known criterion plus
careful casework was solved 3 of 3 times by haiku, sonnet and opus alike at low effort.
Extremal problems whose natural construction is not optimal work well.

1. **Draw.** `custom_problem.py draw W` picks a contest problem at random. Fetch its statement into
   `W/source.md`. Redraw if it cannot lead to one integer answer of at least 100, or if you cannot
   find the text. To use an earlier draw, add `"use": true` to it in `W/draw.json`.
2. **Alter the mathematics.** Follow `paraphrasing.md`. A new story is not enough: a model named the
   source of a restyled matrix problem at once, because the defining property was unchanged. Keep
   the key idea, and replace the property, the objects or the question. Before you go on, write down
   the key idea and the tempting wrong answer. If you can name neither, the problem is too easy.
3. **Solve it yourself** in `W/author.md`, ending with `ANSWER: <integer>`. Compute the answer in code
   by direct enumeration as well as by the theory, and compare them at several small sizes. This is the
   only gate that does not depend on models agreeing with each other, so do not skip it. If the
   answer depends on a size, write it as a function of that size.
4. **Write `W/story.txt`**, the problem text only. Rules and answer format are added for you.
5. **Test.** `custom_problem.py test W` runs the gates and stops at the first failure:

   | gate | passes if |
   |---|---|
   | wording | no run of five words in common with the source; answer and source not shown |
   | recognition | neither of two opus sessions, one with web search, lists the source as a candidate |
   | small | haiku is wrong in 3 of 3 runs |
   | large | opus agrees with the author in at least 2 of 3 runs |
   | restoration | another opus session recovers the answer from a solution with the answer masked |

   After a failure change the problem and test again. The script refuses to rerun a failed version,
   because repeating until it passes would only select a lucky run.
   - Recognized: change the property or the question, not the names.
   - Haiku is right: the idea is too visible. Add a condition that breaks the standard construction, or
     draw another source. Larger numbers alone rarely help.
   - Opus is wrong: keep the idea, and make the final computation shorter.
   - Opus agrees with itself but not with you: your answer is probably wrong. Check it first.
   - Stop after five versions of one source and draw another.
6. **Accept.** `custom_problem.py accept W OUT` writes the problem folder for `run_probe.py`.

The gates use Anthropic models, so the vendor under test does not see the problem in advance. Three
runs per model are a filter, not a measurement: haiku may still solve it now and then. The gates
say nothing about how the probed models do, so the pilot in section 3 of `SKILL.md` stays necessary.

Do not publish a new problem while you still want to use it. To add one to `examples/`, copy the
accepted folder: `cached` offers every example whose recorded small and large gates passed.
