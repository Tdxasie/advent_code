from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()

program = lines[0].replace('r', '1').replace('o', '2').replace('y', '3').replace('g', '4').replace('b', '5').replace('v', '6')

program = '1' + program

colors = "123456" * 100

tot = 0

for i in range(len(program) - 1):
    inst1 = int(program[i])
    inst2 = int(program[i+1])    
    
    
    if inst1 < inst2:
        tot += inst2 - inst1
    else: 
        tot += 6 - (inst1 - inst2)

    

print(tot)
