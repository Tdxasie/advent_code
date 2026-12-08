from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()

tot = 0

trees = []
for i, line in enumerate(lines):
    for j, char in enumerate(line):
        if char == "#":
            trees.append((i, j))

maxsize = min(max([i[0] for i in trees]), max([i[1] for i in trees]))

for i, treei in enumerate(viz.each(trees)):
    for j, treej in enumerate(trees):
        if treei == treej or treei[0] > treej[0] or treei[1] >= treej[1]:
            continue
        viz.path("lsdf", (treei, treej))
        # viz.tick()
        nombre_cases_hozirontale = treej[0] - treei[0]
        nombre_cases_pas_zorimontales = treej[1] - treei[1]

        if (
            treej[0] - nombre_cases_pas_zorimontales,
            treej[1] + nombre_cases_hozirontale,
        ) in trees and (
            treei[0] - nombre_cases_pas_zorimontales,
            treei[1] + nombre_cases_hozirontale,
        ) in trees:
            tot += 1
            viz.path(
                f"square {tot}",
                (
                    treei,
                    treej,
                    (
                        treej[0] - nombre_cases_pas_zorimontales,
                        treej[1] + nombre_cases_hozirontale,
                    ),
                    (
                        treei[0] - nombre_cases_pas_zorimontales,
                        treei[1] + nombre_cases_hozirontale,
                    ),
                    treei,
                ),
                viz.col(),
            )

print(tot)
