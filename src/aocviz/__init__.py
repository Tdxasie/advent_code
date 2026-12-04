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
import math
import os
import pathlib
import re
import sys
import webbrowser

__all__ = ["Viz"]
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
        self.out = pathlib.Path(out or os.environ.get("AOCVIZ_DIR", "viz"))
        self._frames, self._ops = [], []
        self._every, self._max, self._tick = max(1, int(every)), max(4, int(max_frames)), 0
        self._dim, self._cells, self._dirty = 2, False, False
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

    def path(self, name, points, tone="path", *, append=False):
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
        return self._op("pa" if append else "p", _id(name), _tone(tone), coords)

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

    # ------------------------------------------------------------------ output
    def save(self, path=None):
        if not self.on:
            return None
        frames = self._frames + ([self._ops] if self._ops else [])
        doc = dict(self.meta)
        if "space" not in doc:
            doc["space"] = ("graph" if "graph" in doc else
                            "grid" if ("grid" in doc or self._cells) else "plane")
        if self._dim == 3:
            doc["dim"] = 3
        doc["frames"] = frames
        path = pathlib.Path(path) if path else self.out / f"day{doc['day']:02d}-{doc['part']}.json"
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


# ---------------------------------------------------------------------- CLI
def build(directory="viz", out=None):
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