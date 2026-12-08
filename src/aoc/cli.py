import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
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


LAST_RUN = ROOT / ".aoc" / "last_run.json"     # answer of the last real run
ATTEMPTS = ROOT / ".aoc" / "answers.json"      # every answer submitted, and what AoC said


def load_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path, data):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- where things are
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


# ---------------------------------------------------------------- aoc run
def cmd_run(args):
    day = args.day or latest_day(args.year)
    folder = day_dir(args.year, day)
    part = args.part or (2 if part_file(folder, day, 2) else 1)
    file = part_file(folder, day, part)
    if file is None:
        sys.exit(f"no part {part} in {folder.relative_to(ROOT)}")
    if not args.example and not (folder / "input.txt").exists():
        download_input(args.year, day, folder)  # e.g. first run on a new computer
        if not (folder / "input.txt").exists():
            sys.exit("no input.txt to run on")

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
            env["AOC_INPUT"] = "example"  # recorded too, as a separate replay
            cwd = Path(tmp)
            shutil.copytree(folder, cwd, dirs_exist_ok=True)
            shutil.copy(ex, cwd / "input.txt")

        print(f"--- day {day} part {part}{' (example)' if args.example else ''}")
        start = time.perf_counter()
        # stream the output as it comes, and keep its last line: that's the answer `aoc submit` sends
        proc = subprocess.Popen([sys.executable, "-u", str(file)], cwd=cwd, env=env | {"PYTHONIOENCODING": "utf-8"},
                                stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        last = None
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            if line.strip():
                last = line.strip()
        proc.wait()
        print(f"--- {time.perf_counter() - start:.3f} s")

    if not args.example and proc.returncode == 0 and last:
        save_json(LAST_RUN, {"year": args.year, "day": day, "part": part, "answer": last})

    # refresh the replay page, showing the run that just happened
    rebuild_viz(args.year, focus=f"d{day}p{part}{'ex' if args.example else ''}")


# ---------------------------------------------------------------- aoc new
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
    fetch_puzzle(args.year, day)
    vscode_request("open", year=args.year, day=day)  # the extension lays the window out


# ---------------------------------------------------------------- aoc input
def cmd_input(args):
    """Fetch inputs: one day, or with --all every day folder of the year that
    lacks one (setting up another computer: the inputs aren't in git)."""
    if args.all:
        base = ROOT / f"challenges_{args.year}"
        days = sorted(int(m.group(1)) for d in base.glob("*dec") if (m := re.fullmatch(r"(\d+)dec", d.name)))
        missing = [d for d in days if not (day_dir(args.year, d) / "input.txt").exists()]
        if not missing:
            print(f"every day of {args.year} already has its input")
        for i, day in enumerate(missing):
            print(f"day {day}: ", end="", flush=True)
            download_input(args.year, day, day_dir(args.year, day))
            if i < len(missing) - 1:
                time.sleep(1)  # be gentle with the AoC servers
        return
    day = args.day or latest_day(args.year)
    folder = day_dir(args.year, day)
    folder.mkdir(parents=True, exist_ok=True)
    download_input(args.year, day, folder)


# ---------------------------------------------------------------- aoc puzzle
PUZZLE_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,500;1,400&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root{{--bg:#0d0e12;--fg:#ece6d9;--dim:#8a8478;--hair:rgba(236,230,217,.13);--accent:#d9b56c;--code:#16181e}}
@media (prefers-color-scheme: light){{:root{{--bg:#f3eee3;--fg:#22201c;--dim:#7c766b;--hair:rgba(34,32,28,.15);--accent:#a87d27;--code:#e9e3d6}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:400 15.5px/1.7 "JetBrains Mono",ui-monospace,Menlo,Consolas,monospace}}
main{{max-width:76ch;margin:0 auto;padding:44px 28px 80px}}
.eyebrow{{font-size:10.5px;letter-spacing:.28em;text-transform:uppercase;color:var(--dim)}}
.eyebrow b{{color:var(--accent);font-weight:500}}
h1{{font:500 46px/1.05 "Cormorant Garamond",Georgia,serif;margin:12px 0 34px}}
h2{{font:500 26px/1.2 "Cormorant Garamond",Georgia,serif;margin:44px 0 14px;padding-top:30px;border-top:1px solid var(--hair)}}
article:first-of-type h2{{display:none}}
p,li{{margin:0 0 14px}}
em{{font-style:normal;color:var(--accent);text-shadow:0 0 10px color-mix(in srgb,var(--accent) 45%,transparent)}}
code{{background:var(--code);border-radius:4px;padding:1px 5px;font-size:.93em}}
pre{{background:var(--code);border:1px solid var(--hair);border-radius:8px;padding:14px 18px;overflow-x:auto;line-height:1.45}}
pre code{{background:none;padding:0}}
a{{color:var(--fg);text-decoration-color:var(--dim);text-underline-offset:3px}}
.answer{{font-family:"Cormorant Garamond",Georgia,serif;font-size:20px;color:var(--dim)}}
.answer code{{font-family:"JetBrains Mono",monospace;font-size:15px;color:var(--accent)}}
</style></head><body><main>
<div class="eyebrow">Advent of Code &middot; {year} &middot; <b>Day {day:02d}</b> &middot; {parts}</div>
<h1>{title}</h1>
{body}
</main></body></html>
"""


def fetch_puzzle(year, day, quiet=False, verdict=None):
    """Download the puzzle page and write a clean copy to .aoc/puzzle.html.
    Always the same file: an Integrated Browser tab on it follows along."""
    folder = day_dir(year, day)
    headers = {"User-Agent": USER_AGENT}
    cookie_file = ROOT / ".aoc_session"
    if cookie_file.exists():  # logged in: part 2 and your answers are on the page too
        headers["Cookie"] = f"session={cookie_file.read_text().strip()}"
    req = urllib.request.Request(f"https://adventofcode.com/{year}/day/{day}", headers=headers)
    try:
        with urllib.request.urlopen(req) as resp:
            page = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        print(f"puzzle: HTTP {e.code} (404 = not unlocked yet)")
        return None
    main = re.search(r"<main>(.*?)</main>", page, re.S)
    if not main:
        print("puzzle: unexpected page layout")
        return None
    # keep the puzzle text and "Your puzzle answer was ..." lines, drop forms and links to other pages
    blocks = re.findall(r'<article class="day-desc">.*?</article>|<p>Your puzzle answer was.*?</p>', main.group(1), re.S)
    body = "\n".join(blocks).replace("<p>Your puzzle answer was", '<p class="answer">Your puzzle answer was')
    body = re.sub(r'href="/', 'href="https://adventofcode.com/', body)
    h2 = re.search(r"<h2>--- Day \d+: (.*?) ---</h2>", body)
    title = html.unescape(h2.group(1)) if h2 else f"Day {day}"
    parts = "Parts One &amp; Two" if 'id="part2"' in body else "Part One"
    out = ROOT / ".aoc" / "puzzle.html"
    out.parent.mkdir(exist_ok=True)
    page_html = PUZZLE_PAGE.format(title=html.escape(title), year=year, day=day, parts=parts, body=body)
    cache = ROOT / ".aoc" / "puzzles" / f"{year}-{day:02d}.html"  # one copy per day, for the calendar
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(page_html, encoding="utf-8")
    if verdict:  # full-screen verdict, played once when the tab reloads (template: verdict.html)
        overlay = (Path(__file__).with_name("verdict.html").read_text(encoding="utf-8")
                   .replace("__VERDICT__", json.dumps(verdict).replace("</", "<\\/")))
        page_html = page_html.replace("</body>", overlay + "</body>", 1)
    out.write_text(page_html, encoding="utf-8")
    # the first example block, as a head start for ex.txt (only if ex.txt is still empty)
    ex = folder / "ex.txt"
    first = re.search(r"<pre><code>(.*?)</code></pre>", body, re.S)
    if first and folder.exists() and (not ex.exists() or ex.stat().st_size == 0):
        ex.write_text(html.unescape(re.sub(r"<[^>]+>", "", first.group(1))))
        print(f"puzzle: {ex.relative_to(ROOT)} filled with the first example block, check it's the right one")
    if not quiet:
        url = None if extension_alive() else link("/puzzle")
        print(f"puzzle: {title} ({parts.replace('&amp;', '&')})" + (f"  {url}" if url else ""))
    return out


def cmd_puzzle(args):
    day = args.day or latest_day(args.year)
    out = fetch_puzzle(args.year, day, quiet=args.quiet)
    if out and not args.quiet:  # --quiet: the extension fetching in the background
        vscode_request("puzzle")
    if out and args.browser:
        import webbrowser
        webbrowser.open(f"https://adventofcode.com/{args.year}/day/{day}")


# ---------------------------------------------------------------- aoc submit
GOLD, ROSE, IVORY, DIM, RESET = "\033[38;2;217;181;108m", "\033[38;2;217;130;124m", "\033[38;2;244;237;221m", "\033[2m", "\033[0m"
PART_WORD = {1: "Part One", 2: "Part Two"}


def read_verdict(page):
    """What AoC said, from the <article> of its answer page."""
    m = re.search(r"<article>(.*?)</article>", page, re.S)
    text = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))) if m else ""
    text = " ".join(text.split())
    v = {"text": text}
    if "That's the right answer" in text:
        v["status"] = "correct"
        if rank := re.search(r"rank (\d+)", text):
            v["rank"] = int(rank.group(1))
    elif "That's not the right answer" in text:
        v["status"] = "wrong"
        v["hint"] = "high" if "too high" in text else "low" if "too low" in text else None
        wait = re.search(r"wait (one|\d+) minutes?", text)
        v["wait"] = 60 * (1 if wait and wait.group(1) == "one" else int(wait.group(1)) if wait else 1)
    elif "answer too recently" in text:
        v["status"] = "wait"
        left = re.search(r"(?:(\d+)m )?(\d+)s left to wait", text)
        v["wait"] = int(left.group(1) or 0) * 60 + int(left.group(2)) if left else 60
    elif "already complete it" in text or "right level" in text:
        v["status"] = "already"
    else:
        v["status"] = "unknown"
    return v


def fanfare(v):
    """The terminal side of the verdict."""
    part = PART_WORD.get(v["part"], f"Part {v['part']}")
    if v["status"] == "correct":
        for frame in ("·", "· ✧", "· ✧ ✦", "· ✧ ✦ ★"):  # a short sparkle before the banner
            print(f"\r   {GOLD}{frame}{RESET}", end="", flush=True)
            time.sleep(0.09)
        print(f"\r   {GOLD}✦ · ✧   ★  {part.upper()}  ·  SOLVED  ★   ✧ · ✦{RESET}")
        print(f"   {DIM}answer{RESET}  {IVORY}{v['answer']}{RESET}" + (f"   {DIM}rank{RESET} {GOLD}{v['rank']}{RESET}" if v.get("rank") else ""))
    elif v["status"] == "wrong":
        hint = {"high": "too high", "low": "too low"}.get(v.get("hint"), "not it")
        print(f"   {ROSE}✕  {part}  ·  {v['answer']} is {hint}{RESET}   {DIM}next try in {v['wait'] // 60}m{v['wait'] % 60:02d}s{RESET}")
    elif v["status"] == "wait":
        print(f"   {ROSE}◷  too soon{RESET}   {DIM}wait {v['wait'] // 60}m{v['wait'] % 60:02d}s{RESET}")
    elif v["status"] == "already":
        print(f"   {IVORY}★  {part} was already solved{RESET}")
    else:
        print(f"   {DIM}AoC said:{RESET} {v['text']}")


def cmd_submit(args):
    cookie_file = ROOT / ".aoc_session"
    if not cookie_file.exists():
        sys.exit("submitting needs your session cookie in .aoc_session")
    last = load_json(LAST_RUN, {}) or {}
    same_year = last.get("year") == args.year
    day = args.day or (last.get("day") if same_year else None) or latest_day(args.year)
    part = args.part or (last.get("part") if same_year and last.get("day") == day else None) \
        or (2 if part_file(day_dir(args.year, day), day, 2) else 1)
    answer = args.answer
    if answer is None:
        if not (same_year and last.get("day") == day and last.get("part") == part):
            sys.exit(f"no recorded answer for day {day} part {part}: `aoc run` it first, or `aoc submit <answer>`")
        answer = last["answer"]
    answer = str(answer).strip()

    # what we already know about this part, so a wasted attempt (and its lockout) never happens
    log = load_json(ATTEMPTS, {}) or {}
    key = f"{args.year}-{day}-{part}"
    known = log.setdefault(key, {"wrong": [], "high": None, "low": None, "correct": None, "unlock": 0})
    label = f"{args.year} day {day} {PART_WORD.get(part, part)}"
    if known["correct"]:
        sys.exit(f"{label} is already solved: {known['correct']}" + ("" if known["correct"] == answer else f" (not {answer})"))
    if answer in known["wrong"]:
        sys.exit(f"{answer} was already rejected for {label}")
    if answer.lstrip("-").isdigit():
        n = int(answer)
        if known["high"] is not None and n >= known["high"]:
            sys.exit(f"{answer} can't be right: {known['high']} was already too high")
        if known["low"] is not None and n <= known["low"]:
            sys.exit(f"{answer} can't be right: {known['low']} was already too low")
    if time.time() < known["unlock"]:
        left = int(known["unlock"] - time.time())
        sys.exit(f"locked after the last wrong answer: {left // 60}m{left % 60:02d}s left")

    if not args.yes:
        try:
            input(f"submit {IVORY}{answer}{RESET} for {label}?  {DIM}[Enter / Ctrl+C]{RESET} ")
        except (KeyboardInterrupt, EOFError):
            sys.exit("\ncancelled")

    req = urllib.request.Request(
        f"https://adventofcode.com/{args.year}/day/{day}/answer",
        data=urllib.parse.urlencode({"level": part, "answer": answer}).encode(),
        headers={"Cookie": f"session={cookie_file.read_text().strip()}", "User-Agent": USER_AGENT,
                 "Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            page = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        sys.exit(f"submit failed: HTTP {e.code} (400 = cookie expired)")

    v = read_verdict(page) | {"year": args.year, "day": day, "part": part, "answer": answer, "at": time.time()}
    if v["status"] == "correct":
        known["correct"] = answer
        stars = load_json(STARS, {}) or {}
        year_stars = stars.setdefault(str(args.year), {})
        year_stars[str(day)] = max(year_stars.get(str(day), 0), part)
        save_json(STARS, stars)
    elif v["status"] == "wrong":
        known["wrong"].append(answer)
        if v["hint"] == "high" and answer.lstrip("-").isdigit():
            known["high"] = min(int(answer), known["high"] if known["high"] is not None else int(answer))
        if v["hint"] == "low" and answer.lstrip("-").isdigit():
            known["low"] = max(int(answer), known["low"] if known["low"] is not None else int(answer))
    if v.get("wait"):
        known["unlock"] = time.time() + v["wait"]
    save_json(ATTEMPTS, log)

    fanfare(v)
    fetch_puzzle(args.year, day, quiet=True, verdict=v)  # the open puzzle tab reloads into the verdict
    first = v["status"] == "correct" and not known["wrong"]  # right on the first submit
    vscode_request("verdict", first=first, **{k: v[k] for k in ("status", "year", "day", "part", "answer")})
    if v["status"] == "correct" and part == 1 and not part_file(day_dir(args.year, day), day, 2):
        print(f"   {DIM}part 2 is open:{RESET} aoc p2")


# ---------------------------------------------------------------- aoc stars
STARS = ROOT / ".aoc" / "stars.json"   # {"2024": {"1": 2, "2": 1, ...}, "_totals": {"2024": 34}, "_at": ...}


def aoc_get(path):
    """A logged-in GET on adventofcode.com (your stars are only on your own pages)."""
    cookie_file = ROOT / ".aoc_session"
    if not cookie_file.exists():
        sys.exit("needs your session cookie in .aoc_session")
    req = urllib.request.Request(f"https://adventofcode.com{path}", headers={
        "Cookie": f"session={cookie_file.read_text().strip()}", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req) as resp:
        return resp.read().decode("utf-8")


def parse_calendar(page, year):
    """Stars per day from a year's calendar page. Each day is a link to /<year>/day/<n>
    whose class says calendar-complete (1 star) / calendar-verycomplete (2 stars),
    and whose aria-label says "Day 3, one star" / "two stars"; either is enough."""
    out = {}
    for m in re.finditer(rf'<a\b[^>]*href="/{year}/day/(\d+)"[^>]*>', page):
        tag, day = m.group(0), int(m.group(1))
        n = 2 if ("verycomplete" in tag or "two stars" in tag) else 1 if ("calendar-complete" in tag or "one star" in tag) else 0
        out[day] = max(out.get(day, 0), n)
    return out


def parse_events(page):
    """Total stars per year, from /events ("[2024] 34*")."""
    totals = {}
    for m in re.finditer(r'href="/(\d{4})/?">\[\d{4}\]</a>\s*(?:<span class="star-count">(\d+)\*</span>)?', page):
        totals[int(m.group(1))] = int(m.group(2) or 0)
    return totals


def cmd_stars(args):
    data = load_json(STARS, {}) or {}
    years = [args.year]
    if args.all:
        totals = parse_events(aoc_get("/events"))
        data["_totals"] = {str(y): n for y, n in totals.items()}
        folders = [int(d.name.split("_")[1]) for d in ROOT.glob("challenges_*") if d.name.split("_")[1].isdigit()]
        years = sorted({y for y, n in totals.items() if n > 0} | set(folders))
    for i, year in enumerate(years):
        if i:
            time.sleep(1)  # one page per second: be gentle with the AoC servers
        try:
            days = parse_calendar(aoc_get(f"/{year}"), year)
        except urllib.error.HTTPError as e:
            print(f"{year}: HTTP {e.code}")
            continue
        data[str(year)] = {str(d): n for d, n in sorted(days.items()) if n}
        data.setdefault("_totals", {})[str(year)] = sum(days.values())
        if not args.quiet:
            print(f"{year}  ★ {sum(days.values()):>2}")
    data["_at"] = time.time()
    save_json(STARS, data)


# ---------------------------------------------------------------- aoc p2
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
    fetch_puzzle(args.year, day)  # part 2 is visible now


# ---------------------------------------------------------------- VS Code extension
# The AoC helper extension (tools/vscode-aoc, installed with `aoc vscode`) watches
# .aoc/request.json: `aoc` writes a request, the extension acts on it and deletes
# the file. It also writes .aoc/extension.json every 20 s, so we know it's there.
def extension_alive():
    beat = load_json(ROOT / ".aoc" / "extension.json")
    return bool(beat) and time.time() * 1000 - beat.get("at", 0) < 60_000


def vscode_request(action, **data):
    if not extension_alive():
        return False
    request, tmp = ROOT / ".aoc" / "request.json", ROOT / ".aoc" / "request.tmp"
    tmp.write_text(json.dumps({"action": action, **data}))
    os.replace(tmp, request)  # appears all at once: never read half-written
    for _ in range(40):  # up to 2 s for the extension to take it
        time.sleep(0.05)
        if not request.exists():
            return True
    request.unlink(missing_ok=True)
    return False


def cmd_open(args):
    day = args.day or latest_day(args.year)
    if not day_dir(args.year, day).exists():
        sys.exit(f"day {day} doesn't exist yet: aoc new {day}")
    if not vscode_request("open", year=args.year, day=day):
        sys.exit("the VS Code extension isn't running: `aoc vscode` installs it")


CONTENT_TYPES = {".js": "application/javascript", ".json": "application/json", ".html": "text/html",
                 ".svg": "image/svg+xml", ".md": "text/markdown", ".vsixmanifest": "text/xml"}


def build_vsix(src, out):
    """A .vsix is a zip: the extension's files under extension/, plus two XML
    files describing it (same layout as Microsoft's `vsce package`)."""
    pkg = json.loads((src / "package.json").read_text(encoding="utf-8"))
    types = "".join(f'<Default Extension="{ext}" ContentType="{ct}"/>' for ext, ct in CONTENT_TYPES.items())
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{pkg['name']}" Version="{pkg['version']}" Publisher="{pkg['publisher']}" />
    <DisplayName>{html.escape(pkg['displayName'])}</DisplayName>
    <Description xml:space="preserve">{html.escape(pkg['description'])}</Description>
    <Tags></Tags>
    <Categories></Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{pkg['engines']['vscode']}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace" />
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
    </Properties>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
  </Assets>
</PackageManifest>
"""
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="utf-8"?>'
                   f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{types}</Types>')
        z.writestr("extension.vsixmanifest", manifest)
        for f in sorted(src.rglob("*")):
            if f.is_file():
                z.write(f, "extension/" + f.relative_to(src).as_posix())


def cmd_vscode(args):
    out = ROOT / ".aoc" / "aoc-helper.vsix"
    build_vsix(ROOT / "tools" / "vscode-aoc", out)
    code = shutil.which("code")
    if code is None:
        sys.exit("`code` not found. In VS Code: Ctrl+Shift+P > 'Shell Command: Install code command in PATH'")
    subprocess.run([code, "--install-extension", str(out), "--force"], check=True)
    print("Installed. In VS Code: Ctrl+Shift+P > 'Developer: Reload Window'")


# ---------------------------------------------------------------- local server
PORT = 8737


def server_running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/__aoc", timeout=0.3) as r:
            return r.read() == b"aoc"
    except OSError:
        return False


def ensure_server():
    """Start aoc.server in the background (detached: it outlives this command)."""
    if server_running():
        return True
    cmd = [sys.executable, "-m", "aoc.server", str(ROOT), str(PORT)]
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        try:  # `uv run` may hold us in a Windows job that dies with it: ask to leave it
            subprocess.Popen(cmd, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **quiet)
        except OSError:  # the job doesn't allow leaving
            subprocess.Popen(cmd, creationflags=flags, **quiet)
    else:
        subprocess.Popen(cmd, start_new_session=True, **quiet)
    for _ in range(30):  # up to 3 s for it to start listening
        time.sleep(0.1)
        if server_running():
            return True
    print(f"could not start the local server on port {PORT}")
    return False


def link(path):
    """A localhost link: Ctrl+click in VS Code's terminal opens the Integrated Browser."""
    return f"http://localhost:{PORT}{path}" if ensure_server() else None


def cmd_serve(args):
    if args.here:  # in this terminal, Ctrl+C to stop (if the background one keeps dying)
        print(f"server on http://localhost:{PORT}/  (Ctrl+C to stop)")
        subprocess.run([sys.executable, "-m", "aoc.server", str(ROOT), str(PORT)])
        return
    if args.stop:
        if server_running():
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/__stop", timeout=1).read()
            print("server stopped")
        else:
            print("server wasn't running")
        return
    if ensure_server():
        print(f"server on http://localhost:{PORT}/  (stop it with `aoc serve --stop`)")


# ---------------------------------------------------------------- aoc viz
def rebuild_viz(year, focus=None):
    """Regenerate viz/<year>/index.html. An Integrated Browser tab showing it
    reloads by itself (workbench.browser.autoReloadOnFileChange)."""
    import aocviz
    folder = ROOT / "viz" / str(year)
    if folder.exists():
        return aocviz.build(folder, focus=focus)
    return None


def server_ask(what, page):
    """Ask the local server something about a page (None if it can't answer)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/{what}?page={urllib.parse.quote(page)}", timeout=0.5) as r:
            return r.read().decode()
    except OSError:
        return None


def cmd_viz(args):
    index = rebuild_viz(args.year)
    if index is None:
        sys.exit(f"no replays for {args.year} yet: run a solution that uses aocviz first")
    if not args.browser and vscode_request("replays", year=args.year):
        return
    page = f"/viz/{args.year}/"
    url = link(page)
    if not args.browser:
        if url:
            print(f"replays: {url}")
        return
    if url and server_ask("__tabs", page) is None:  # a server from an older aoc: restart it
        server_ask("__stop", "")
        time.sleep(0.3)
        url = link(page)
    tabs = server_ask("__tabs", page) if url else None
    if tabs and tabs != "0":  # already open in the browser: point at it instead of opening another
        server_ask("__poke", page)
        print(f"the replays are already open in your browser: its tab title is flashing \u2605 here \u2605  ({url})")
        return
    import webbrowser
    print(f"replays: {url or index}")
    webbrowser.open(url or index.resolve().as_uri())


# ---------------------------------------------------------------- entry point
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

    p = sub.add_parser("input", help="download inputs (one day, or --all missing ones)")
    p.add_argument("day", type=int, nargs="?")
    p.add_argument("--all", action="store_true", help="every day of the year that has no input.txt")
    p.set_defaults(fn=cmd_input)

    p = sub.add_parser("open", help="lay VS Code out for a day (needs the extension)")
    p.add_argument("day", type=int, nargs="?")
    p.set_defaults(fn=cmd_open)

    p = sub.add_parser("vscode", help="install / update the VS Code extension")
    p.set_defaults(fn=cmd_vscode)

    p = sub.add_parser("serve", help="start the local page server (aoc starts it by itself when needed)")
    p.add_argument("--stop", action="store_true")
    p.add_argument("--here", action="store_true", help="run it in this terminal instead of the background")
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("puzzle", help="download the puzzle page and print its link")
    p.add_argument("day", type=int, nargs="?")
    p.add_argument("--browser", action="store_true", help="also open adventofcode.com in your browser")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(fn=cmd_puzzle)

    p = sub.add_parser("stars", help="fetch your stars from adventofcode.com (--all: every year)")
    p.add_argument("--all", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(fn=cmd_stars)

    p = sub.add_parser("submit", help="submit the answer of your last run (or the one given)")
    p.add_argument("answer", nargs="?")
    p.add_argument("-d", "--day", type=int)
    p.add_argument("-p", "--part", type=int, choices=[1, 2])
    p.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    p.set_defaults(fn=cmd_submit)

    p = sub.add_parser("p2", help="start part 2 by copying part 1")
    p.add_argument("day", type=int, nargs="?")
    p.set_defaults(fn=cmd_p2)

    p = sub.add_parser("viz", help="open the replays")
    p.add_argument("-b", "--browser", action="store_true", help="in your browser instead of VS Code (reuses a tab already open)")
    p.set_defaults(fn=cmd_viz)

    for stream in (sys.stdout, sys.stderr):  # a console that can't print ★ shows ? instead of crashing
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if os.name == "nt":
        os.system("")  # turns on ANSI colours in older Windows consoles
    args = ap.parse_args()
    args.fn(args)
