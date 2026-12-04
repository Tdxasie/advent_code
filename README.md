# Advent of Code
oe oe frero

```powershell
uv sync                     # once
```

Optional: put your adventofcode.com `session` cookie in `.aoc_session` and inputs will download themselves.

## Commands

| | |
|---|---|
| `uv run aoc new` | create today's day (`<day>dec.py`, `ex.txt`, `input.txt`) |
| `uv run aoc run -e` | run the latest day on `ex.txt` |
| `uv run aoc run` | run it on the real input (timed; fetches `input.txt` if it's missing) |
| `uv run aoc submit` | submit the answer of your last real run (asks for Enter first) |
| `uv run aoc submit 1234 -d 4 -p 2` | submit a given answer for a given day / part |
| `uv run aoc p2` | start part 2 (copies `<day>dec.py` to `<day>decp2.py`) |
| `uv run aoc puzzle` | the latest day's puzzle text, as a link (`aoc new` and `aoc p2` do it too) |
| `uv run aoc input 5` | fetch the input of day 5 |
| `uv run aoc input --all` | fetch every missing input of the year (new computer) |
| `uv run aoc viz` | the replays, as a link (`--browser` to open them in your browser) |
| `uv run aoc serve --stop` | stop the local page server (`--here` to run it in the current terminal) |
| `uv run aoc -y 2024 run 4 2` | a specific year / day / part |

`-y` goes before the command. After `.venv\Scripts\Activate.ps1`, `aoc` works without `uv run`.

**Pages in VS Code:** `aoc puzzle` and `aoc viz` print `http://localhost:8737/...` links. Ctrl+click one in VS Code's terminal and it opens in the Integrated Browser. Leave the tabs open: they reload by themselves after `aoc new`, `aoc p2` and `aoc run`. The small server behind them starts by itself, in the background, and only serves those pages, only to your machine. Example runs (`-e`) get their own replay: switch with the *Input / Example* buttons. An empty `ex.txt` gets filled with the puzzle's first example block: check it's the right one.

**Submitting:** the answer is the last line your solution prints. The verdict plays in the open puzzle tab. `.aoc/answers.json` keeps every attempt, so `aoc submit` refuses an answer already rejected, an answer beyond a known "too high" / "too low", and anything during the lockout after a wrong answer.

**New computer:** `uv sync`, put the cookie in `.aoc_session`, then `uv run aoc input --all`.

## Viz

```python
from aocviz import viz
```

Nothing else to set up. Positions are always `(row, col)`, like `lines[row][col]`.

### `viz.each(...)`: wrap a `for` loop

```python
tot = 0
for line in viz.each(lines):            # was: for line in lines:
    tot += int(line)
```

One snapshot per iteration (at most about 2,500, whatever the input size). The loop becomes a step, titled with its line of code. Works with any iterable: `viz.each(range(len(lines)))`, `viz.each(pairs)`…

### `viz.tick()`: same thing for a `while` loop

```python
while queue:
    viz.tick()                          # first line of the body
    r, c = queue.popleft()
    ...
```

### `viz.sorted(...)`: an animated sort

```python
counts = {}
for line in viz.each(lines):            # counts is drawn as bars
    counts[int(line)] = counts.get(int(line), 0) + 1

top = viz.sorted(counts.items(), key=lambda kv: kv[1])[-3:]   # was: sorted(...)

for k, v in viz.each(top):              # the 3 winners turn gold
    tot *= k
```

Same result as `sorted()`, guaranteed. It animates only when the items are bars already on screen (the keys, or `(key, value)` pairs). Otherwise it's a plain `sorted()`.

### `viz.finditer(...)`: regex matches lighting up

```python
regexp = re.compile(r"mul\((\d+),(\d+)\)")
for m in viz.finditer(regexp, text):    # was: regexp.finditer(text)
    tot += int(m[1]) * int(m[2])
```

Same matches as `finditer`. The text is shown as a block and each match lights up gold. Also accepts a pattern string: `viz.finditer(r"\d+", text)`.

### `viz.trail(pos)`: a moving trail

```python
while inside(pos):
    viz.tick()
    pos = move(pos)
    viz.trail(pos)                      # the line grows, the head glows
```

Several trails: `viz.trail(a, name="A")`, `viz.trail(b, name="B", tone="teal")`. Clear one: `viz.path("A", None)`.

### `viz.mark(...)`: highlight cells

```python
for x in viz.each(range(len(lines))):
    for y in range(len(lines[0])):
        if found(x, y):
            viz.mark((x, y))                          # one cell
            viz.mark([(x, y), (x, y + 1)], "teal")    # several cells, another colour
```

Colours: `gold` (default), `teal`, `rose`, `violet`, `sky`, `moss`, `ivory`, `#hex`, `"teal@0.4"` (transparent), or a **number** (mapped onto a colour scale across the whole replay).

### `viz.step(...)`: start a step by hand

```python
viz.step("merge the ranges")
ranges = merge(ranges)
```

`each`, `tick`, `sorted` and `finditer` already start a step on their own. Use this only for a phase with no loop.

### Automatic, at each snapshot

| In your variables | On screen |
|---|---|
| `lines` shaped like a grid | the map + the current row + `lines[i] = ...` changes shown live |
| `tot`, `res`, `count`… | live metrics (large charts when there's no map) |
| `counts = {3: 12, 7: 4}` (number → number) | bars |
| `seen = {(r, c), ...}` / `dist = {(r, c): 4}` | coloured cells (by value for numbers) |
| the last `print(...)` | the answer, shown at the end |

Ignored: single-letter names, values that never change, and numbers that zigzag constantly (positions, indices).

### When it guesses wrong

```python
for x in viz.each(rows, grid=False):              # it's not a map
for x in viz.each(rows, grid=lines[3:-3]):        # draw this grid (e.g. without your padding)
for x in viz.each(rows, track="tot"):             # only these variables (or ["tot", "res"])
viz.answer(tot)                                   # the answer isn't the last print
viz.title("Guard Gallivant")                      # name the replay (default: "Day N")
```

`AOCVIZ=0` turns everything off: `each`, `sorted` and `finditer` then return your data unchanged.

**Player:** `Space` play · `←` `→` step · `+` `−` speed · `T` theme · `P` image · `R` video · `F` re-centre · `J` `K` previous / next day
