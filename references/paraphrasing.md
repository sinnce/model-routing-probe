# Altering a published problem

Goal: neither recall nor a web search may give the answer. So change all three: the answer, the
setting and the wording. A new story alone is not enough: a search assistant recognised a pure
retelling of IMO 2025 problem 6 at once and quoted the formula for every size.

1. **List the content.** Write down every object, condition and quantifier, and the quantity asked for.
2. **Change the answer.** Add a condition or change the numbers so that the published result, and its
   obvious generalisation, is wrong. New numbers alone are weak if a known formula covers them.
   Prove the new answer, check small cases by brute force, and record the published answer under
   `known_wrong_answers`: a model that gives it was recalling.
3. **Change the setting.** Turn the grid into rooms and nights, the graph into people and calls. Drop
   names, the source, the year, giveaway numbers and stock phrases ("Determine the minimum number
   of"). Write from the list, without looking at the original.
4. **Check that nothing was lost.** Map every item of the list, and the added condition, to the new
   text and back. Watch for: consecutive, exactly one, at most one, may be left empty.
5. **Check the wording.** `shared_phrase` in `make_problem.py` must find no run of five words in common
   with the original. Then search the web for a few distinctive phrases and a one-line summary.
   If the original or a solution shows up, rewrite. Never put the answer in a search.
6. **Keep the source out of the prompt.** Put it only in `reference.json`.

A new story for the same problem goes into `RETELLINGS`. A new problem needs its own generator with
a computed answer and a test.
