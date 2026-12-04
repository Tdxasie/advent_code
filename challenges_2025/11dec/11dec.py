from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()

tot = 0
for line in viz.each(lines):
    pass

print(tot)
