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
import heapq
import itertools
import pathlib
import random
import re
import sys
import webbrowser
import zlib
from collections import deque

__all__ = ["Viz", "viz"]
__version__ = "1.0"

_ENV_ON = os.environ.get("AOCVIZ", "1").strip().lower() not in (
    "0",
    "false",
    "off",
    "no",
)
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
    if isinstance(v, (tuple, list)):  # [x, y, z] and (x, y, z) are the same point
        return ",".join(map(str, v))
    if isinstance(v, complex):
        return f"{_num(v.real)},{_num(v.imag)}"
    return str(v)


# simple names -> the palette's own names (the old ones still work)
_COLOURS = {
    "yellow": "gold",
    "green": "teal",
    "red": "rose",
    "purple": "violet",
    "blue": "sky",
    "olive": "moss",
    "white": "ivory",
    "grey": "mute",
    "gray": "mute",
}


def _tone(t):
    if isinstance(t, str):
        name, at, alpha = t.partition("@")
        return _COLOURS.get(name, name) + at + alpha
    if t is None:
        return t
    return _num(t)  # numeric tones are auto-normalised across the whole trace


_ART = re.compile(
    r"[#.█▓░ ]{8,}$"
)  # a printed row of pixels: "#..##.#" (any prefix is ignored)


_ART_PART = re.compile(
    r"[#.\u2588\u2593\u2591 ]+$"
)  # the row being printed, once a block has started


def _art_row(line):
    m = _ART.search(line.rstrip())
    if not m or not ("#" in m.group() or "█" in m.group() or len(m.group()) >= 20):
        return None
    return m.group()


class _Tee:
    """Passes stdout through untouched, remembering the last non-empty line
    printed (used as the answer when viz.answer() was never called), and the
    pixel art being printed, if any (rows of '#' and '.', like a CRT screen)."""

    def __init__(self, stream):
        self._s, self._cur, self.last = stream, "", None
        self.text = None  # last line that isn't pixel art
        self.art = []  # finished rows of the pixel block being printed
        self.art_on = False  # is the output currently inside that block?
        self.art_gen = 0  # bumped when a new block starts

    def write(self, text):
        self._cur += text
        if "\n" in self._cur:
            *done, self._cur = self._cur.split("\n")
            for line in done:
                if not line.strip():
                    continue
                self.last = line.strip()
                row = _art_row(line)
                if row is None:
                    if any(
                        ch.isdigit() for ch in line
                    ):  # a label like "CRT" isn't an answer
                        self.text = line.strip()
                    self.art_on = False
                    continue
                if not self.art_on:
                    self.art, self.art_on, self.art_gen = [], True, self.art_gen + 1
                self.art.append(row)
            self._cur = self._cur[-4096:]
        return self._s.write(text)

    def screen(self):
        """The pixel block as printed so far, current unfinished row included."""
        part = None
        if self._cur.strip():
            m = _ART_PART.search(self._cur.rstrip()) if self.art_on else None
            part = m.group() if m else _art_row(self._cur)
        if part is not None and not self.art_on:
            return [part], self.art_gen + 1
        return (self.art + ([part] if part else [])), self.art_gen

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
        isinstance(k, tuple)
        and len(k) == 2
        and all(isinstance(c, int) and not isinstance(c, bool) for c in k)
    )


def _short(v, n=36):
    if isinstance(v, float):
        t = f"{v:.6g}"
    elif isinstance(v, str):
        t = repr(v)
    else:
        t = repr(v)
    return t if len(t) <= n else t[: n - 1] + "\u2026"


def _watch_view(v, w):
    """What the side panel shows for one watched variable: a type line and a few rows."""
    rows, sort = w["rows"], w["sort"]
    if isinstance(v, (dict, list, tuple, set, frozenset, deque)):
        n = len(v)
        is_map = isinstance(v, dict)
        before = w["len"]
        w["len"] = n
        if sort and n:
            items = (
                list(v.items())
                if is_map
                else list(enumerate(v))
                if not isinstance(v, (set, frozenset))
                else [(None, x) for x in v]
            )
            by = (lambda kv: kv[0]) if sort.lstrip("-") == "key" else (lambda kv: kv[1])
            try:
                pick = (heapq.nlargest if sort.startswith("-") else heapq.nsmallest)(
                    rows, items, key=by
                )
            except TypeError:  # values that don't compare
                pick = items[:rows]
            new = set()
        elif isinstance(v, (set, frozenset)):
            pick, new = [(None, x) for x in itertools.islice(v, rows)], set()
        else:  # newest last: the tail, in order
            if is_map:
                tail = list(itertools.islice(reversed(v.items()), rows))[::-1]
                pick = tail
            else:
                start = max(0, n - rows)
                pick = [(i, v[i]) for i in range(start, n)]
            first_new = n - len(pick)
            new = {
                i
                for i in range(len(pick))
                if before is not None and first_new + i >= before
            }
        out = [
            [None if k is None else _short(k), _short(x), 1 if i in new else 0]
            for i, (k, x) in enumerate(pick)
        ]
        view = {
            "t": type(v).__name__,
            "n": n,
            "rows": out,
            "more": max(0, n - len(out)),
        }
        if sort:
            view["s"] = (
                sort  # sorted: a short panel keeps the first rows, not the newest
            )
        return view
    return {"t": type(v).__name__, "rows": [[None, _short(v, 60), 0]]}


def _common(a, b):
    """Lengths of the common prefix and suffix of two strings (they don't overlap)."""
    n = min(len(a), len(b))
    lo, hi = 0, n  # binary search on slices: the compares run in C
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a[:mid] == b[:mid]:
            lo = mid
        else:
            hi = mid - 1
    p = lo
    lo, hi = 0, n - p
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a[len(a) - mid :] == b[len(b) - mid :]:
            lo = mid
        else:
            hi = mid - 1
    return p, lo


def _spans(mark, n=None):
    """viz.text(mark=...): (i, j), [(i, j), ...], a slice, a re.Match, or a list of those."""
    if mark is None:
        return []
    if isinstance(mark, (slice, tuple)) or hasattr(mark, "span"):
        mark = [mark]
    out = []
    for m in mark:
        if hasattr(m, "span"):
            m = m.span()
        elif isinstance(m, slice):
            if (
                m.step not in (None, 1) and n is not None
            ):  # s[::k]: every character it takes
                out += [[i, i + 1] for i in range(*m.indices(n))]
                continue
            m = (m.start or 0, m.stop)
        elif isinstance(m, int):
            m = (m, m + 1)
        out.append([int(m[0]), None if m[1] is None else int(m[1])])
    return out


def _find_all(s, sub, n):
    out, i = [], 0
    while sub and len(out) < n:
        k = s.find(sub, i)
        if k < 0:
            break
        out.append(k)
        i = k + len(sub)
    return out


def _is_vec(p):
    """One point written as a list/tuple of 2 or 3 numbers: [162, 817, 812], (3, 4)."""
    return (
        isinstance(p, (list, tuple)) and 2 <= len(p) <= 3 and all(_is_num(c) for c in p)
    )


def _is_cloud(v):
    """A list / set of 3D points ([[x, y, z], ...]): junction boxes, beacons, particles."""
    if not isinstance(v, (list, tuple, set, frozenset)) or not 2 <= len(v) <= 20000:
        return False
    it = iter(v)
    for _ in range(min(12, len(v))):
        p = next(it)
        if not (_is_vec(p) and len(p) == 3):
            return False
    return True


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


def _is_listing(it):
    """A list of strings worth showing as lines: not too many, not too big."""
    return (
        isinstance(it, (list, tuple))
        and 2 <= len(it) <= 20000
        and all(isinstance(x, str) for x in it[:200])
        and all(isinstance(x, str) for x in it)
        and sum(min(len(x), 400) for x in it) <= 600_000
    )


def _find_rows(f_locals):
    """The input as a list of strings: `lines` first, else any list of str."""
    cand = f_locals.get("lines")
    if isinstance(cand, list) and cand and all(isinstance(r, str) for r in cand[:50]):
        return cand
    for name, v in f_locals.items():
        if (
            isinstance(v, list)
            and len(v) >= 5
            and all(isinstance(r, str) for r in v[:50])
        ):
            return v
    return None


def _is_tree(v):
    """A tree object: treelib.Tree, or anything shaped like it (.nodes dict, .parent(id), .root)."""
    return (
        (not isinstance(v, (type, dict, list)))
        and isinstance(getattr(v, "nodes", None), dict)
        and callable(getattr(v, "parent", None))
        and hasattr(v, "root")
    )


def _radial_layout(parent):
    """Positions for a tree given {node: parent}: the root in the middle, one ring per
    level, leaves spread evenly around the circle and each parent between its children."""
    import math

    kids = {}
    for c, p in parent.items():
        kids.setdefault(p, []).append(c)
    roots = kids.get(None, [])
    pos, leaves, total = {}, [], [0]

    def count(
        n,
    ):  # leaves under n (order = insertion order: how your code built the tree)
        k = kids.get(n, [])
        return 1 if not k else sum(count(c) for c in k)

    for r in roots:
        total[0] += count(r)
    seen = [0]

    def place(n, depth):
        k = kids.get(n, [])
        if not k:
            a = 2 * math.pi * (seen[0] + 0.5) / max(1, total[0])
            seen[0] += 1
        else:
            angles = [place(c, depth + 1) for c in k]
            a = (min(angles) + max(angles)) / 2
        pos[n] = [round(depth * math.cos(a), 4), round(depth * math.sin(a), 4)]
        return a

    for r in roots:
        place(r, 0 if len(roots) == 1 else 1)
    return pos


def _empty(v):
    """An empty cell of a mask: "\x00", "", " ", ".", 0, None, False."""
    return (
        v is None
        or v is False
        or (isinstance(v, str) and v in ("", " ", ".", "\x00"))
        or (_is_num(v) and v == 0)
    )


def _as_masks(m):
    """One 2D mask (list of rows) or a list of them -> a list of masks."""
    first = m[0] if len(m) else None
    if (
        isinstance(first, (list, tuple))
        and first
        and (
            isinstance(first[0], (list, tuple))
            or (isinstance(first[0], str) and len(first[0]) > 1)
        )
    ):
        return list(m)
    return [m]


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

    def __init__(
        self,
        day=None,
        part=None,
        title=None,
        *,
        year=None,
        every=1,
        max_frames=2500,
        rc=False,
        space=None,
        out=None,
        enabled=None,
    ):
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
        self._every, self._max, self._tick = (
            max(1, int(every)),
            max(4, int(max_frames)),
            0,
        )
        self._dim, self._cells, self._dirty = 2, False, False
        self._auto, self._watch, self._prev = set(), None, None
        self._bars_ref, self._bars_prev, self._sort_hl = None, None, None
        self._colls, self._text = {}, None
        self._ticks, self._tick_loops = 0, set()
        self._scans, self._scan_used, self._masks, self._alias = 0, False, {}, {}
        self._tree_ref, self._tree_parent, self._tree_cursor = None, {}, None
        self._temp_bars = []  # bars viz.sorted drew itself (removed when the next step starts)
        self._list_len, self._list_ok = {}, set()
        self._clouds, self._lit, self._cur3 = {}, set(), None
        self._edge_live, self._edge_warned = set(), False
        self._groups, self._fresh = {}, set()
        self._watched, self._explore = {}, {}
        self._tapes, self._tape_seen = {}, {}
        self._npush = 0
        self._nops, self._budget, self._budget_step = (
            0,
            self.OPS_BUDGET,
            self.OPS_BUDGET // 2,
        )  # numeric lists seen growing (drawn as bars)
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
        cut = max((i for i, op in enumerate(ops) if op[0] == "E"), default=-1)
        if cut > 0:  # edges drawn before a clear("edges") never show
            ops = [
                op for i, op in enumerate(ops) if i >= cut or op[0] not in ("e", "E")
            ]
        first = {}
        for i, op in enumerate(ops):
            k = op[0]
            if k in ("p", "P"):
                last[("p", op[1])] = i
            elif k in ("t", "s"):
                last[(k, op[1] if k == "s" else 0)] = i
            elif k == "e":  # an edge: only its last state counts
                last[("e", op[1], op[2])] = i
                first.setdefault(("e", op[1], op[2]), op)
        for i, op in enumerate(ops):
            k = op[0]
            if k == "e":
                key = ("e", op[1], op[2])
                if last[key] != i or (op[3] is None and first[key][3] is not None):
                    continue  # drawn then removed within these frames: as if it never was
                keep.append(op)
                continue
            key = (
                ("p", op[1])
                if k in ("p", "P")
                else (k, op[1] if k == "s" else 0)
                if k in ("t", "s")
                else None
            )
            if key is None or last[key] == i:
                keep.append(op)
        return keep

    def _compact(self):
        f = self._frames
        self._frames = [
            self._squash(f[i] + f[i + 1]) if i + 1 < len(f) else f[i]
            for i in range(0, len(f), 2)
        ]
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
            rows = [
                r if isinstance(r, str) else "".join((str(c) + " ")[0] for c in r)
                for r in data
            ]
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
    def _grp(self, id, kind, *items):
        """Remember what was drawn under an id, so viz.clear(id) can remove it."""
        if id is not None:
            # value: the frame it was drawn in (pending until the next _push)
            self._groups.setdefault(id, {}).setdefault(kind, {}).update(
                dict.fromkeys(items, self._npush)
            )
            self._fresh.add(id)

    def cell(self, p, tone="a", *, id=None):
        """Colour one grid cell (tone=None clears it)."""
        return self.cells([p], tone, id=id)

    def cells(self, points, tone="a", *, id=None):
        """Colour many cells at once — much cheaper than a loop of cell()."""
        if not self.on:
            return self
        flat = self._flat(points, 2)
        if flat:
            self._cells = True
            self._op("c", _tone(tone), flat)
            self._grp(id, "c", *zip(flat[::2], flat[1::2]))
        return self

    def clear(self, points=None, *, id=None):
        """viz.clear("name"): remove everything drawn with id="name".
        viz.clear(): all cell marks.  viz.clear([cells]): those cells."""
        if not self.on:
            return self
        if (
            id is None
            and isinstance(points, (str, int))
            and not isinstance(points, bool)
            and points in self._groups
        ):
            id, points = points, None
        if id is not None:
            return self._clear_group(id)
        if points == "edges":  # every edge drawn with viz.edge()
            self._ops = [
                op for op in self._ops if op[0] not in ("e", "E")
            ]  # they'd be wiped anyway
            self._edge_live = set()
            return self._op("E")
        return (
            self._op("C")
            if points is None
            else self._op("c", None, self._flat(points, 2))
        )

    def _clear_group(self, id):
        g = self._groups.pop(id, None)
        if not g:
            return self
        if id in self._fresh and (self._tick + 1) % self._every == 0:
            # drawn and cleared in the same loop turn: show them in a frame of their own first,
            # or they'd never be seen (only for turns that get recorded, so files stay small)
            self._push()
        # what was drawn since the last recorded frame and never shown: just drop those ops
        now = self._npush
        e_new = {k for k, f in g.get("e", {}).items() if f == now}
        n_new = {k for k, f in g.get("n", {}).items() if f == now}
        p_new = {k for k, f in g.get("p", {}).items() if f == now}
        if e_new or n_new or p_new:
            self._ops = [
                op
                for op in self._ops
                if not (
                    (op[0] == "e" and (op[1], op[2]) in e_new)
                    or (op[0] in ("n", "N") and op[1] in n_new)
                    or (op[0] in ("p", "pa", "P") and op[1] in p_new)
                )
            ]
        if g.get("c"):
            self._op("c", None, [v for xy in g["c"] for v in xy])
        for a, b in g.get("e", ()):
            self._edge_live.discard((a, b))
            if (a, b) not in e_new:
                self._op("e", a, b, None)
        for name in g.get("p", ()):
            if name not in p_new:
                self._op("P", name)
        for name in g.get("n", ()):
            if name not in n_new:
                self._op("N", name)
        for name, pos in g.get(
            "m3", {}
        ).items():  # a cloud point: back to the cloud's colour
            self._lit.discard(name)
            tone = next((t for t, pts in self._clouds.values() if name in pts), None)
            if tone is None:
                self._op("N", _id(name))
            else:
                self.point(name, pos, tone)
        return self

    def set(self, p, ch):
        """Change a character of the base grid (doors opening, boxes moving, ...)."""
        if not self.on:
            return self
        x, y = self._pt(p)[:2]
        return self._op("g", x, y, str(ch)[:1] or " ")

    def path(self, name, points, tone="path", *, append=False, head=True, id=None):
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
        self._grp(id, "p", _id(name))
        op = ["pa" if append else "p", _id(name), _tone(tone), coords]
        if (
            not head
        ):  # plain line, no glowing dot at its end (scenery: rings, borders...)
            op.append(0)
        return self._op(*op)

    def point(self, name, pos=None, tone="a", label=None, *, id=None):
        """A dot (robot, particle, node...). Re-call with the same name to move it.
        In a graph scene pos can be omitted. tone=None removes it."""
        if not self.on:
            return self
        if tone is None:
            return self._op("N", _id(name))
        self._grp(id, "n", _id(name))
        return self._op(
            "n",
            _id(name),
            _tone(tone),
            None if pos is None else self._pt(pos),
            None if label is None else str(label),
        )

    def points(self, items, tone="a", *, id=None):
        """Many dots: a {name: pos} dict, or a list of positions (named by index)."""
        if not self.on:
            return self
        it = items.items() if isinstance(items, dict) else enumerate(items)
        for k, p in it:
            self.point(k, p, tone, id=id)
        return self

    def node(self, name, tone="a", label=None, *, id=None):
        """Highlight a graph node."""
        return self.point(name, None, tone, label, id=id)

    EDGE_CAP = 3000

    def edge(self, a, b, tone="a", *, id=None):
        """Highlight an edge between two nodes/points (tone=None un-highlights)."""
        if not self.on:
            return self
        key = (_id(a), _id(b))
        if tone is None:
            self._edge_live.discard(key)
        elif key not in self._edge_live:
            if (
                len(self._edge_live) >= self.EDGE_CAP
            ):  # past that it's a white blob and a huge file
                if not self._edge_warned:
                    print(
                        f"aocviz: more than {self.EDGE_CAP} edges on screen, the next ones aren't drawn"
                        " (draw them with id=... and viz.clear(that id) to make room)",
                        file=sys.__stderr__,
                    )
                    self._edge_warned = True
                return self
            self._edge_live.add(key)
        self._grp(id, "e", key)
        return self._op("e", key[0], key[1], _tone(tone))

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
        return self._push()

    OPS_BUDGET = (
        120_000  # drawing ops kept in a replay (~5 MB): past that, frames get merged
    )

    def _push(self):
        self._frames.append(self._ops)
        self._nops += len(self._ops)
        self._npush += 1
        self._ops = []
        self._fresh = set()
        # too many frames, or too heavy (hundreds of edges per turn...): merge them two by two
        # and record 1 turn in 2 from now on. The whole run stays covered evenly, just coarser.
        while len(self._frames) > self._max or (
            self._nops > self.OPS_BUDGET and len(self._frames) > 64
        ):
            self._compact()
            self._nops = sum(len(f) for f in self._frames)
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

    def mark(self, where, tone="gold", at=None, *, id=None):
        """Highlight one cell or many: (row, col), complex, or a list/set of them.
        With at=(row, col), `where` is a 2D mask (e.g. a kernel), centred there."""
        if not self.on:
            return self
        if at is not None:
            return self.cells(self._mask_cells(where, at), tone, id=id)
        if _is_vec(where):  # one point, even written as a list: [x, y] / [x, y, z]
            where = [where]
        elif not isinstance(where, (list, set, frozenset, tuple)) or (
            isinstance(where, tuple)
            and not isinstance(where[0], (tuple, list, complex))
        ):
            where = [where]  # one cell: (r, c) or a complex
        flat, deep = [], []
        for p in where:
            (deep if _is_vec(p) and len(p) == 3 else flat).append(p)
        for p in deep:  # 3D: the point of the cloud at those coordinates changes colour
            self.point(tuple(p), p, tone)
            self._lit.add(tuple(p))
            if id is not None:
                self._groups.setdefault(id, {}).setdefault("m3", {})[tuple(p)] = list(p)
                self._fresh.add(id)
        return self.cells(flat, tone, id=id) if flat else self

    def step(self, title):
        """Start a new step of the replay by hand (each() and sorted() do it for you)."""
        if self.on:
            self._op("k", str(title))
        return self

    def scan(self, center, masks, tone="teal@0.4"):
        """A window sliding over the grid: call it where your code looks around a cell.
        `masks` is one 2D mask or a list of them (your kernels); their non-empty
        cells are drawn centred on `center`, with a frame around the window.
        Called often: only some calls become frames, the others return at once."""
        if not self.on:
            return self
        self._scans += 1
        if self._scans % (self._every * 4):  # frames get sparser as the replay grows
            return self
        if getattr(
            self, "_cursor", False
        ):  # the window shows where we are: no row line needed
            self.path("cursor", None)
            self._cursor = False
        cells = self._mask_cells(masks, center)
        self._op("o", _tone(tone), self._flat(cells, 2))
        rows = [q[0] for q in cells] or [0]
        cols = [q[1] for q in cells] or [0]
        r0, r1, c0, c1 = (
            min(rows) - 0.5,
            max(rows) + 0.5,
            min(cols) - 0.5,
            max(cols) + 0.5,
        )
        frame = [
            (r0, c0),
            (r0, c1),
            (r1, c1),
            (r1, c0),
            (r0, c0),
        ]  # in (row, col) like the cells
        self.path(
            "window",
            frame if self.rc else [(c, r) for r, c in frame],
            "ivory@0.55",
            head=False,
        )
        self._scan_used = True
        where = (
            tuple(center)
            if not isinstance(center, complex)
            else (center.real, center.imag)
        )
        self._snapshot(
            sys._getframe(1).f_locals,
            self._scans - 1,
            where,
            None,
            caption=f"Window on {where}"
            + (
                f" · {len(_as_masks(masks))} masks" if len(_as_masks(masks)) > 1 else ""
            ),
        )
        return self

    def _mask_cells(self, masks, center):
        """Cells covered by the mask(s), centred on `center`, as (row, col) or (x, y) like the user gives."""
        key = id(masks)
        offs = self._masks.get(key)
        if offs is None:
            offs = set()
            for m in _as_masks(masks):
                rows = [list(r) for r in m]
                h, w = len(rows), max((len(r) for r in rows), default=0)
                offs |= {
                    (i - h // 2, j - w // 2)
                    for i, r in enumerate(rows)
                    for j, v in enumerate(r)
                    if not _empty(v)
                }
            offs = self._masks[key] = sorted(offs)
        a, b = (
            (center.real, center.imag)
            if isinstance(center, complex)
            else (center[0], center[1])
        )
        return (
            [(a + i, b + j) for i, j in offs]
            if self.rc
            else [(a + j, b + i) for i, j in offs]
        )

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

    def trail(self, pos, name="trail", tone="gold", *, id=None):
        """Extend a moving trail by one position (guard, robot, cursor...).
        The head glows; several trails can coexist with different names."""
        if not self.on:
            return self
        return self.path(name, [pos], tone, append=True, id=id)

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
                self.cells(
                    [pos[i] for i in range(m.start(), m.end()) if pos[i] is not None],
                    "gold",
                )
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
            chunks = [line[j : j + width] for j in range(0, len(line), width)] or [""]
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
        self._clear_temp_bars()
        self._op("k", _source_line(sys._getframe(1)))  # each wrapped loop = one step
        return self._each(iterable, grid, [track] if isinstance(track, str) else track)

    def _each(self, iterable, grid, track):
        try:
            n = len(iterable)
        except TypeError:
            n = None
        step = max(1, -(-n // self._max)) if n else 1
        # looping over things already shown as bars (e.g. the top 3): light them up for good
        spot = (
            isinstance(iterable, (list, tuple))
            and bool(iterable)
            and all(self._bar_key(x) is not None for x in iterable[:5000])
        )
        self._loop_hl = None
        i, item, started, listing = -1, None, False, False
        for i, item in enumerate(iterable):
            yield item
            # we are resumed here once the loop body for `item` has run
            if i % step == 0 or (n and i == n - 1):
                frame = sys._getframe(1)
                if not started:
                    self._setup_grid(frame.f_locals, grid, n)
                    listing = "grid" not in self.meta and _is_listing(iterable)
                    if listing:  # lines that aren't a map: shown as a listing, the current one lit
                        self._op(
                            "L",
                            [
                                l if len(l) <= 400 else l[:399] + "\u2026"
                                for l in iterable
                            ],
                        )
                    started = True
                if listing:
                    self._op("Lc", i)
                self._snapshot(frame.f_locals, i, item, track, spot)
        if started and i >= 0 and i % step and not (n and i == n - 1):
            self._snapshot(sys._getframe(1).f_locals, i, item, track, spot)
        if listing:
            self._op("Lc", None)  # the loop is over: no current line
        if getattr(self, "_cursor", False):  # nor does the row cursor
            self.path("cursor", None)
            self._cursor = False
        if self._scan_used:  # nor does the scanning window
            self._op("o", None, [])
            self.path("window", None)
            self._scan_used = False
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

    def _snapshot(self, f_locals, i, item, track, spot=False, caption=None):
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
            if self._cursor and caption is None:  # each()'s row cursor (not for scan())
                ends = (
                    [(i, 0), (i, self._width - 1)]
                    if self.rc
                    else [(0, i), (self._width - 1, i)]
                )
                self.path("cursor", ends, "ivory@0.45")
        for name, v in list(f_locals.items()):
            if track:
                if name not in track:
                    continue
            elif name.startswith("_") or len(name) == 1 or v is item or v is rows:
                continue  # single letters are almost always loop variables
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                key, val = name, v
                # remember v - index (or v - each coordinate of the position): always the same
                # difference means "just the loop index, shifted" (idxx = x + 3, idxy = y + 3)
                comps = (
                    [item]
                    if _is_num(item)
                    else [c for c in item if _is_num(c)]
                    if isinstance(item, tuple)
                    else []
                )
                for n_, c in enumerate(comps):
                    seen = self._alias.setdefault(key, {}).setdefault(
                        n_ + (100 if isinstance(item, tuple) else 0), set()
                    )
                    if len(seen) < 3:
                        seen.add(v - c)
            elif (
                isinstance(v, (list, dict, set, frozenset, tuple))
                or type(v).__name__ == "deque"
            ):
                key, val = f"len({name})", len(v)
            else:
                continue
            self._auto.add(key)
            self.metric(key, val)
        self._update_bars(f_locals, track)
        self._update_cells(f_locals, track)
        self._update_tree(f_locals, item, track)
        self._update_screen()
        self._update_cloud(f_locals, item, track)
        self._update_watch(f_locals)
        self._update_tapes(f_locals, item, track)
        bar = self._bar_key(item)
        if spot and bar is not None:
            self._op("bh", "gold", [bar])
        elif bar != self._loop_hl:  # the bar the current item touches
            if self._loop_hl is not None:
                self._op("bh", None, [self._loop_hl])
            if bar is not None:
                self._op("bh", "ivory", [bar])
            self._loop_hl = bar
        if caption is not None:
            pass
        elif getattr(self, "_cursor", False):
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

    def _update_cloud(self, f_locals, item, track):
        """Lists of 3D points become a cloud you can turn; the point being looped over is lit."""
        for name, v in f_locals.items():
            if (
                (track and name not in track)
                or name.startswith("_")
                or v is item
                or not _is_cloud(v)
            ):
                continue
            entry = self._clouds.get(name)
            if entry is None:
                entry = self._clouds[name] = [
                    _COLL_TONES[len(self._clouds) % len(_COLL_TONES)],
                    set(),
                ]
            tone, prev = entry
            now = {tuple(p) for p in v}
            for p in now - prev:
                if (
                    p not in self._lit
                ):  # a point your viz.mark() coloured keeps its colour
                    self.point(p, p, tone)
            for p in prev - now:
                self.point(p, None, None)
            entry[1] = now
        if self._clouds and _is_vec(item) and len(item) == 3:
            self.point("→", item, "ivory")  # the current point
            self._cur3 = tuple(item)

    # ------------------------------------------------------------------ colours
    PALETTE = ["yellow", "green", "red", "purple", "blue", "olive"]

    def col(self, key="random", alpha=None):
        """A colour from the palette, ready to pass as a tone.

        viz.col(i)            the i-th colour, looping (i % 6)
        viz.col("random")     a random one
        viz.col(name)         any other value (str, tuple...): always the same colour for it
        viz.col(i, 0.4)       with transparency"""
        pal = self.PALETTE
        if isinstance(key, bool):
            key = int(key)
        if isinstance(key, int):
            c = pal[key % len(pal)]
        elif key == "random":
            c = random.choice(pal)
        else:  # stable from one run to the next (hash() of a str isn't)
            c = pal[zlib.crc32(repr(key).encode()) % len(pal)]
        return c if alpha is None else f"{c}@{alpha}"

    # ------------------------------------------------------------------ watch
    def watch(self, *targets, rows=10, sort=None):
        """Show variables in a side panel, refreshed at every frame.

        viz.watch("all_distances")            by name (or pass the variable itself)
        viz.watch(seen, queue, rows=6)        several, 6 rows each
        viz.watch(dists, sort="value")        smallest values first ("key": by key;
                                              "-value" / "-key": largest first)
        Dicts and lists show their newest entries (new ones highlighted)."""
        if not self.on:
            return self
        caller = sys._getframe(1).f_locals
        for t in targets:
            if isinstance(t, str):
                name, ref = t, caller.get(t)
            else:  # the variable itself: find its name where watch() was called
                name = next(
                    (k for k, v in caller.items() if v is t and not k.startswith("_")),
                    None,
                )
                name, ref = name or type(t).__name__, t
            if sort:  # the same variable can be watched twice: as is, and sorted
                name = f"{name} \u00b7 {sort}"
            self._watched[name] = {
                "ref": ref,
                "rows": rows,
                "sort": sort,
                "len": None,
                "last": None,
                "var": name.split(" \u00b7 ")[0],
            }
        return self

    EXPLORE_EXACT = (
        5000  # up to this size, every change is caught (values changed in place too)
    )
    EXPLORE_CAP = 50000  # entries kept for the explorer, per variable

    def _update_watch(self, f_locals, force=False):
        if not self._watched or (not force and (self._tick + 1) % self._every):
            return  # only for frames that get recorded: sorting a big dict isn't free
        done = set()
        for name, w in self._watched.items():
            var = w["var"]
            if (
                var in f_locals
            ):  # re-read by name: follows the variable if it's reassigned
                w["ref"] = f_locals[var]
            v = w["ref"]
            payload = _watch_view(v, w)
            payload["v"] = var
            key = repr(payload)
            if key != w["last"]:
                w["last"] = key
                self._op("w", name, payload)
            if var not in done:  # the explorer's data: once per variable, as changes
                done.add(var)
                self._explore_diff(var, v)

    def _explore_diff(self, var, v):
        ex = self._explore.setdefault(
            var, {"obj": None, "shadow": None, "len": 0, "cut": False}
        )
        kinds = (dict, list, tuple, set, frozenset, deque)
        if not isinstance(v, kinds):
            if ex["shadow"] is not None:
                ex.update(obj=None, shadow=None, len=0)
                self._op("wd", var, {"reset": 1})
            return
        n, cap = len(v), self.EXPLORE_CAP
        reset = ex["shadow"] is None or ex["obj"] is not v
        diff = {}
        if (
            not reset
            and n > self.EXPLORE_EXACT
            and isinstance(v, (dict, list, tuple))
            and n >= ex["len"]
        ):
            # big and growing: only the new entries (cheap; in-place changes to old ones are missed)
            start = ex["len"]
            if isinstance(v, dict):
                new = list(itertools.islice(reversed(v.items()), n - start))[::-1]
            else:
                new = [(i, v[i]) for i in range(start, n)]
            sets = []
            for k, x in new:
                kr = (
                    k
                    if isinstance(k, int) and not isinstance(v, dict)
                    else _short(k, 120)
                )
                if len(ex["shadow"]) >= cap:
                    ex["cut"] = True
                    break
                ex["shadow"][kr] = vr = _short(x, 200)
                sets.append([kr, vr])
            if sets:
                diff["set"] = sets
        elif n > cap * 2 and not reset:
            pass  # too big to re-read at every frame: the explorer keeps what it has
        else:  # re-read everything and send what changed
            if isinstance(v, dict):
                items = v.items()
            elif isinstance(v, (set, frozenset)):
                items = ((_short(x, 120), "") for x in v)
            else:
                items = enumerate(v)
            now = {}
            for k, x in itertools.islice(items, cap):
                kr = (
                    k
                    if isinstance(k, int) and not isinstance(v, dict)
                    else (
                        k
                        if isinstance(k, str) and not isinstance(v, dict)
                        else _short(k, 120)
                    )
                )
                now[kr] = (
                    x if x == "" and isinstance(v, (set, frozenset)) else _short(x, 200)
                )
            ex["cut"] = n > cap
            old = {} if reset else ex["shadow"]
            sets = [
                [k, x] for k, x in now.items() if old.get(k, None) != x or k not in old
            ]
            dels = [k for k in old if k not in now]
            if reset:
                diff["reset"] = 1
            if sets:
                diff["set"] = sets
            if dels and not reset:
                diff["del"] = dels
            ex["shadow"] = now
        ex["obj"], ex["len"] = v, n
        if ex["cut"]:
            diff["cut"] = cap
        if diff.keys() - {"cut"}:
            self._nops += (
                len(diff.get("set", ())) // 4
            )  # big diffs count toward the size budget
            self._op("wd", var, diff)

    # ------------------------------------------------------------------ strings
    TAPE_MAX = 200_000  # longer strings aren't shown

    def _tape(self, name, text, spans=None, at=None, tone=None, kind="text"):
        """Show / update a string, sending only what changed since the last frame."""
        if len(text) > self.TAPE_MAX:
            return
        old = self._tapes.get(name)
        sp = []
        for m in spans or ():
            t = m[2] if len(m) > 2 and m[2] else tone or "yellow"
            sp.append([m[0], len(text) if m[1] is None else m[1], _tone(t)])
        at = [at] if isinstance(at, int) else list(at or [])
        if old is None or old["kind"] != kind:
            self._op("x", name, {"s": text, "sp": sp, "at": at, "k": kind})
        else:
            if old["s"] != text:
                p, q = _common(old["s"], text)
                ins = text[p : len(text) - q]
                if len(ins) > 2000 and len(ins) > len(text) // 2:
                    self._op(
                        "x", name, {"s": text, "sp": sp, "at": at, "k": kind}
                    )  # mostly new: send it all
                    self._tapes[name] = {"s": text, "sp": sp, "at": at, "kind": kind}
                    return
                self._op("xd", name, [p, len(old["s"]) - p - q, ins])
            if old["sp"] != sp or old["at"] != at:
                self._op("xs", name, sp, at)
        self._tapes[name] = {"s": text, "sp": sp, "at": at, "kind": kind}

    def _name_of(self, obj, frame, default, besides=None):
        loc = frame.f_locals
        return next(
            (
                k
                for k, v in loc.items()
                if v is obj and not k.startswith("_") and k != besides
            ),
            default,
        )

    def text(self, s, mark=None, at=None, tone="yellow", name=None):
        """Show a string, with spans highlighted and carets.

        viz.text(s)                        the string, by its variable name
        viz.text(s, mark=(i, j))           s[i:j] highlighted (also a slice, a re.Match, or a list)
        viz.text(s, mark=r"\\?")             every match of a regex (a str is a pattern)
        viz.text(s, at=i)                  a caret before s[i]  (at=[i, j]: two pointers)
        viz.text(s, mark=m, tone="red")    another colour"""
        if self.on:
            s = str(s)
            if isinstance(mark, str) or hasattr(
                mark, "finditer"
            ):  # a regex: every match
                mark = list(
                    (mark if hasattr(mark, "finditer") else re.compile(mark)).finditer(
                        s
                    )
                )
            if isinstance(mark, range):
                mark = list(mark)
            self._tape(
                name or self._name_of(s, sys._getframe(1), "text"),
                s,
                _spans(mark, len(s)),
                at,
                tone,
            )
        return self

    def split(self, s, sep=None, maxsplit=-1):
        """Drop-in for s.split(sep): same result; the pieces are shown on the string."""
        out = s.split(sep, maxsplit)
        if self.on:
            spans, i = [], 0
            if sep is None:
                for n, m in enumerate(re.finditer(r"\S+", s)):
                    if 0 <= maxsplit <= n:
                        spans.append([m.start(), len(s.rstrip()), self.PALETTE[n % 2]])
                        break
                    spans.append([m.start(), m.end(), self.PALETTE[n % 2]])
            else:
                for n, piece in enumerate(out):
                    spans.append([i, i + len(piece), self.PALETTE[n % 2]])
                    i += len(piece) + len(sep)
            self._tape(
                self._name_of(s, sys._getframe(1), "split"),
                s,
                [x for x in spans if x[1] > x[0]],
                None,
            )
        return out

    def replace(self, s, old, new, count=-1):
        """Drop-in for s.replace(old, new): same result; the string is shown changing,
        what was put in lit up."""
        out = s.replace(old, new, count)
        if self.on:
            name = self._name_of(s, sys._getframe(1), "replace")
            spans, i, j, n = [], 0, 0, 0  # where each `new` lands in the result
            while old and (count < 0 or n < count):
                k = s.find(old, i)
                if k < 0:
                    break
                j += k - i
                spans.append([j, j + len(new), "yellow"])
                j += len(new)
                i = k + len(old)
                n += 1
            if name not in self._tapes or self._tapes[name]["s"] != s:
                self._tape(
                    name, s, [[a, a + len(old), "red"] for a in _find_all(s, old, n)]
                )
            self._tape(name, out, [x for x in spans if x[1] > x[0]] or None)
        return out

    def diff(self, a, b, names=None):
        """Two strings one above the other, where they differ marked in red."""
        if not self.on:
            return self
        fr = sys._getframe(1)
        na = names[0] if names else self._name_of(a, fr, "a")
        nb = names[1] if names else self._name_of(b, fr, "b", besides=na)
        if nb == na:
            nb += "\u2032"
        if len(a) == len(b):
            bad = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
            sp = [[i, i + 1, "red"] for i in bad[:5000]]
            self._tape(na, a, sp)
            self._tape(nb, b, sp)
        else:
            p, q = _common(a, b)
            self._tape(
                na, a, [[p, len(a) - q, "red"]] if len(a) - q > p else None, at=p
            )
            self._tape(
                nb, b, [[p, len(b) - q, "red"]] if len(b) - q > p else None, at=p
            )
        return self

    def _update_tapes(self, f_locals, item, track):
        """Strings that get edited from frame to frame (s = s.replace(...), out += c...) are
        shown on their own, every change lit up."""
        grid = (
            "grid" in self.meta
        )  # (the loop's current line is already in the caption)
        for name, v in f_locals.items():
            if (
                not isinstance(v, str)
                or name.startswith("_")
                or v is item
                or (track and name not in track)
            ):
                continue
            if name in self._tapes:
                if self._tapes[name]["kind"] == "auto":
                    self._tape(name, v, kind="auto")
                continue
            before = self._tape_seen.get(name)
            self._tape_seen[name] = v
            if (
                before is None
                or before == v
                or max(len(v), len(before)) < 8
                or len(v) > self.TAPE_MAX
            ):
                continue
            if grid and "\n" in v:
                continue
            p, q = _common(before, v)
            if (
                p + q >= 0.4 * max(len(before), len(v))
                and sum(t["kind"] == "auto" for t in self._tapes.values()) < 3
            ):
                self._tape(
                    name, before, kind="auto"
                )  # edited, not replaced: it's a tape from now on
                self._tape(name, v, kind="auto")

    def _frames_have_bars(self):
        return any(op[0] == "b" for ops in self._frames for op in ops) or any(
            op[0] == "b" for op in self._ops
        )

    def _update_screen(self):
        """Pixel art your code prints (a CRT, a message in dots) is drawn as it appears."""
        if _TEE is None:
            return
        rows, gen = _TEE.screen()
        if not rows:
            return
        if gen != getattr(
            self, "_scr_gen", None
        ):  # a new block: start from a blank screen
            if getattr(self, "_scr", None):
                self.clear(list(self._scr))
            self._scr, self._scr_gen = {}, gen
            if self._bars_ref is not None or self._frames_have_bars():
                self._op(
                    "V", "space"
                )  # the screen gets the stage, the earlier bars step aside
        lit, dark, last = [], [], None
        for r, row in enumerate(rows):
            for c, ch in enumerate(row):
                pos = (r, c) if self.rc else (c, r)
                if ch == " " or self._scr.get(pos) == ch:
                    if ch != " ":
                        last = pos
                    continue
                self._scr[pos] = ch
                (dark if ch == "." else lit).append(pos)
                last = pos
        if lit:
            self.cells(lit, "gold")
        if dark:
            self.cells(dark, "ivory@0.07")
        if last is not None and last != getattr(self, "_beam", None):
            self.path("beam", [last], "rose")  # where the beam is now
            self._beam = last
        sp = getattr(self, "_sprite", None)
        if (
            sp is not None and last is not None
        ):  # viz.sprite(a, b): drawn on the beam's row
            r = last[0] if self.rc else last[1]
            ends = [(r, sp[0]), (r, sp[1])] if self.rc else [(sp[0], r), (sp[1], r)]
            self.path("sprite", ends, "teal@0.55", head=False)
            self._sprite = None

    def sprite(self, start, end):
        """A span of columns on the row the printed screen's beam is on (e.g. a CRT sprite)."""
        if self.on:
            self._sprite = (start, end)
        return self

    def _update_cells(self, f_locals, track):
        """Sets / dicts of positions become coloured cells, one colour per variable.
        A dict with numeric values is coloured by value (e.g. distances)."""
        for name, v in f_locals.items():
            if (
                (track and name not in track)
                or name.startswith("_")
                or not _is_coord_coll(v)
            ):
                continue
            entry = self._colls.get(name)
            if entry is None:
                entry = self._colls[name] = [
                    _COLL_TONES[len(self._colls) % len(_COLL_TONES)],
                    {},
                ]
            tone, prev = entry
            numeric = isinstance(v, dict) and all(
                _is_num(x) for _, x in zip(range(12), v.values())
            )
            now = (
                {k: (v[k] if numeric else tone) for k in v}
                if isinstance(v, dict)
                else dict.fromkeys(v, tone)
            )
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

    def _clear_temp_bars(self):
        """The bars viz.sorted drew for itself go when the next step starts."""
        if self._temp_bars:
            for b in self._temp_bars:
                self._op("b", b, None)
            self._op("bo", None)
            self._op("V", None)
            self._temp_bars = []

    def _update_tree(self, f_locals, item, track):
        """A tree in the variables grows on screen; the node a variable points at
        (current_node) or the node being looped over lights up and shows its name."""
        tree = (
            self._tree_ref
            if self._tree_ref is not None
            and any(v is self._tree_ref for v in f_locals.values())
            else None
        )
        if tree is None:
            tree = next(
                (
                    v
                    for n, v in f_locals.items()
                    if (not track or n in track) and _is_tree(v)
                ),
                None,
            )
            if tree is None:
                return
            self._tree_ref = tree
        known = self._tree_parent
        for nid, node in list(tree.nodes.items()):
            key = _id(nid)
            if key in known:
                continue
            try:
                p = tree.parent(nid)
            except Exception:
                p = None
            pid = _id(getattr(p, "identifier", p)) if p is not None else None
            known[key] = pid
            self._op("n", key, "teal@0.9", None, str(getattr(node, "tag", nid))[:24])
        # the cursor: the node a variable points at, or the node the loop is on
        cur = None
        if item is not None and _id(getattr(item, "identifier", None)) in known:
            cur = _id(item.identifier)
        else:
            for name, v in f_locals.items():
                if (
                    v is tree
                    or name.startswith("_")
                    or v is None
                    or isinstance(v, (bool, int, float, list, dict, set))
                ):
                    continue
                try:
                    k = _id(v)
                except Exception:
                    continue
                if k in known:
                    cur = k
                    break
        if cur != self._tree_cursor:
            if self._tree_cursor is not None:
                self._op(
                    "n",
                    self._tree_cursor,
                    "gold" if known.get(self._tree_cursor, 0) is None else "teal@0.9",
                    None,
                    None,
                )
            if cur is not None:
                self._op("n", cur, "ivory", None, None)
                chain, n = [], cur  # the way from the root down to it, in gold
                while n is not None and n not in chain:
                    chain.append(n)
                    n = known.get(n)
                self._op("p", "tree path", "gold", chain[::-1])
            else:
                self._op("P", "tree path")
            self._tree_cursor = cur
        root = next((k for k, p in known.items() if p is None), None)
        if (
            root is not None and getattr(self, "_tree_root", None) != root
        ):  # the root: a landmark
            self._op("n", root, "gold", None, None)
            self._tree_root = root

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
        if (
            cand is None
        ):  # no counting dict: a list of numbers that keeps growing (history, values...)
            cand = self._growing_list(f_locals, track)
        if cand is None:
            return
        ref, cand = cand, (dict(enumerate(cand)) if isinstance(cand, list) else cand)
        prev = (
            self._bars_prev
            if ref is self._bars_ref and self._bars_prev is not None
            else {}
        )
        for k, val in cand.items():
            if prev.get(k, None) != val:
                self._op("b", _id(k), _num(val))
        for k in prev.keys() - cand.keys():
            self._op("b", _id(k), None)
        self._bars_ref, self._bars_prev = ref, dict(cand)

    def _growing_list(self, f_locals, track):
        """The biggest list of numbers that is the same object as before and has grown:
        a list rebuilt on every line (a new object each time) never qualifies."""
        best = None
        for name, v in f_locals.items():
            if (
                (track and name not in track)
                or not isinstance(v, list)
                or not 3 <= len(v) <= 5000
            ):
                continue
            if not (all(_is_num(x) for x in v[:12]) and _is_num(v[-1])):
                continue
            # by name, holding the previous object itself: comparing id()s is not enough,
            # Python reuses a freed list's address for the next one built on the next line
            prev = self._list_len.get(name)
            self._list_len[name] = (v, len(v))
            if prev is not None and prev[0] is v and len(v) > prev[1]:
                self._list_ok.add(name)
            elif prev is not None and prev[0] is not v:
                self._list_ok.discard(name)  # rebuilt: not the same list any more
            if name in self._list_ok and (best is None or len(v) > len(best)):
                best = v
        return best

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
        """Drop-in for sorted(), same result, shown as a step of the replay.
        If the items are bars already on screen (keys, or (key, value) pairs), those
        bars move. Otherwise the items are drawn as bars of their own (their value,
        or key(item)), on a view of their own for the length of the step."""
        items = list(iterable)
        result = sorted(items, key=key, reverse=reverse)
        if not self.on or not items:
            return result
        bars = [self._bar_key(it) for it in items]
        title = _source_line(sys._getframe(1))
        if any(b is None for b in bars):
            heights = [key(it) if key else it for it in items]
            if len(items) > 2000 or not all(_is_num(h) for h in heights):
                return result  # nothing to draw as bars (or far too many)
            self._clear_temp_bars()
            names = [str(getattr(it, "tag", it)) for it in items]
            bars = (
                names
                if len(set(names)) == len(names)
                else [f"#{i}" for i in range(len(items))]
            )
            self._op("k", title)
            self._op("V", "bars")  # this step shows only the bars
            for b, h in zip(bars, heights):
                self._op("b", b, _num(h))
            self._op("bo", list(bars))  # start in the order you gave them
            self._temp_bars = list(bars)
            self.frame(f"{len(items)} values to sort")
        else:
            self._op("k", title)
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
                    if b >= len(right) or (
                        a < len(left) and keep_left(left[a], right[b])
                    ):
                        merged.append(left[a])
                        a += 1
                    else:
                        merged.append(right[b])
                        b += 1
                    done += 1
                    if done % every == 0:
                        now = order[:lo] + merged + left[a:] + right[b:] + order[hi:]
                        self._sort_frame(
                            [bars[i] for i in now], bars[merged[-1]], done, total
                        )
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
        self.frame(
            "Sorted" if placed is None else f"Sorting · {min(done, total)} / {total}"
        )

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
            if any(len(d) == 1 for d in self._alias.get(k, {}).values()):
                return False  # always the loop index plus a constant (idxx = x + 3)
            if k.startswith("len("):  # sizes: only collections that keep growing
                return all(b >= a for a, b in zip(v, v[1:]))
            # numbers that zig-zag all the time are positions/indices, not results
            d = [b - a for a, b in zip(v, v[1:]) if b != a]
            flips = sum(1 for x, y in zip(d, d[1:]) if (x > 0) != (y > 0))
            return flips <= 0.3 * max(1, len(d) - 1)

        keep = sorted(
            (k for k, v in seq.items() if useful(k, v)), key=lambda k: -len(set(seq[k]))
        )[:4]
        drop = self._auto - set(keep)
        return [
            [op for op in ops if not (op[0] == "s" and op[1] in drop)] for ops in frames
        ]

    # ------------------------------------------------------------------ output
    def save(self, path=None):
        if not self.on:
            return None
        self._update_watch({}, force=True)  # the watched variables as they ended
        frames = self._prune_metrics(self._frames + ([self._ops] if self._ops else []))
        doc = dict(self.meta)
        if (
            self._tree_parent and "graph" not in doc
        ):  # a tree seen in the variables: lay it out once, in full
            par = self._tree_parent
            doc["graph"] = {
                "nodes": list(par),
                "edges": [[p, c] for c, p in par.items() if p is not None],
                "pos": _radial_layout(par),
                "reveal": True,
            }
            doc["space"] = "graph"
        if "answer" not in doc and _TEE is not None and _TEE.last:
            if _TEE.art_on:  # the output ends on pixel art: the screen is the answer
                doc["answer"] = _TEE.text[:40] if _TEE.text else "on screen ↑"
            else:
                doc["answer"] = _TEE.last[:40]
        if "space" not in doc:
            doc["space"] = (
                "graph"
                if "graph" in doc
                else "grid"
                if ("grid" in doc or self._cells)
                else "plane"
            )
        if self._dim == 3:
            doc["dim"] = 3
        doc["frames"] = frames
        suffix = "-ex" if doc.get("input") == "example" else ""
        path = (
            pathlib.Path(path)
            if path
            else self.out / f"day{doc['day']:02d}-{doc['part']}{suffix}.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(doc, separators=(",", ":"), ensure_ascii=False), encoding="utf-8"
        )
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
    blob = json.dumps(traces, separators=(",", ":"), ensure_ascii=False).replace(
        "</", "<\\/"
    )
    html = viewer.replace(_DATA_SLOT, _DATA_SLOT.replace("[]", blob), 1)
    if (
        focus
    ):  # which replay to show first, e.g. "d5p1" (beats the #hash kept across reloads)
        html = html.replace(
            "<head>",
            f"<head><script>window.AOCVIZ_FOCUS={json.dumps(focus)};</script>",
            1,
        )
    out = pathlib.Path(out) if out else d / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(
        f"aocviz: {out} ({len(traces)} trace{'s' * (len(traces) != 1)})",
        file=sys.stderr,
    )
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
        nb = [
            (x + dx, y + dy, dx, dy)
            for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2))
            if 0 < x + dx < W - 1 and 0 < y + dy < H - 1 and g[y + dy][x + dx] == "#"
        ]
        if not nb:
            stack.pop()
            continue
        nx, ny, dx, dy = rnd.choice(nb)
        g[y + dy // 2][x + dx // 2] = g[ny][nx] = "."
        stack.append((nx, ny))
    for _ in range(90):  # a few loops make the heat map prettier
        x, y = rnd.randrange(1, W - 1), rnd.randrange(1, H - 1)
        if g[y][x] == "#" and (
            (g[y][x - 1] == g[y][x + 1] == ".") or (g[y - 1][x] == g[y + 1][x] == ".")
        ):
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
    names = sorted(
        {
            "".join(rnd.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(3))
            for _ in range(70)
        }
    )
    edges = {}
    for i, a in enumerate(names):
        for b in rnd.sample(names[max(0, i - 6) : i + 7], 3):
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
        v.metric("settled", len(done)).metric("distance", d).frame(
            f"Settled {u} at distance {d}"
        )
    far = max(best, key=best.get)
    chain = [far]
    while chain[-1] != src:
        chain.append(prev[chain[-1]])
    v.path("best", chain[::-1], "ivory").node(far, "end", far)
    v.frame(f"Farthest node: {far}")
    v.answer(best[far])
    v.save()

    # 4 — greedy tour through a 3D point cloud
    centers = [
        (rnd.uniform(-60, 60), rnd.uniform(-60, 60), rnd.uniform(-60, 60))
        for _ in range(5)
    ]
    pts = []
    for ci, (cx, cy, cz) in enumerate(centers):
        for _ in range(45):
            pts.append(
                (
                    (
                        cx + rnd.gauss(0, 12),
                        cy + rnd.gauss(0, 12),
                        cz + rnd.gauss(0, 12),
                    ),
                    "abcde"[ci],
                )
            )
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
        v.path("tour", [pts[cur][0]], "ivory", append=True).metric(
            "tour length", total
        ).frame("Greedy nearest-neighbour tour")
    v.answer(round(total))
    v.save()
    return directory


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(
        prog="aocviz", description="Build and open Advent of Code replays."
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, hlp in (
        ("build", "write DIR/index.html with every trace embedded"),
        ("open", "build, then open it in your browser"),
    ):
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
