from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()

tot = 0

trees = []
for i, line in enumerate(viz.each(lines)):
    for j, char in enumerate(line):
        if char == "#":
            viz.mark((i,j))
            trees.append((i,j))

maxsize = min(max([i[0] for i in trees]), max([i[1] for i in trees]))


print(maxsize)
for i, tree in enumerate(viz.each(trees)):
    for j in range(1, maxsize - max(tree) + 1):
        # viz.mark((tree[0] + j, tree[1]))
        # viz.mark((tree[0], tree[1]+j))
        if (tree[0], tree[1]+j) in trees and (tree[0]+j, tree[1]+j) in trees and (tree[0]+j, tree[1]) in trees:
            tot += 1
            viz.path(f"square {tot}", [(tree[0], tree[1]), (tree[0], tree[1]+j), (tree[0]+j, tree[1]+j), (tree[0]+j, tree[1]), (tree[0], tree[1])], viz.col())


print(tot)