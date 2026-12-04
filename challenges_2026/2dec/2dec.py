import cmath
from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()

program = (
    lines[0]
    .replace("r", "1")
    .replace("o", "2")
    .replace("y", "3")
    .replace("g", "4")
    .replace("b", "5")
    .replace("v", "6")
)
program = "1" + program
colors = "123456" * 100
tot = 0

# --- viz: a colour wheel, and a comet showing the arc travelled at each step
NAMES = " roygbv"
TONES = [None, "rose", "#e0975a", "gold", "moss", "sky", "violet"]


def at(slots, radius):  # a point on the wheel, 60° per colour slot
    return radius * cmath.exp(1j * cmath.pi / 3 * slots)


for c in range(1, 7):
    viz.path(
        f"ring {c}",
        [at(c - 1 + k / 10, 10) for k in range(-4, 5)],
        TONES[c],
        head=False,
    )
    viz.point(NAMES[c], at(c - 1, 11.4), TONES[c], label=NAMES[c])
# ---

for i in viz.each(range(len(program) - 1)):
    inst1 = int(program[i])
    inst2 = int(program[i + 1])
    _before = tot

    if inst1 < inst2:
        tot += inst2 - inst1
    else:
        tot += 6 - (inst1 - inst2)

    _arc = [
        at(_before + k / 6, 8.6) for k in range(6 * (tot - _before) + 1)
    ]  # the jump, 10° per point
    viz.path("comet", _arc, TONES[inst2])
    viz.caption(f"{NAMES[inst1]} → {NAMES[inst2]}   +{tot - _before}")

print(tot)
