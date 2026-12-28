# Tiling family: proof of the reference answer

Not for probed models. An n x n board has one marked cell per row and column, n = km, 2 <= k <= m,
and no monotone chain of k+1 marks in one given direction. By reflection, take that direction to
be down-right and call such chains increasing. The minimum number of rectangles is **n + k + m - 3**.

## Lower bound for one arrangement

Let A be a longest increasing chain (length a) and B a longest decreasing chain (length b).

For a mark x, write x in LL if some mark of A is weakly above and weakly right of x, and x in UR if
some mark of A is weakly below and weakly left of x. Marks of A are in both. Any other mark is in
exactly one: in neither, it would extend A; in both, A would contain two marks that are not
increasing. In the same way, x is in UL if some mark of B is weakly below and weakly right of x, and
in LR if some mark of B is weakly above and weakly left. Marks of B are in both, all others in
exactly one.

Choose cells next to the marks: the cell to the **left** of x if x is in LL and UL, **above** if in UR
and UL, **right** if in UR and LR, **below** if in LL and LR. A mark on neither chain gives one cell, a
mark on one chain two, a mark on both four. The total is n+a+b if A and B are disjoint and n+a+b+1
if they share a mark (they share at most one). At most four chosen cells fall off the board, one
per side.

**No mark-free rectangle contains two chosen cells.** Let the marks be x = (r1, c1) and y = (r2, c2).

- *Same mark.* Any rectangle containing two neighbours of x on different sides contains x.
- *Two left cells.* Let c1 < c2. The rectangle meets row r1 and covers columns c1-1 to c2-1, so it
  contains x. The other three sides follow by symmetry.
- *Left of x, above y.* If c2 >= c1, the rectangle contains x. So c2 < c1. If r1 >= r2, it contains
  y. So r1 < r2, and x is strictly above and right of y. As x is in LL and y in UR, A has a mark
  weakly above-right of x and one weakly below-left of y. These two are not increasing, a
  contradiction. The other adjacent pairs of sides follow by symmetry, using A or B.
- *Left of x, right of y.* If c2 >= c1 - 1, the rectangle contains x or y. So c2 < c1 - 1. If r1 < r2,
  the previous argument with A gives a contradiction. If r1 > r2, x is in UL and y in LR, so B has a
  mark weakly below-right of x and one weakly above-left of y, which contradicts B decreasing.
  Above and below follow by symmetry.

So at least n+a+b-3 rectangles are needed if A and B share a mark, and at least n+a+b-4 always.

## Lower bound over all allowed arrangements

Here a <= k, and ab >= n = km by the Erdos-Szekeres argument.

- If a < k, then b >= km/a and a + km/a > k + m, because t + km/t is strictly decreasing for t <= k <=
  sqrt(km). So a+b >= k+m+1, and n+a+b-4 >= n+k+m-3.
- If a = k and b > m, the same bound suffices.
- If a = k and b = m, sort the marks by the length of the longest increasing chain ending at each.
  This gives k decreasing classes of at most m marks each, with km marks in total, so every class has
  exactly m marks. An increasing chain of length k has one mark in every class. Taking B to be one of
  the classes, A and B share a mark, and n+a+b-3 = n+k+m-3.

## Construction

Number rows and columns from 0 and mark (tk + j, jm + m-1-t) for 0 <= t < m, 0 <= j < k. The longest
increasing chain is k and the longest decreasing chain is m. Scan in reading order; at each uncovered
unmarked cell place the widest possible rectangle and then extend it down as far as possible.
`make_problem.py` runs this at full size for every generated problem and checks that the result is
a valid partition into exactly n+k+m-3 rectangles.
