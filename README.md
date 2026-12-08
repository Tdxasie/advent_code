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
| `uv run aoc stars` | read your stars on adventofcode.com (`--all`: every year) |
| `uv run aoc submit` | submit the answer of your last real run (asks for Enter first) |
| `uv run aoc submit 1234 -d 4 -p 2` | submit a given answer for a given day / part |
| `uv run aoc p2` | start part 2 (copies `<day>dec.py` to `<day>decp2.py`) |
| `uv run aoc puzzle` | the latest day's puzzle text, as a link (`aoc new` and `aoc p2` do it too) |
| `uv run aoc input 5` | fetch the input of day 5 |
| `uv run aoc input --all` | fetch every missing input of the year (new computer) |
| `uv run aoc viz` | the replays, as a link |
| `uv run aoc viz -b` | the replays in your browser; if a tab already shows them, no new one: its title flashes ★ here ★ |
| `uv run aoc vscode` | install / update the VS Code extension (then *Developer: Reload Window*) |
| `uv run aoc open` | lay VS Code out for the latest day (`aoc open 3` for day 3) |
| `uv run aoc serve --stop` | stop the local page server (`--here` to run it in the current terminal) |
| `uv run aoc -y 2024 run 4 2` | a specific year / day / part |

`-y` goes before the command. After `.venv\Scripts\Activate.ps1`, `aoc` works without `uv run`.

**The VS Code extension** (`aoc vscode`, once):
- **Calendar** in the side bar (★ icon), with buttons for every step of the day below the grid: your stars (read from adventofcode.com, refreshed hourly, *sync* to force it), the countdown to the next puzzle, `‹ ›` to browse previous years, click a day to open it.
- **Layout:** `aoc new` / `aoc open` / a click in the calendar puts the code on the left, the *Puzzle* and *Replays* tabs top right, `ex.txt` / `input.txt` bottom right, the terminal below.
- **Automatic:** after a run the *Replays* tab comes forward; after `aoc submit` the *Puzzle* tab plays the verdict, and a correct part one offers to start part two. At 06:00 a notification opens the new day.
- **Status bar:** stars · current day · last answer (click to submit) · countdown · *example on save* toggle.
- Settings (`aoc.*`): `command` (default `uv run aoc`), `runOnSave`.

**Without the extension:** `aoc puzzle` and `aoc viz` print `http://localhost:8737/...` links. Ctrl+click opens them in VS Code's Integrated Browser, and they reload by themselves. Example runs (`-e`) get their own replay: switch with the *Input / Example* buttons. An empty `ex.txt` gets filled with the puzzle's first example block: check it's the right one.

**Submitting:** the answer is the last line your solution prints. The verdict plays in the open puzzle tab. `.aoc/answers.json` keeps every attempt, so `aoc submit` refuses an answer already rejected, an answer beyond a known "too high" / "too low", and anything during the lockout after a wrong answer.

**New computer:** `uv sync`, put the cookie in `.aoc_session`, then `uv run aoc input --all`.

## Keyboard shortcuts

**VS Code** (with the extension), all on `Ctrl+Shift+Alt`. The same actions are buttons under the calendar.

| Keys | Action |
|---|---|
| `Ctrl+Shift+Alt+E` | run the current day on `ex.txt` |
| `Ctrl+Shift+Alt+R` | run it on the real input |
| `Ctrl+Shift+Alt+S` | submit the last answer (asks to confirm) |
| `Ctrl+Shift+Alt+2` | start part two |
| `Ctrl+Shift+Alt+P` | show the Puzzle tab |
| `Ctrl+Shift+Alt+V` | show the Replays tab |
| `Ctrl+Shift+Alt+B` | the replays in your browser (reuses an open tab) |
| `Ctrl+Shift+Alt+N` | new day |
| `Ctrl+Shift+Alt+O` | open a day in the layout |

"Current day" means the solution file you're editing, otherwise the latest day. To change a shortcut: `Ctrl+K Ctrl+S`, then search for `AoC:`.

**Replay player**

| Keys | Action |
|---|---|
| `W` | show / hide the watch panel |
| `X` | explore a watched variable (`Esc` to close) |
| `B` | in the VS Code tab: open in your browser (same as the **Browser** button) |
| `Space` | play / pause |
| `←` `→` | one frame back / forward (`Shift`: 5% of the replay) |
| `Home` `End` | first / last frame |
| `+` `−` (or `↑` `↓`) | faster / slower |
| `J` `K` | next / previous replay |
| `T` | ink / paper theme |
| `P` | save the frame as a PNG |
| `R` | film the replay as a video |
| `F` or double-click | re-centre |
| mouse wheel / drag | zoom / pan (rotate in 3D) |

**Verdict screen:** `Esc` or a click closes it.

## Viz

```python
from aocviz import viz
```

Nothing else to set up. Positions are always `(row, col)`, like `lines[row][col]`.

### `viz.each(...)`: wrap a `for` loop

```python
tot = 0
for line in viz.each(lines):  # was: for line in lines:
    tot += int(line)
```

One snapshot per iteration (at most about 2,500, whatever the input size). The loop becomes a step, titled with its line of code. Works with any iterable: `viz.each(range(len(lines)))`, `viz.each(pairs)`…

### `viz.tick()`: same thing for a `while` loop

```python
while queue:
    viz.tick()  # first line of the body
    r, c = queue.popleft()
    ...
```

### `viz.sorted(...)`: an animated sort

```python
counts = {}
for line in viz.each(lines):  # counts is drawn as bars
    counts[int(line)] = counts.get(int(line), 0) + 1

top = viz.sorted(counts.items(), key=lambda kv: kv[1])[-3:]  # was: sorted(...)

for k, v in viz.each(top):  # the 3 winners turn yellow
    tot *= k
```

Same result as `sorted()`, guaranteed. If the items are bars already on screen (the keys, or `(key, value)` pairs), those bars move. Otherwise numbers (or `key(item)`) are drawn as bars of their own, on a view of their own for that step: `viz.sorted([d.weight() for d in tree.all_nodes()])` works too. On the last frame, the bar equal to the answer turns yellow.

### `viz.finditer(...)`: regex matches lighting up

```python
regexp = re.compile(r"mul\((\d+),(\d+)\)")
for m in viz.finditer(regexp, text):  # was: regexp.finditer(text)
    tot += int(m[1]) * int(m[2])
```

Same matches as `finditer`. The text is shown as a block and each match lights up yellow. Also accepts a pattern string: `viz.finditer(r"\d+", text)`.

### `viz.trail(pos)`: a moving trail

```python
while inside(pos):
    viz.tick()
    pos = move(pos)
    viz.trail(pos)  # the line grows, the head glows
```

Several trails: `viz.trail(a, name="A")`, `viz.trail(b, name="B", tone="green")`. Clear one: `viz.path("A", None)`, or give it `id=` and `viz.clear(...)` it.

### `viz.mark(...)`: highlight cells

```python
for x in viz.each(range(len(lines))):
    for y in range(len(lines[0])):
        if found(x, y):
            viz.mark((x, y))  # one cell
            viz.mark([(x, y), (x, y + 1)], "green")  # several cells, another colour
```

In 3D, `viz.mark([x, y, z])` colours that point of the cloud. A point can be a list or a tuple.

With a mask: `viz.mark(kernel, at=(x, y))` highlights the mask's non-empty cells, centred on `(x, y)`.

### `viz.edge(a, b)`: link two points

```python
viz.edge(p, q)  # a line between two points (3D included), yellow
viz.edge(p, q, "green")  # another colour;  viz.edge(p, q, None) removes it
```

At most 3000 edges are on screen at once. Past that, new ones aren't drawn and the run prints a warning. A big input stays readable and its replay stays small.

### `id=` and `viz.clear(id)`: remove a group of drawings

Every drawing function takes `id=`: `mark`, `cell(s)`, `edge`, `point(s)`, `node`, `path`, `trail`. `viz.clear(that_id)` removes everything drawn with it, in one call:

```python
for p1 in viz.each(points):
    for p2 in points:
        viz.edge(p1, p2, "white@0.12", id="dist")  # everything looked at, faint
viz.clear("dist")  # gone
viz.edge(a, b)  # only this one stays
```

Drawn and cleared in the same loop turn (like above, but with the clear inside the `p1` loop)? The drawings get a frame of their own just before the clear, so you see them, then what comes after.

Long or heavy replays (hundreds of thousands of `tick()`s, hundreds of edges per turn...) merge their frames two by two as needed, so the whole run stays covered evenly, just coarser, and the file stays a few MB. The last frame always has the final state.

In 3D, a cloud point that `viz.mark(..., id=...)` coloured goes back to the cloud's colour when its id is cleared. `viz.clear()` with no argument still clears every cell mark.

### Strings: `viz.text`, `viz.split`, `viz.replace`, `viz.diff`

```python
viz.text(line)  # show a string (named after its variable)
viz.text(
    line, mark=(i, j)
)  # line[i:j] highlighted; also a slice, a re.Match, or a list of them
viz.text(line, mark=r"\?")  # a regex (str or compiled): every match highlighted
viz.text(
    line, mark=slice(None, None, k)
)  # the characters line[::k] takes (a range works too)
viz.text(
    line, mark=matches, at=[i, j]
)  # carets before line[i] and line[j] (two pointers, a window...)
viz.text(line, mark=m, tone="red")  # another colour (or (i, j, "red") inside the list)

rule, letter, pwd = viz.split(
    line
)  # was: line.split()   same result, the pieces shown on the line
s = viz.replace(
    s, "H", "HO"
)  # was: s.replace(...) same result, what was put in lights up
viz.diff(a, b)  # a above b, where they differ in red
```

Strings that get **edited** from frame to frame are shown on their own, with no call needed: `s = s[:i] + s[i + 2:]`, `out += c`, `s = s.replace(...)`. Each change lights up: what was added glows, and what was removed appears struck out in red next to the name, with where it was (`@187`). A string that's replaced by a different one each time (like the loop's current line) isn't shown; the caption already has it.

When `viz.each` loops over lines (and nothing else takes the stage), they're shown as a listing, and `viz.text` / `viz.split` on the current line draw right on it. When a replay only has strings, they take the whole stage in big type, wrapped. Otherwise they sit in a band under the drawing. A string too long to fit shows a window around what's happening (the edit, the caret, the first highlight), with `…` on the sides.

### `viz.watch(var)`: a variable in a side panel

```python
all_distances = {}
viz.watch(all_distances)  # or viz.watch("all_distances"); call it once, before the loop
viz.watch(
    all_distances, sort="value"
)  # smallest values first ("key": by key, "-value": largest first)
viz.watch(seen, queue, rows=6)  # several at once, 6 rows each
```

The panel on the right shows the type, the size and the newest entries of each variable, at every frame. Entries added since the previous frame are in yellow. The same variable can be watched twice, as is and sorted. Where it goes depends on the pane: a column on the right in a wide window, a strip above the transport bar in a narrow but tall pane (like the VS Code Replays tab), hidden in a small one. `W` or the **Watch** button shows / hides it.

**Explore:** click a variable in the panel (or press `X`) to open it in full, at the current frame. Every entry is listed. Type to filter keys and values. Click **key** or **value** to sort (ascending, descending, then back to insertion order). Entries added in this frame are in yellow, and the list follows the scrubber while it plays. `Esc` closes it. Switching between Input and Example keeps it open on the same variable.

Up to 5,000 entries, every change is caught, including values changed in place. Bigger and growing: only new entries are added, cheaply. The explorer keeps at most 50,000 entries per variable (the first ones); for more, set `viz.EXPLORE_CAP = 200_000` at the top, at the cost of a bigger replay file.

### Colours

`yellow` (default), `green`, `red`, `blue`, `purple`, `olive`, `white`, `grey`, or `#hex`. `"green@0.4"`: 40% opaque. A **number** is mapped onto a colour scale across the whole replay. `white` is the text colour, so it's dark on the paper theme. The old names (`gold`, `teal`, `rose`, `sky`, `violet`, `moss`, `ivory`) still work.

`viz.col(...)` picks a colour for you:

```python
viz.path(
    f"square {tot}", corners, viz.col(tot)
)  # 1 colour per square, loops through the 6 on its own
viz.mark(p, viz.col("random"))  # a random one
viz.mark(
    p, viz.col(name)
)  # a str, a tuple...: always the same colour for the same value
viz.mark(p, viz.col(i, 0.4))  # with transparency
```

### `viz.scan(...)`: a window sliding over the grid (masks, kernels, convolutions)

```python
for x in viz.each(range(nb_cols), grid=lines[3:-3]):
    for y in range(nb_lines):
        viz.scan((x, y), kernels)               # the masks, centred on (x, y), with a frame
        ...
            if matches:
                viz.mark(kernel, at=(x, y))     # that mask stays, in yellow, where it matched
```

`kernels` can be one 2D mask or a list of them. Empty cells (`"\x00"`, `""`, `" "`, `"."`, `0`, `None`) are left out. Only some calls become frames, so a call per cell stays cheap. Colour of the window: `viz.scan(..., tone="red@0.4")`.

### `viz.sprite(a, b)`: a span on the printed screen's beam row

When your code prints pixel art (rows of `#` and `.`, like a CRT), the screen is drawn on its own as it's printed, with the beam in red. `sprite` adds a span of columns on the row the beam is on:

```python
for cycle, val in viz.each(enumerate(reg_vals)):
    viz.sprite(val - 1, val + 1)  # columns val-1 to val+1, on the beam's row
    print(pixel, end="")
```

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
| `X_values = [1, 1, 4, ...]` a list of numbers that keeps growing (`append`) | bars, index → value (a list rebuilt on every line doesn't count) |
| `seen = {(r, c), ...}` / `dist = {(r, c): 4}` | coloured cells (by value for numbers) |
| `points = [[x, y, z], ...]` (lists or tuples of 3 numbers) | a 3D cloud (drag to turn it); the point you loop over is lit in white |
| `viz.each(lines)` over lines that aren't a map | a listing, as big as fits and centred: the current line always in the middle, the done ones faded (when nothing else takes the stage) |
| a string edited from frame to frame (`s = s.replace(...)`, `out += c`) | shown in big type, each change lit up |
| a tree (`treelib.Tree`, or anything with `.nodes`, `.parent()`, `.root`) | drawn radially as it grows; the node a variable points at (`current_node`) lights up, with the path to it from the root in yellow |
| printed pixel art (rows of `#` / `.`, any prefix ignored) | drawn as a screen while it prints, with the beam; earlier bars step aside |
| the last `print(...)` | the answer, shown at the end (if the output ends on pixel art: the last printed line with a digit in it) |

Ignored: single-letter names, values that never change, numbers that zigzag constantly (positions, indices), and numbers that are always the loop index plus a constant (`idxx = x + 3`).

### When it guesses wrong

```python
for x in viz.each(rows, grid=False):              # it's not a map
for x in viz.each(rows, grid=lines[3:-3]):        # draw this grid (e.g. without your padding)
for x in viz.each(rows, track="tot"):             # only these variables (or ["tot", "res"])
viz.answer(tot)                                   # the answer isn't the last print
viz.title("Guard Gallivant")                      # name the replay (default: "Day N")
```

`AOCVIZ=0` turns everything off: `each`, `sorted` and `finditer` then return your data unchanged.