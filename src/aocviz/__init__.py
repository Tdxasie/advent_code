#!/usr/bin/env python3
"""
aocviz — turn your own Advent of Code solutions into polished visual replays.

    from aocviz import Viz

    viz = Viz(day=6, part=1, title="Guard Patrol")
    viz.grid(lines)                       # the puzzle map, drawn once
    for step in ...:
        viz.cell(pos, "seen")             # mark what your code touches
        viz.path("guard", trail)          # draw a moving line
        viz.metric("visited", len(seen))  # live sparkline
        viz.frame()                       # one frame of the replay
    print(viz.answer(len(seen)))          # answer is shown at the end

    $ aoc viz                             # builds viz/<year>/index.html and opens it

Recording is ~free to leave in: set AOCVIZ=0 and every call becomes a no-op.
Traces are plain JSON (see README), so any language can emit them.
"""
from __future__ import annotations

import atexit
import json
import linecache
import math
import os
import pathlib
import re
import sys
import webbrowser

__all__ = ["Viz", "viz"]
__version__ = "1.0"

_ENV_ON = os.environ.get("AOCVIZ", "1").strip().lower() not in ("0", "false", "off", "no")
_HERE = pathlib.Path(__file__).resolve().parent
_DATA_SLOT = '<script id="aocviz-data" type="application/json">[]</script>'


def _num(v):
    """Compact JSON-friendly number."""
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not math.isfinite(f):
        return None
    return int(f) if f.is_integer() else round(f, 5)


def _id(v):
    """Node / point identifiers must survive JSON: str or int."""
    if isinstance(v, str) or (isinstance(v, int) and not isinstance(v, bool)):
        return v
    if isinstance(v, tuple):
        return ",".join(map(str, v))
    if isinstance(v, complex):
        return f"{_num(v.real)},{_num(v.imag)}"
    return str(v)


def _tone(t):
    if t is None or isinstance(t, str):
        return t
    return _num(t)  # numeric tones are auto-normalised across the whole trace



class _Tee:
    """Passes stdout through untouched, remembering the last non-empty line
    printed (used as the answer when viz.answer() was never called)."""

    def __init__(self, stream):
        self._s, self._cur, self.last = stream, "", None

    def write(self, text):
        self._cur += text
        if "\n" in self._cur:
            *done, self._cur = self._cur.split("\n")
            for line in reversed(done):
                if line.strip():
                    self.last = line.strip()
                    break
            self._cur = self._cur[-4096:]
        return self._s.write(text)

    def __getattr__(self, name):
        return getattr(self._s, name)


_TEE = None
if _ENV_ON and not isinstance(sys.stdout, _Tee):
    _TEE = sys.stdout = _Tee(sys.stdout)


def _source_line(frame):
    """The line of code that called us, used as the step title."""
    return linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_bar_dict(v):
    """A dict of number/str -> number, small enough to draw as bars."""
    if not isinstance(v, dict) or not 0 < len(v) <= 5000:
        return False
    for i, (k, val) in enumerate(v.items()):
        if i == 12:
            break
        if not (_is_num(k) or isinstance(k, str)) or not _is_num(val):
            return False
    return True


_COLL_TONES = ["teal", "gold", "rose", "violet", "sky", "moss"]


def _is_coord(k):
    return isinstance(k, complex) or (
        isinstance(k, tuple) and len(k) == 2 and all(isinstance(c, int) and not isinstance(c, bool) for c in k))


def _is_coord_coll(v):
    """A set (or dict keyed by) grid positions: visited, walls, distances..."""
    if not isinstance(v, (set, frozenset, dict)) or not 0 < len(v) <= 20000:
        return False
    for i, k in enumerate(v):
        if i == 12:
            break
        if not _is_coord(k):
            return False
    return True


def _loop_header(frame):
    """For a call inside a loop body, the `while ...:` / `for ...:` line around it."""
    file, line = frame.f_code.co_filename, frame.f_lineno
    here = linecache.getline(file, line)
    indent = len(here) - len(here.lstrip())
    for n in range(line - 1, max(0, line - 200), -1):
        text = linecache.getline(file, n)
        stripped = text.strip()
        if stripped and len(text) - len(text.lstrip()) < indent:
            if stripped.startswith(("while ", "for ")):
                return n, stripped
            indent = len(text) - len(text.lstrip())
    return line, here.strip()


def _looks_like_map(rows):
    """Heuristic: >= 5 rows, >= 5 columns, rows (mostly) the same width, not absurdly thin."""
    if len(rows) < 5:
        return False
    widths = [len(r) for r in rows]
    w = max(widths)
    same = sum(1 for x in widths if x == w)
    return w >= 5 and same >= 0.9 * len(rows) and 1 / 8 <= len(rows) / w <= 8


def _find_rows(f_locals):
    """The input as a list of strings: `lines` first, else any list of str."""
    cand = f_locals.get("lines")
    if isinstance(cand, list) and cand and all(isinstance(r, str) for r in cand[:50]):
        return cand
    for name, v in f_locals.items():
        if isinstance(v, list) and len(v) >= 5 and all(isinstance(r, str) for r in v[:50]):
            return v
    return None


class Viz:
    """Records a replay of one solution run.

    Coordinates: (x, y) tuples with x = column, y = row (y grows downward),
    complex numbers (x + y*1j), or (row, col) tuples if you pass rc=True.
    3-tuples (x, y, z) switch the scene to a rotatable 3D view.

    Tones (colours): "a".."f", "gold", "teal", "rose", "violet", "sky", "moss",
    "ivory", "mute", semantic names ("seen", "frontier", "path", "start",
    "end", "good", "bad", ...), "#rrggbb", any of those with "@0.4" opacity,
    or a NUMBER — numbers are mapped onto a colour ramp, normalised over the
    whole trace (perfect for distances, costs, heights).
    """

    def __init__(self, day=None, part=None, title=None, *, year=None, every=1,
                 max_frames=2500, rc=False, space=None, out=None, enabled=None):
        self.on = _ENV_ON if enabled is None else bool(enabled)
        day = day or os.environ.get("AOC_DAY", 0)
        part = part or os.environ.get("AOC_PART", 1)
        year = year or os.environ.get("AOC_YEAR")
        self.rc = rc
        self.meta = {"v": 1, "day": int(day), "part": int(part or 1)}
        if title:
            self.meta["title"] = str(title)
        if year:
            self.meta["year"] = year
        if space:
            self.meta["space"] = space
        if os.environ.get("AOC_INPUT") == "example":  # set by `aoc run -e`
            self.meta["input"] = "example"
        self.out = pathlib.Path(out or os.environ.get("AOCVIZ_DIR", "viz"))
        self._frames, self._ops = [], []
        self._every, self._max, self._tick = max(1, int(every)), max(4, int(max_frames)), 0
        self._dim, self._cells, self._dirty = 2, False, False
        self._auto, self._watch, self._prev = set(), None, None
        self._bars_ref, self._bars_prev, self._sort_hl = None, None, None
        self._colls, self._text = {}, None
        self._ticks, self._tick_loops = 0, set()
        if self.on:
            atexit.register(self._atexit)

    # ------------------------------------------------------------ internals
    def _op(self, *op):
        self._ops.append(list(op))
        self._dirty = True
        return self

    def _pt(self, p):
        if isinstance(p, complex):
            q = [_num(p.real), _num(p.imag)]
        else:
            q = [_num(v) for v in p][:3]
            if self.rc and len(q) >= 2:
                q[0], q[1] = q[1], q[0]
        if len(q) == 3:
            self._dim = 3
        return q

    def _flat(self, points, dims=None):
        out = []
        for p in points:
            q = self._pt(p)
            out.extend(q[:dims] if dims else q)
        return out

    @staticmethod
    def _squash(ops):
        """Drop ops made redundant by a later op of the same kind/id."""
        last, keep = {}, []
        for i, op in enumerate(ops):
            k = op[0]
            if k in ("p", "P"):
                last[("p", op[1])] = i
            elif k in ("t", "s"):
                last[(k, op[1] if k == "s" else 0)] = i
        for i, op in enumerate(ops):
            k = op[0]
            key = ("p", op[1]) if k in ("p", "P") else (k, op[1] if k == "s" else 0) if k in ("t", "s") else None
            if key is None or last[key] == i:
                keep.append(op)
        return keep

    def _compact(self):
        f = self._frames
        self._frames = [self._squash(f[i] + f[i + 1]) if i + 1 < len(f) else f[i]
                        for i in range(0, len(f), 2)]
        self._every *= 2

    # ------------------------------------------------------------- scene setup
    def grid(self, data, palette=None):
        """The static map. `data`: str, list of str, list of lists, or {pos: char}.

        palette maps characters to how they're drawn: "wall", "floor", "glyph",
        "heat" (digits), "none", or any tone. Defaults: '#' wall, '.' floor,
        digits heat, ' ' none, everything else a glyph.
        """
        if not self.on:
            return self
        origin = [0, 0]
        if isinstance(data, str):
            rows = data.rstrip("\n").split("\n")
        elif isinstance(data, dict):
            pts = {tuple(self._pt(k)[:2]): v for k, v in data.items()}
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            x0, y0 = min(xs), min(ys)
            w, h = max(xs) - x0 + 1, max(ys) - y0 + 1
            buf = [[" "] * w for _ in range(h)]
            for (x, y), ch in pts.items():
                buf[y - y0][x - x0] = str(ch)[:1] or " "
            rows, origin = ["".join(r) for r in buf], [x0, y0]
        else:
            rows = [r if isinstance(r, str) else "".join((str(c) + " ")[0] for c in r) for r in data]
        self.meta["grid"] = {"rows": rows, "origin": origin}
        if palette:
            self.meta["grid"]["palette"] = dict(palette)
        self._dirty = True
        return self

    def graph(self, edges, nodes=None, pos=None):
        """A static graph (auto-laid-out unless pos={id: (x, y)} is given)."""
        if not self.on:
            return self
        g = {"edges": [[_id(a), _id(b)] for a, b, *_ in edges]}
        if nodes is not None:
            g["nodes"] = [_id(n) for n in nodes]
        if pos:
            g["pos"] = {str(_id(k)): self._pt(v)[:2] for k, v in pos.items()}
        self.meta["graph"] = g
        self._dirty = True
        return self

    # ------------------------------------------------------------------ marks
    def cell(self, p, tone="a"):
        """Colour one grid cell (tone=None clears it)."""
        if not self.on:
            return self
        self._cells = True
        return self._op("c", _tone(tone), self._pt(p)[:2])

    def cells(self, points, tone="a"):
        """Colour many cells at once — much cheaper than a loop of cell()."""
        if not self.on:
            return self
        flat = self._flat(points, 2)
        if flat:
            self._cells = True
            self._op("c", _tone(tone), flat)
        return self

    def clear(self, points=None):
        """Clear some cells, or all cell marks when called with no argument."""
        if not self.on:
            return self
        return self._op("C") if points is None else self._op("c", None, self._flat(points, 2))

    def set(self, p, ch):
        """Change a character of the base grid (doors opening, boxes moving, ...)."""
        if not self.on:
            return self
        x, y = self._pt(p)[:2]
        return self._op("g", x, y, str(ch)[:1] or " ")

    def path(self, name, points, tone="path", *, append=False, head=True):
        """A polyline, replaced each time you call it with the same name.
        append=True adds points to its end instead (much smaller traces for
        long, growing trails). points=None removes it. In a graph scene,
        points are node ids."""
        if not self.on:
            return self
        if points is None:
            return self._op("P", _id(name))
        if "graph" in self.meta or self.meta.get("space") == "graph":
            coords = [_id(n) for n in points]
        else:
            coords = self._flat(points)
        op = ["pa" if append else "p", _id(name), _tone(tone), coords]
        if not head:  # plain line, no glowing dot at its end (scenery: rings, borders...)
            op.append(0)
        return self._op(*op)

    def point(self, name, pos=None, tone="a", label=None):
        """A dot (robot, particle, node...). Re-call with the same name to move it.
        In a graph scene pos can be omitted. tone=None removes it."""
        if not self.on:
            return self
        if tone is None:
            return self._op("N", _id(name))
        return self._op("n", _id(name), _tone(tone),
                        None if pos is None else self._pt(pos),
                        None if label is None else str(label))

    def points(self, items, tone="a"):
        """Many dots: a {name: pos} dict, or a list of positions (named by index)."""
        if not self.on:
            return self
        it = items.items() if isinstance(items, dict) else enumerate(items)
        for k, p in it:
            self.point(k, p, tone)
        return self

    def node(self, name, tone="a", label=None):
        """Highlight a graph node."""
        return self.point(name, None, tone, label)

    def edge(self, a, b, tone="a"):
        """Highlight an edge between two nodes/points (tone=None un-highlights)."""
        if not self.on:
            return self
        return self._op("e", _id(a), _id(b), _tone(tone))

    # --------------------------------------------------------------- narration
    def caption(self, text):
        if not self.on:
            return self
        return self._op("t", str(text))

    def metric(self, name, value):
        """A number tracked over time: shown live with a sparkline."""
        if not self.on:
            return self
        return self._op("s", str(name), _num(value))

    def frame(self, caption=None):
        """Close the current frame. Sampling/compaction keeps files small:
        every=N records 1 frame in N; past max_frames, frames merge pairwise."""
        if not self.on:
            return self
        if caption is not None:
            self.caption(caption)
        self._tick += 1
        if self._tick % self._every:
            return self
        self._frames.append(self._ops)
        self._ops = []
        if len(self._frames) > self._max:
            self._compact()
        return self

    def answer(self, value):
        """Record the answer (revealed on the last frame) and return it unchanged."""
        if self.on:
            self.meta["answer"] = str(value)
            self._dirty = True
        return value

    # ------------------------------------------------------------ simple API
    def title(self, text):
        """Name the replay (defaults to "Day N")."""
        if self.on:
            self.meta["title"] = str(text)
        return self

    def mark(self, where, tone="gold"):
        """Highlight one cell or many: (row, col), complex, or a list/set of them."""
        if not self.on:
            return self
        many = isinstance(where, (list, set, frozenset)) or (
            isinstance(where, tuple) and where and isinstance(where[0], (tuple, list, complex)))
        return self.cells(where, tone) if many else self.cell(where, tone)

    def step(self, title):
        """Start a new step of the replay by hand (each() and sorted() do it for you)."""
        if self.on:
            self._op("k", str(title))
        return self

    def tick(self):
        """For loops each() can't wrap (`while queue:`): call it once per iteration.
        Same automatic snapshot as each(); the step is named after the loop line."""
        if not self.on:
            return self
        frame = sys._getframe(1)
        where, header = _loop_header(frame)
        if (frame.f_code.co_filename, where) not in self._tick_loops:
            self._tick_loops.add((frame.f_code.co_filename, where))
            self._op("k", header)
            self._setup_grid(frame.f_locals, None, None)
            self._loop_hl = None
        self._ticks += 1
        if self._ticks % self._every == 0:  # gets sparser as the replay grows
            self._snapshot(frame.f_locals, self._ticks - 1, None, None)
        return self

    def trail(self, pos, name="trail", tone="gold"):
        """Extend a moving trail by one position (guard, robot, cursor...).
        The head glows; several trails can coexist with different names."""
        if not self.on:
            return self
        return self.path(name, [pos], tone, append=True)

    def finditer(self, pattern, text, flags=0):
        """Drop-in for re.finditer / regex.finditer(text). Same matches; the text
        is shown (wrapped) and every match lights up, one per frame."""
        rx = pattern if hasattr(pattern, "finditer") else re.compile(pattern, flags)
        matches = list(rx.finditer(text))
        if not self.on:
            return iter(matches)
        self._op("k", _source_line(sys._getframe(1)))
        pos = self._text_positions(text)
        every = max(1, -(-len(matches) // self._max))
        for n, m in enumerate(matches):
            if pos is not None:
                self.cells([pos[i] for i in range(m.start(), m.end()) if pos[i] is not None], "gold")
            self.metric("matches", n + 1)
            if n % every == 0 or n == len(matches) - 1:
                self.frame(f"Match {n + 1} / {len(matches)} · {m.group(0)[:60]}")
        return iter(matches)

    def _text_positions(self, text):
        """Show `text` as a grid (long lines wrapped) and map each index to its cell."""
        if self._text is not None and self._text[0] == text:
            return self._text[1]
        if "grid" in self.meta:
            return None  # a map is already shown, nowhere to put the text
        lines = text.split("\n")
        width = max(len(l) for l in lines)
        if width > 140:  # long lines: wrap so the text block is roughly 16:10
            width = max(80, min(220, int((len(text) * 1.6) ** 0.5)))
        rows, pos = [], []
        for li, line in enumerate(lines):
            chunks = [line[j:j + width] for j in range(0, len(line), width)] or [""]
            for ci, chunk in enumerate(chunks):
                r = len(rows)
                rows.append(chunk)
                pos.extend((r, c) if self.rc else (c, r) for c in range(len(chunk)))
            if li < len(lines) - 1:
                pos.append(None)  # the newline itself
        self.grid(rows, palette={ch: "glyph" for ch in set(text) if not ch.isspace()})
        self._text = (text, pos)
        return pos

    def each(self, iterable, *, grid=None, track=None):
        """Wrap your main loop: `for line in viz.each(lines):`.

        After each iteration it records a frame with:
          - the input drawn as a map, if it looks like one, with the current row
            highlighted and any change to it (lines[i] = ...) shown live;
          - your numeric variables (tot, res, ...) and container sizes as metrics;
          - the current item as the caption.
        At most ~max_frames snapshots are taken, whatever the input size.

        Corrections when a guess is wrong:
          grid=False      don't draw the input as a map
          grid=rows       draw these rows instead (list of str)
          track="tot"     only these variables (a name or a list of names)
        """
        if not self.on:
            return iterable  # zero overhead when recording is off
        self._op("k", _source_line(sys._getframe(1)))  # each wrapped loop = one step
        return self._each(iterable, grid, [track] if isinstance(track, str) else track)

    def _each(self, iterable, grid, track):
        try:
            n = len(iterable)
        except TypeError:
            n = None
        step = max(1, -(-n // self._max)) if n else 1
        # looping over things already shown as bars (e.g. the top 3): light them up for good
        spot = isinstance(iterable, (list, tuple)) and bool(iterable) and all(
            self._bar_key(x) is not None for x in iterable[:5000])
        self._loop_hl = None
        i, item, started = -1, None, False
        for i, item in enumerate(iterable):
            yield item
            # we are resumed here once the loop body for `item` has run
            if i % step == 0 or (n and i == n - 1):
                frame = sys._getframe(1)
                if not started:
                    self._setup_grid(frame.f_locals, grid, n)
                    started = True
                self._snapshot(frame.f_locals, i, item, track, spot)
        if started and i >= 0 and i % step and not (n and i == n - 1):
            self._snapshot(sys._getframe(1).f_locals, i, item, track, spot)
        if getattr(self, "_cursor", False):  # nor does the row cursor
            self.path("cursor", None)
            self._cursor = False
        if self._loop_hl is not None:  # the moving highlight doesn't outlive its loop
            self._op("bh", None, [self._loop_hl])
            self._loop_hl = None

    def _setup_grid(self, f_locals, grid, n):
        self._cursor = False
        if grid is False or "grid" in self.meta:
            return
        rows = grid if isinstance(grid, list) else _find_rows(f_locals)
        if rows is None or not (grid is not None or _looks_like_map(rows)):
            return
        self.grid(list(rows))
        self._watch, self._prev = rows, list(rows)
        self._width = max(len(r) for r in rows)
        self._cursor = n == len(rows)

    def _snapshot(self, f_locals, i, item, track, spot=False):
        rows = self._watch
        if rows is not None:  # live changes to the map
            prev = self._prev
            for r in range(min(len(rows), len(prev))):
                new, old = rows[r], prev[r]
                if new is old or new == old:
                    continue
                for c in range(max(len(new), len(old))):
                    ch = new[c] if c < len(new) else " "
                    if c >= len(old) or old[c] != ch:
                        self.set((r, c) if self.rc else (c, r), ch)
            self._prev = list(rows)
            if self._cursor:
                ends = [(i, 0), (i, self._width - 1)] if self.rc else [(0, i), (self._width - 1, i)]
                self.path("cursor", ends, "ivory@0.45")
        for name, v in list(f_locals.items()):
            if track:
                if name not in track:
                    continue
            elif name.startswith("_") or len(name) == 1 or v is item or v is rows:
                continue  # single letters are almost always loop variables
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                key, val = name, v
            elif isinstance(v, (list, dict, set, frozenset, tuple)) or type(v).__name__ == "deque":
                key, val = f"len({name})", len(v)
            else:
                continue
            self._auto.add(key)
            self.metric(key, val)
        self._update_bars(f_locals, track)
        self._update_cells(f_locals, track)
        bar = self._bar_key(item)
        if spot and bar is not None:
            self._op("bh", "gold", [bar])
        elif bar != self._loop_hl:  # the bar the current item touches
            if self._loop_hl is not None:
                self._op("bh", None, [self._loop_hl])
            if bar is not None:
                self._op("bh", "ivory", [bar])
            self._loop_hl = bar
        if getattr(self, "_cursor", False):
            caption = f"Row {i + 1} of {len(rows)}"
        elif isinstance(item, str):
            caption = f"Line {i + 1} · {item[:60]}"
        elif item is None:
            caption = f"Iteration {i + 1}"
        else:
            caption = f"Step {i + 1} · {repr(item)[:60]}"
        if any(op[0] == "t" for op in self._ops):
            self.frame()  # your viz.caption(...) from this iteration wins over the automatic one
        else:
            self.frame(caption)

    def _update_cells(self, f_locals, track):
        """Sets / dicts of positions become coloured cells, one colour per variable.
        A dict with numeric values is coloured by value (e.g. distances)."""
        for name, v in f_locals.items():
            if (track and name not in track) or name.startswith("_") or not _is_coord_coll(v):
                continue
            entry = self._colls.get(name)
            if entry is None:
                entry = self._colls[name] = [_COLL_TONES[len(self._colls) % len(_COLL_TONES)], {}]
            tone, prev = entry
            numeric = isinstance(v, dict) and all(_is_num(x) for _, x in zip(range(12), v.values()))
            now = {k: (v[k] if numeric else tone) for k in v} if isinstance(v, dict) else dict.fromkeys(v, tone)
            groups = {}
            for k, t in now.items():
                if prev.get(k) != t:
                    groups.setdefault(t, []).append(k)
            for t, ks in groups.items():
                self.cells(ks, _num(t) if numeric else t)
            gone = [k for k in prev if k not in now]
            if gone:
                self.clear(gone)
            entry[1] = now

    def _update_bars(self, f_locals, track):
        """Draw the counting dict (number -> number) as bars, writing only what changed."""
        cand = None
        for name, v in f_locals.items():
            if track and name not in track:
                continue
            if v is self._bars_ref and _is_bar_dict(v):
                cand = v
                break
            if _is_bar_dict(v) and (cand is None or len(v) > len(cand)):
                cand = v
        if cand is None:
            return
        prev = self._bars_prev if cand is self._bars_ref and self._bars_prev is not None else {}
        for k, val in cand.items():
            if prev.get(k, None) != val:
                self._op("b", _id(k), _num(val))
        for k in prev.keys() - cand.keys():
            self._op("b", _id(k), None)
        self._bars_ref, self._bars_prev = cand, dict(cand)

    def _bar_key(self, item):
        """Which bar an item refers to: a key of the bars, or a (key, value) pair."""
        bars = self._bars_prev
        if not bars:
            return None
        try:
            if item in bars:
                return _id(item)
            if isinstance(item, tuple) and item and item[0] in bars:
                return _id(item[0])
        except TypeError:  # unhashable
            pass
        return None

    def sorted(self, iterable, key=None, reverse=False):
        """Drop-in for sorted(). Same result; if the items are the bars on screen
        (keys, or (key, value) pairs), the sort becomes a step of the replay."""
        items = list(iterable)
        result = sorted(items, key=key, reverse=reverse)
        if not self.on:
            return result
        bars = [self._bar_key(it) for it in items]
        if not items or any(b is None for b in bars):
            return result
        self._op("k", _source_line(sys._getframe(1)))
        # Python's sort is stable, so any stable sort gives the same order:
        # replay a bottom-up merge sort, one frame every few placements.
        vals = [key(it) if key else it for it in items]
        n, order = len(items), list(range(len(items)))
        total = n * max(1, (n - 1).bit_length())
        every, done, width = max(1, total // 160), 0, 1

        def keep_left(i, j):  # does the left element stay first?
            return not (vals[j] > vals[i]) if reverse else not (vals[j] < vals[i])

        while width < n:
            for lo in range(0, n, 2 * width):
                mid, hi = min(lo + width, n), min(lo + 2 * width, n)
                left, right, merged, a, b = order[lo:mid], order[mid:hi], [], 0, 0
                while a < len(left) or b < len(right):
                    if b >= len(right) or (a < len(left) and keep_left(left[a], right[b])):
                        merged.append(left[a]); a += 1
                    else:
                        merged.append(right[b]); b += 1
                    done += 1
                    if done % every == 0:
                        now = order[:lo] + merged + left[a:] + right[b:] + order[hi:]
                        self._sort_frame([bars[i] for i in now], bars[merged[-1]], done, total)
                order[lo:hi] = merged
            width *= 2
        self._sort_frame([bars[i] for i in order], None, total, total)
        return result

    def _sort_frame(self, order, placed, done, total):
        if self._sort_hl is not None:
            self._op("bh", None, [self._sort_hl])
        if placed is not None:
            self._op("bh", "ivory", [placed])
        self._sort_hl = placed
        self._op("bo", order)
        self.frame("Sorted" if placed is None else f"Sorting · {min(done, total)} / {total}")

    def _prune_metrics(self, frames):
        """Auto metrics: drop the constant ones, keep the 4 that vary most."""
        if not self._auto:
            return frames
        seq = {}
        for ops in frames:
            for op in ops:
                if op[0] == "s" and op[1] in self._auto:
                    seq.setdefault(op[1], []).append(op[2])

        def useful(k, v):
            if len(set(v)) < 2:
                return False  # constant
            if k.startswith("len("):  # sizes: only collections that keep growing
                return all(b >= a for a, b in zip(v, v[1:]))
            # numbers that zig-zag all the time are positions/indices, not results
            d = [b - a for a, b in zip(v, v[1:]) if b != a]
            flips = sum(1 for x, y in zip(d, d[1:]) if (x > 0) != (y > 0))
            return flips <= 0.3 * max(1, len(d) - 1)

        keep = sorted((k for k, v in seq.items() if useful(k, v)), key=lambda k: -len(set(seq[k])))[:4]
        drop = self._auto - set(keep)
        return [[op for op in ops if not (op[0] == "s" and op[1] in drop)] for ops in frames]

    # ------------------------------------------------------------------ output
    def save(self, path=None):
        if not self.on:
            return None
        frames = self._prune_metrics(self._frames + ([self._ops] if self._ops else []))
        doc = dict(self.meta)
        if "answer" not in doc and _TEE is not None and _TEE.last:
            doc["answer"] = _TEE.last[:40]
        if "space" not in doc:
            doc["space"] = ("graph" if "graph" in doc else
                            "grid" if ("grid" in doc or self._cells) else "plane")
        if self._dim == 3:
            doc["dim"] = 3
        doc["frames"] = frames
        suffix = "-ex" if doc.get("input") == "example" else ""
        path = pathlib.Path(path) if path else self.out / f"day{doc['day']:02d}-{doc['part']}{suffix}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        self._dirty = False
        print(f"aocviz: {path} ({len(frames)} frames)", file=sys.stderr)
        return path

    def _atexit(self):
        if self._dirty and (self._frames or self._ops):
            try:
                self.save()
            except Exception as e:  # never break the user's run
                print(f"aocviz: could not save trace: {e}", file=sys.stderr)



# The ready-made instance: `from aocviz import viz`. Tuples are (row, col),
# like lines[row][col]. Year/day/part come from `aoc run`.
viz = Viz(rc=True)

# ---------------------------------------------------------------------- CLI
def build(directory="viz", out=None, focus=None):
    d = pathlib.Path(directory)
    traces = []
    for f in sorted(d.glob("*.json")):
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(t, dict) and t.get("v") == 1:
            traces.append(t)
    viewer = (_HERE / "viewer.html").read_text(encoding="utf-8")
    if _DATA_SLOT not in viewer:
        sys.exit("aocviz: viewer.html is missing its data slot")
    blob = json.dumps(traces, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    html = viewer.replace(_DATA_SLOT, _DATA_SLOT.replace("[]", blob), 1)
    if focus:  # which replay to show first, e.g. "d5p1" (beats the #hash kept across reloads)
        html = html.replace("<head>", f"<head><script>window.AOCVIZ_FOCUS={json.dumps(focus)};</script>", 1)
    out = pathlib.Path(out) if out else d / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"aocviz: {out} ({len(traces)} trace{'s' * (len(traces) != 1)})", file=sys.stderr)
    return out


def _demo(directory="viz-demo"):
    """Four classic, non-AoC algorithms — just to see every scene type."""
    import heapq
    import random
    from collections import deque

    rnd = random.Random(7)

    # 1 — maze + BFS heat map + path
    W, H = 71, 41
    g = [["#"] * W for _ in range(H)]
    stack, g[1][1] = [(1, 1)], "."
    while stack:
        x, y = stack[-1]
        nb = [(x + dx, y + dy, dx, dy) for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2))
              if 0 < x + dx < W - 1 and 0 < y + dy < H - 1 and g[y + dy][x + dx] == "#"]
        if not nb:
            stack.pop()
            continue
        nx, ny, dx, dy = rnd.choice(nb)
        g[y + dy // 2][x + dx // 2] = g[ny][nx] = "."
        stack.append((nx, ny))
    for _ in range(90):  # a few loops make the heat map prettier
        x, y = rnd.randrange(1, W - 1), rnd.randrange(1, H - 1)
        if g[y][x] == "#" and ((g[y][x - 1] == g[y][x + 1] == ".") or (g[y - 1][x] == g[y + 1][x] == ".")):
            g[y][x] = "."
    start, goal = (1, 1), (W - 2, H - 2)
    v = Viz(1, 1, "The Labyrinth", year="Demo", out=directory)
    v.grid(["".join(r) for r in g])
    v.cell(start, "start").cell(goal, "end")
    dist, prev, q, layer = {start: 0}, {}, deque([start]), [start]
    while layer:
        nxt = []
        for x, y in layer:
            for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if g[p[1]][p[0]] == "." and p not in dist:
                    dist[p], prev[p] = dist[(x, y)] + 1, (x, y)
                    nxt.append(p)
        if nxt:
            v.cells(nxt, dist[nxt[0]])
        v.metric("frontier", len(nxt)).metric("explored", len(dist))
        v.frame(f"Breadth-first flood, ring {dist[layer[0]]}")
        layer = nxt
    route, p = [goal], goal
    while p != start:
        p = prev[p]
        route.append(p)
    route.reverse()
    for i in range(2, len(route) + 1, 3):
        v.path("route", route[:i], "ivory").frame("Walking back the shortest route")
    v.path("route", route, "ivory").frame("Shortest route found")
    v.answer(len(route) - 1)
    v.save()

    # 2 — Game of Life on a dotted board
    W, H = 80, 48
    v = Viz(2, 1, "Conway's Garden", year="Demo", out=directory)
    v.grid(["." * W] * H)
    alive = {(x, y) for x in range(W) for y in range(H) if rnd.random() < 0.28}
    v.cells(alive, "ivory").metric("population", len(alive)).frame("Generation 0")
    for gen in range(1, 160):
        cnt = {}
        for x, y in alive:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if dx or dy:
                        k = ((x + dx) % W, (y + dy) % H)
                        cnt[k] = cnt.get(k, 0) + 1
        new = {p for p, c in cnt.items() if c == 3 or (c == 2 and p in alive)}
        v.clear(alive - new).cells(new - alive, "gold").cells(new & alive, "ivory")
        alive = new
        v.metric("population", len(alive)).frame(f"Generation {gen}")
    v.answer(len(alive))
    v.save()

    # 3 — Dijkstra on an auto-laid-out graph
    names = sorted({"".join(rnd.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(3)) for _ in range(70)})
    edges = {}
    for i, a in enumerate(names):
        for b in rnd.sample(names[max(0, i - 6):i + 7], 3):
            if a != b:
                edges[tuple(sorted((a, b)))] = rnd.randint(1, 9)
    adj = {n: [] for n in names}
    for (a, b), w in edges.items():
        adj[a].append((b, w))
        adj[b].append((a, w))
    v = Viz(3, 1, "Shortest Roads", year="Demo", out=directory)
    v.graph(edges.keys(), nodes=names)
    src = names[0]
    best, prev, pq, done = {src: 0}, {}, [(0, src)], set()
    v.node(src, "start", src)
    while pq:
        d, u = heapq.heappop(pq)
        if u in done:
            continue
        done.add(u)
        v.node(u, d, u if u == src else None)
        for nb, w in adj[u]:
            if nb not in done and d + w < best.get(nb, 1 << 30):
                best[nb], prev[nb] = d + w, u
                heapq.heappush(pq, (d + w, nb))
                v.edge(u, nb, "teal@0.5")
        v.metric("settled", len(done)).metric("distance", d).frame(f"Settled {u} at distance {d}")
    far = max(best, key=best.get)
    chain = [far]
    while chain[-1] != src:
        chain.append(prev[chain[-1]])
    v.path("best", chain[::-1], "ivory").node(far, "end", far)
    v.frame(f"Farthest node: {far}")
    v.answer(best[far])
    v.save()

    # 4 — greedy tour through a 3D point cloud
    centers = [(rnd.uniform(-60, 60), rnd.uniform(-60, 60), rnd.uniform(-60, 60)) for _ in range(5)]
    pts = []
    for ci, (cx, cy, cz) in enumerate(centers):
        for _ in range(45):
            pts.append(((cx + rnd.gauss(0, 12), cy + rnd.gauss(0, 12), cz + rnd.gauss(0, 12)), "abcde"[ci]))
    v = Viz(4, 1, "Constellation Tour", year="Demo", out=directory)
    for i, (p, t) in enumerate(pts):
        v.point(i, p, t + "@0.85")
    v.frame("Five clusters drift in space")
    left, cur, tour, total = set(range(1, len(pts))), 0, [pts[0][0]], 0.0
    v.path("tour", tour, "ivory")
    while left:
        nxt = min(left, key=lambda j: math.dist(pts[cur][0], pts[j][0]))
        total += math.dist(pts[cur][0], pts[nxt][0])
        left.discard(nxt)
        cur = nxt
        tour.append(pts[cur][0])
        v.path("tour", [pts[cur][0]], "ivory", append=True).metric("tour length", total).frame("Greedy nearest-neighbour tour")
    v.answer(round(total))
    v.save()
    return directory


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="aocviz", description="Build and open Advent of Code replays.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, hlp in (("build", "write DIR/index.html with every trace embedded"),
                      ("open", "build, then open it in your browser")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("dir", nargs="?", default=os.environ.get("AOCVIZ_DIR", "viz"))
    sub.add_parser("demo", help="generate demo traces (no puzzles) and open them")
    a = ap.parse_args(argv)
    if a.cmd == "demo":
        out = build(_demo())
    else:
        out = build(a.dir)
    if a.cmd in ("open", "demo"):
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()
