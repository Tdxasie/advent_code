from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()

tot = 0
COLORS = ["gold", "teal", "rose", "violet", "sky", "moss"]

trees = []
for i, line in enumerate(viz.each(lines)):
    for j, char in enumerate(line):
        if char == "#":
            viz.mark((i, j), "ivory")
            trees.append((i, j))

maxsize = min(max([i[0] for i in trees]), max([i[1] for i in trees]))

for i, tree in enumerate(viz.each(trees)):
    r, c = tree
    reach = maxsize - max(tree)
    viz.point("tree", tree, "ivory")
    viz.path("probe", [(r + reach, c), (r, c), (r, c + reach)], "ivory@0.3")
    for j in range(1, reach + 1):
        if (r, c + j) in trees and (r + j, c + j) in trees and (r + j, c) in trees:
            tot += 1
            viz.path(f"square {tot}", [(r, c), (r, c + j), (r + j, c + j), (r + j, c), (r, c)], COLORS[tot % len(COLORS)])

viz.path("probe", None)
viz.point("tree", None, tone=None)
print(tot)