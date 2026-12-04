with open("input.txt", "r") as infile:
    lines = infile.read().splitlines()
    
nidictnimap = {}   
    
for line in lines:
    if int(line) in nidictnimap:
        nidictnimap[int(line)] += 1
    else: 
        nidictnimap[int(line)] = 0

a = sorted(nidictnimap.items(), key=lambda a: a[1], reverse=True)[-3:]


tot = 1
for i in a:
    tot *= i[0]
    
print(tot)