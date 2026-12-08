from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()

tot = 0

a = ""
for l in lines:
    a += l

print(a)

lines = [a]

for line in viz.each(lines):
    different_letters = len(set(line.strip("?").replace("?", "")))
    if different_letters <= 1:
        tot += 1
        continue

    boolean_local = True
    boolean_local2 = False
    while different_letters < len(line) and boolean_local:
        for _ in range(different_letters):
            boolean_local2 = False
            paquets = line[_::different_letters]
            print(paquets)
            viz.text(line, mark=slice(None, None, different_letters))
            viz.tick()
            if len(set(paquets)) > 1 and (len(set(paquets)) != 2 or "?" not in paquets):
                print("break", different_letters)
                different_letters += 1
                boolean_local2 = True
                break
        if not boolean_local2:
            boolean_local = False

    print(line, different_letters)
    tot += different_letters


print(tot)
