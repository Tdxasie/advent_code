import math

from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()


points = [tuple(int(i) for i in (a.split(","))) for a in lines]


def dist(p1, p2):
    return math.sqrt((p1[0] - p2[0]) ** 2 + (p1[1] - p2[1]) ** 2 + (p1[2] - p2[2]) ** 2)


def closest(point):
    return min(
        [tuple((p, dist(p, point))) for p in points if p != point], key=lambda a: a[1]
    )[0]


tot = 0

all_distances = {}
viz.watch(all_distances, sort="value")
for p1 in viz.each(points):
    distances = []
    for p2 in points:
        if p1 != p2:
            if (p2, p1) in all_distances:
                continue
            all_distances[(p1, p2)] = dist(p1, p2)
            viz.edge(p1, p2, "white", id="dist")

    viz.clear("dist")


circuits = {}
circuit_number = 0
viz.watch(circuits)
print(all_distances)
while len(circuits.keys()) < 1000:
    viz.tick()
    p1, p2 = min(all_distances, key=all_distances.get)

    print(f"looking at {p1} and {p2}")

    if p1 in circuits and p2 in circuits:
        if circuits[p1] != circuits[p2]:
            circuit_number += 1
            viz.edge(p1, p2)
            old1, old2 = circuits[p1], circuits[p2]
            for k, v in circuits.items():
                if v in (old1, old2):
                    circuits[k] = circuit_number

    if p1 in circuits and p2 not in circuits:
        circuits[p2] = circuits[p1]
        viz.edge(p1, p2)
        print(f"Added {p2} to {p1} circuit :  {circuit_number}")

    if p2 in circuits and p1 not in circuits:
        circuits[p1] = circuits[p2]
        viz.edge(p1, p2)
        print(f"Added {p1} to {p2} circuit :  {circuit_number}")

    if p1 not in circuits and p2 not in circuits:
        circuit_number += 1
        circuits[p1] = circuit_number
        circuits[p2] = circuit_number
        viz.edge(p1, p2)
        print(f"Added {p1} and {p2} to circuit {circuit_number}")

    print(f"poped {p1} and {p2}", end="\n\n")
    all_distances.pop((p1, p2))

print(circuits)

ccircuits = {}
for pts, c in circuits.items():
    if c not in ccircuits:
        ccircuits[c] = [pts]
        continue
    ccircuits[c].append(pts)

for c in ccircuits:
    ccircuits[c] = len(ccircuits[c])

sizes = sorted(ccircuits.values(), reverse=True)
tot = math.prod(sizes[:3])

print(sizes)
print(p1, p2)
print(p1[0] * p2[0])
