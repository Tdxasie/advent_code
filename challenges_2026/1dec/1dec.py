from aocviz import viz

with open("input.txt", "r") as infile:
    lines = infile.read().splitlines()
    
    
nidictnimap = {}

for line in viz.each(lines):
    if int(line) in nidictnimap:
        nidictnimap[int(line)] += 1
    else: 
        nidictnimap[int(line)] = 0
        
a = viz.sorted(nidictnimap.items(), key=lambda a: a[1])[-3:]

tot = 1
for i in viz.each(a):
    tot *= i[0]
print(tot)