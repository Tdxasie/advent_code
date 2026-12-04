import argparse
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # src/aoc/cli.py -> src/aoc -> src -> repo
USER_AGENT = "github.com/Tdxasie/advent_code by Pierre"

TEMPLATE = """\
from aocviz import viz

with open("input.txt") as f:
    lines = f.read().splitlines()

tot = 0
for line in viz.each(lines):
    pass

print(tot)
"""

PART_NAMES = {
    1: ["{d}dec.py", "{d}dec1.py", "chal.py", "challenge.py"],
    2: ["{d}decp2.py", "{d}dec2.py", "chal2.py", "challenge2.py"],
}

def default_year():
    today = dt.date.today()
    return today.year if today.month == 12 else today.year - 1


def day_dir(year, day):
    return ROOT / f"challenges_{year}" / f"{day}dec"


def latest_day(year):
    days = []
    for folder in (ROOT / f"challenges_{year}").glob("*dec"):
        m = re.fullmatch(r"(\d+)dec", folder.name)
        if m:
            days.append(int(m.group(1)))
    if not days:
        sys.exit(f"no days in challenges_{year} yet, run `aoc new`")
    return max(days)


def part_file(folder, day, part):
    for name in PART_NAMES[part]:
        f = folder / name.format(d=day)
        if f.exists():
            return f
    return None


def cmd_run(args):
    day = args.day or latest_day(args.year)
    folder = day_dir(args.year, day)
    part = args.part or (2 if part_file(folder, day, 2) else 1)
    file = part_file(folder, day, part)
    if file is None:
        sys.exit(f"no part {part} in {folder.relative_to(ROOT)}")

    env = os.environ | {
        "AOC_YEAR": str(args.year),
        "AOC_DAY": str(day),
        "AOC_PART": str(part),
        "AOCVIZ_DIR": str(ROOT / "viz" / str(args.year)),
    }

    with tempfile.TemporaryDirectory() as tmp:
        cwd = folder
        if args.example:
            ex = folder / "ex.txt"
            if not ex.exists() or ex.stat().st_size == 0:
                sys.exit(f"{ex.relative_to(ROOT)} is missing or empty, paste the example in it")
            env["AOCVIZ"] = "0"
            cwd = Path(tmp)
            shutil.copytree(folder, cwd, dirs_exist_ok=True)
            shutil.copy(ex, cwd / "input.txt")

        print(f"--- day {day} part {part}{' (example)' if args.example else ''}")
        start = time.perf_counter()
        subprocess.run([sys.executable, str(file)], cwd=cwd, env=env)
        print(f"--- {time.perf_counter() - start:.3f} s")
        

def download_input(year, day, folder):
    target = folder / "input.txt"
    if target.exists():
        print("input.txt already there")
        return
    cookie_file = ROOT / ".aoc_session"
    if not cookie_file.exists():
        print("no .aoc_session file, paste the input yourself")
        return
    req = urllib.request.Request(
        f"https://adventofcode.com/{year}/day/{day}/input",
        headers={"Cookie": f"session={cookie_file.read_text().strip()}", "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            target.write_bytes(resp.read())
        print("input.txt downloaded")
    except urllib.error.HTTPError as e:
        print(f"download failed: HTTP {e.code} (400 = cookie expired, 404 = not unlocked yet)")


def cmd_new(args):
    day = args.day or dt.date.today().day
    folder = day_dir(args.year, day)
    folder.mkdir(parents=True, exist_ok=True)

    solution = folder / f"{day}dec.py"
    if solution.exists():
        print(f"{solution.name} already exists, not touching it")
    else:
        solution.write_text(TEMPLATE)
        print(f"created {solution.relative_to(ROOT)}")

    (folder / "ex.txt").touch()
    download_input(args.year, day, folder)
    
def cmd_p2(args):
    day = args.day or latest_day(args.year)
    folder = day_dir(args.year, day)

    src = part_file(folder, day, 1)
    if src is None:
        sys.exit(f"no part 1 in {folder.relative_to(ROOT)}, nothing to copy")
    existing = part_file(folder, day, 2)
    if existing is not None:
        sys.exit(f"part 2 already exists: {existing.relative_to(ROOT)}")

    dst = folder / f"{day}decp2.py"
    shutil.copy(src, dst)
    print(f"created {dst.relative_to(ROOT)} from {src.name}")

def cmd_viz(args):
    import webbrowser

    import aocviz
    index = aocviz.build(ROOT / "viz" / str(args.year))
    webbrowser.open(index.resolve().as_uri())


def main():
    ap = argparse.ArgumentParser(prog="aoc")
    ap.add_argument("-y", "--year", type=int, default=default_year())
    sub = ap.add_subparsers(required=True)

    p = sub.add_parser("run", help="run a solution")
    p.add_argument("day", type=int, nargs="?")
    p.add_argument("part", type=int, nargs="?", choices=[1, 2])
    p.add_argument("-e", "--example", action="store_true", help="use ex.txt")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("new", help="create a day")
    p.add_argument("day", type=int, nargs="?")
    p.set_defaults(fn=cmd_new)
    
    p = sub.add_parser("p2", help="start part 2 by copying part 1")
    p.add_argument("day", type=int, nargs="?")
    p.set_defaults(fn=cmd_p2)

    p = sub.add_parser("viz", help="open the replays")
    p.set_defaults(fn=cmd_viz)

    args = ap.parse_args()
    args.fn(args)