from uuid import uuid4

with open("input.txt", "r") as infile:
    lines = infile.read().splitlines()


class Rangebest:
    def __init__(self, a, b) -> None:
        self.lowerbound = a
        self.higherbound = b
        self.contained = False

        self.id = uuid4()

    def does_contain(self, i):
        if self.lowerbound <= i < self.higherbound:
            return True
        return False

    def size(self):
        return self.higherbound - self.lowerbound + 1

    def mark(self):
        self.contained = True

    def __eq__(self, value: object) -> bool:
        return (
            self.lowerbound == value.lowerbound
            and self.higherbound == value.higherbound
        )

    def __repr__(self) -> str:
        return f"({self.lowerbound}, {self.higherbound}) {'contained' if self.contained else 'uncontained'}"


ranges: list[Rangebest] = []
shesfreshsofreshexcitingtinlinninin = set()
for line in lines:
    if "-" in line:
        a, b = line.split("-")
        a, b = int(a), int(b)

        ranges.append(Rangebest(a, b))


valid_ids = []

print(ranges)

for r in ranges:
    for p in ranges:
        print(p, r)
        if p.id == r.id:
            continue
        elif r == p and p.id != r.id and not r.contained:
            p.mark()
        elif r == p and p.id != r.id and not p.contained:
            r.mark()
        elif r.does_contain(p.lowerbound) and not r.does_contain(p.higherbound):
            r.higherbound = p.higherbound
            p.mark()
        elif r.does_contain(p.higherbound) and not r.does_contain(p.lowerbound):
            r.lowerbound = p.lowerbound
            p.mark()
        elif r.does_contain(p.lowerbound) and r.does_contain(p.higherbound):
            p.mark()


print(ranges)

tot = 0
for r in ranges:
    if not r.contained:
        tot += r.size()

print(tot)
