// AoC helper — the VS Code side of the `aoc` CLI.
//
// The CLI stays the engine (download, run, submit). This extension is the stage:
//   - it listens to .aoc/request.json, which `aoc` writes (open a day, show the puzzle, a verdict...)
//   - it shows .aoc/puzzle.html and viz/<year>/index.html as VS Code tabs, refreshed when the files change
//   - it adds a calendar view, a status bar, commands and shortcuts that type `aoc ...` in a terminal
// Plain Node + the VS Code API, no dependencies.
const vscode = require('vscode');
const fs = require('fs');
const path = require('path');
const { exec } = require('child_process');

let root = null;
let context = null;
const panels = {};          // 'puzzle' / 'replays' -> WebviewPanel
let replaysYear = null;     // the year the Replays tab shows
let recentDays = [];        // 'year-day' of the days opened, most recent last (only 2 keep their tabs)
let puzzleDay = null;       // {year, day} the Puzzle tab shows (null: the latest download, .aoc/puzzle.html)
let calendarView = null;    // the side bar calendar, when visible
let calYear = null;         // the year the calendar shows (‹ › arrows)
let verdictUntil = 0;       // while a verdict plays, a run doesn't take the stage
const bar = {};             // status bar items

// ------------------------------------------------------------------ helpers
const cfg = () => vscode.workspace.getConfiguration('aoc');
const aocPath = (...p) => path.join(root, '.aoc', ...p);
const readJson = (file, fallback) => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return fallback; } };
const listDir = dir => { try { return fs.readdirSync(dir); } catch { return []; } };

function defaultYear() {
  const now = new Date();
  return now.getMonth() === 11 ? now.getFullYear() : now.getFullYear() - 1;
}
function years() {
  return listDir(root).map(n => (n.match(/^challenges_(\d{4})$/) || [])[1]).filter(Boolean).map(Number).sort();
}
// every year worth showing in the calendar: your folders, plus any year where you have stars
function calendarYears() {
  const st = readJson(aocPath('stars.json'), {}), set = new Set(years());
  for (const [y, n] of Object.entries(st._totals || {})) if (n > 0) set.add(+y);
  set.add(currentYear());
  return [...set].sort((a, b) => a - b);
}
// 25 puzzles a year until 2024, 12 since 2025
const dayCount = y => (y >= 2025 ? 12 : 25);
function currentYear() {
  const ys = years(), d = defaultYear();
  return ys.includes(d) || !ys.length ? d : ys[ys.length - 1];
}
const dayDir = (y, d) => path.join(root, `challenges_${y}`, `${d}dec`);
function daysOf(y) {
  return listDir(path.join(root, `challenges_${y}`)).map(n => (n.match(/^(\d+)dec$/) || [])[1]).filter(Boolean).map(Number).sort((a, b) => a - b);
}
const PART_NAMES = {
  1: d => [`${d}dec.py`, `${d}dec1.py`, 'chal.py', 'challenge.py'],
  2: d => [`${d}decp2.py`, `${d}dec2.py`, 'chal2.py', 'challenge2.py'],
};
function partFile(y, d, p) {
  for (const n of PART_NAMES[p](d)) { const f = path.join(dayDir(y, d), n); if (fs.existsSync(f)) return f; }
  return null;
}
// which year / day / part a file belongs to (challenges_2026/4dec/4decp2.py -> 2026, 4, 2)
function fromFile(file) {
  const m = file && file.match(/challenges_(\d{4})[\\/](\d+)dec[\\/]([^\\/]+)$/);
  if (!m) return null;
  const year = +m[1], day = +m[2], name = m[3];
  const part = PART_NAMES[2](day).includes(name) ? 2 : name.endsWith('.py') ? 1 : (partFile(year, day, 2) ? 2 : 1);
  return { year, day, part, name };
}
// what the commands act on: the file being edited, else the latest day
function target() {
  const e = vscode.window.activeTextEditor, t = e && fromFile(e.document.uri.fsPath);
  if (t) return t;
  const y = currentYear(), ds = daysOf(y);
  if (!ds.length) return null;
  const d = ds[ds.length - 1];
  return { year: y, day: d, part: partFile(y, d, 2) ? 2 : 1 };
}
// puzzles unlock at midnight US Eastern = 05:00 UTC
const unlockAt = (y, d) => Date.UTC(y, 11, d, 5, 0, 0);
function nextUnlock(now = Date.now()) {
  const y = new Date(now).getUTCFullYear(), n = dayCount(y);
  for (let d = 1; d <= n; d++) if (unlockAt(y, d) > now) return { year: y, day: d, at: unlockAt(y, d) };
  return null;
}
// stars per day: { 3: 2, 4: 1 }. From adventofcode.com (`aoc stars` -> .aoc/stars.json)
// and from `aoc submit` (.aoc/answers.json), whichever knows more.
function stars(year) {
  const out = {}, add = (d, n) => { out[d] = Math.max(out[d] || 0, n); };
  for (const [d, n] of Object.entries(readJson(aocPath('stars.json'), {})[year] || {})) add(+d, +n);
  for (const [k, v] of Object.entries(readJson(aocPath('answers.json'), {}))) {
    const [y, d, p] = k.split('-').map(Number);
    if (y === year && v && v.correct) add(d, p);
  }
  return out;
}
// ask the CLI to read your stars on adventofcode.com, silently, then redraw
let fetching = false;
function refreshStars(all) {
  const file = aocPath('stars.json'), data = readJson(file, null);
  if (fetching || !fs.existsSync(path.join(root, '.aoc_session'))) return;
  if (!all && data && Date.now() / 1000 - (data._at || 0) < 3600) return;  // at most once an hour
  fetching = true;
  exec(`${cfg().get('command', 'uv run aoc')} -y ${currentYear()} stars --quiet${all || !data ? ' --all' : ''}`,
       { cwd: root, windowsHide: true }, () => { fetching = false; refresh(); });
}

// ------------------------------------------------------------------ terminal
function terminal() {
  return vscode.window.terminals.find(t => t.name === 'aoc') || vscode.window.createTerminal({ name: 'aoc', cwd: root });
}
function aoc(args, focus = false) {
  const t = terminal();
  t.show(!focus);  // show(preserveFocus)
  t.sendText(`${cfg().get('command', 'uv run aoc')} ${args}`);
}

// ------------------------------------------------------------------ layout
// left: code | right top: Puzzle / Replays tabs | right bottom: ex.txt / input.txt ; terminal below
async function layout() {
  await vscode.commands.executeCommand('vscode.setEditorLayout', {
    orientation: 0,
    groups: [{ size: 0.56 }, { size: 0.44, groups: [{ size: 0.64 }, { size: 0.36 }] }],
  });
}
// close the tabs of every day except this one and the one opened just before it
// (never a tab with unsaved changes, never a pinned one, never a file outside challenges_*)
async function trimDayTabs(year, day) {
  const key = `${year}-${day}`;
  if (!recentDays.length) {  // first time: the day you were on counts as the previous one
    const e = vscode.window.activeTextEditor, t = e && fromFile(e.document.uri.fsPath);
    if (t) recentDays.push(`${t.year}-${t.day}`);
  }
  recentDays = recentDays.filter(k => k !== key).concat(key).slice(-2);
  if (!vscode.window.tabGroups) return;  // VS Code older than 1.67
  const stale = [];
  for (const group of vscode.window.tabGroups.all) for (const tab of group.tabs) {
    const uri = tab.input && tab.input.uri, t = uri && fromFile(uri.fsPath);
    if (t && !recentDays.includes(`${t.year}-${t.day}`) && !tab.isDirty && !tab.isPinned) stale.push(tab);
  }
  if (stale.length) await vscode.window.tabGroups.close(stale, true);
}
async function openDay(year, day, part) {
  const dir = dayDir(year, day);
  if (!fs.existsSync(dir)) return aoc(`-y ${year} new ${day}`);
  if (part === 2 && !partFile(year, day, 2)) {
    if ((stars(year)[day] || 0) < 1) return vscode.window.showInformationMessage(`Day ${day}: solve part one first.`);
    aoc(`-y ${year} p2 ${day}`);  // create it, then open it once the file appears
    for (let i = 0; i < 40 && !partFile(year, day, 2); i++) await new Promise(r => setTimeout(r, 250));
    if (!partFile(year, day, 2)) return;
  }
  await layout();
  const show = (file, column, focus) => fs.existsSync(file) && vscode.window.showTextDocument(
    vscode.Uri.file(file), { viewColumn: column, preview: false, preserveFocus: !focus });
  await show(path.join(dir, 'input.txt'), vscode.ViewColumn.Three);
  await show(path.join(dir, 'ex.txt'), vscode.ViewColumn.Three);
  showPuzzleOf(year, day);
  terminal().show(true);
  const code = part === 1 ? partFile(year, day, 1) : partFile(year, day, 2) || partFile(year, day, 1);
  if (code) await show(code, vscode.ViewColumn.One, true);
  await trimDayTabs(year, day);
  refresh();
}

// ------------------------------------------------------------------ Puzzle / Replays tabs
const PANELS = {
  puzzle: { title: '★ Puzzle', file: () => (puzzleDay && fs.existsSync(cachedPuzzle(puzzleDay))) ? cachedPuzzle(puzzleDay) : aocPath('puzzle.html'),
            empty: 'No puzzle yet: <code>aoc new</code> or <code>aoc puzzle</code>.' },
  replays: { title: '◆ Replays', file: () => path.join(root, 'viz', String(replaysYear || currentYear()), 'index.html'),
             empty: 'No replays yet: run a solution that uses aocviz.' },
};
const cachedPuzzle = ({ year, day }) => aocPath('puzzles', `${year}-${String(day).padStart(2, '0')}.html`);
// show a given day in the Puzzle tab: from the cache, downloading it first (silently) when
// it's missing, or when it predates part one being solved (part two isn't in it then)
let puzzleFetch = null;
function showPuzzleOf(year, day) {
  puzzleDay = { year, day };
  const file = cachedPuzzle(puzzleDay);
  const stale = !fs.existsSync(file) || ((stars(year)[day] || 0) >= 1 && !fs.readFileSync(file, 'utf8').includes('id="part2"'));
  showPanel('puzzle', false);
  render('puzzle');
  if (stale && puzzleFetch !== `${year}-${day}`) {
    puzzleFetch = `${year}-${day}`;
    exec(`${cfg().get('command', 'uv run aoc')} -y ${year} puzzle ${day} --quiet`, { cwd: root, windowsHide: true },
         () => { puzzleFetch = null; render('puzzle'); });
  }
}
function showPanel(kind, focus) {
  let p = panels[kind];
  if (p) { p.reveal(undefined, !focus); return p; }
  p = vscode.window.createWebviewPanel(`aoc.${kind}`, PANELS[kind].title,
    { viewColumn: vscode.ViewColumn.Two, preserveFocus: !focus },
    { enableScripts: true, retainContextWhenHidden: true });
  p.onDidDispose(() => { delete panels[kind]; });
  p.webview.onDidReceiveMessage(saveExport);
  panels[kind] = p;
  render(kind);
  return p;
}
function render(kind) {
  const p = panels[kind];
  if (!p) return;
  const file = PANELS[kind].file();
  if (kind === 'puzzle') p.title = puzzleDay ? `★ Day ${puzzleDay.day}` : PANELS.puzzle.title;
  p.webview.html = fs.existsSync(file) ? fs.readFileSync(file, 'utf8')
    : `<body style="background:#0d0e12;color:#8a8478;font:14px monospace;display:grid;place-items:center;height:90vh">${PANELS[kind].empty}</body>`;
}
// PNG / video from the player: webviews can't download, they hand the file over
async function saveExport(msg) {
  if (msg && msg.type === 'browser') return vscode.commands.executeCommand('aoc.replaysBrowser');
  if (!msg || msg.type !== 'save') return;
  const dir = path.join(root, 'viz', String(replaysYear || currentYear()), 'exports');
  fs.mkdirSync(dir, { recursive: true });
  const file = path.join(dir, path.basename(msg.name));
  fs.writeFileSync(file, Buffer.from(msg.data, 'base64'));
  const pick = await vscode.window.showInformationMessage(`Saved ${path.relative(root, file)}`, 'Show in folder');
  if (pick) vscode.commands.executeCommand('revealFileInOS', vscode.Uri.file(file));
}

// ------------------------------------------------------------------ requests from the CLI
async function handleRequest() {
  const file = aocPath('request.json');
  let req;
  try { req = JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return; }
  try { fs.unlinkSync(file); } catch { /* handled already */ }  // deleting it = acknowledging it
  if (req.action === 'open') await openDay(+req.year, +req.day);
  else if (req.action === 'puzzle') { puzzleDay = null; showPanel('puzzle', false); render('puzzle'); }
  else if (req.action === 'replays') { replaysYear = req.year || replaysYear; showPanel('replays', false); render('replays'); }
  else if (req.action === 'verdict') onVerdict(req);
}
async function onVerdict(v) {
  if (v.status === 'correct' && v.first) {  // first try: fireworks first, the verdict after
    verdictUntil = Date.now() + 30000;
    try { await fireworks(v); } catch { /* the show must not break the verdict */ }
  }
  verdictUntil = Date.now() + 9000;
  puzzleDay = null;  // the overlay lives in .aoc/puzzle.html, not in the cached copy
  showPanel('puzzle', false);
  render('puzzle');  // the page reloads into the full-screen verdict
  flash(v.status === 'correct' ? 'statusBarItem.warningBackground' : 'statusBarItem.errorBackground');
  refresh({ type: v.status === 'correct' ? 'star' : 'miss', day: +v.day, part: +v.part, year: +v.year });
  if (v.status === 'correct' && +v.part === 1 && !partFile(+v.year, +v.day, 2)) {
    setTimeout(async () => {
      const go = await vscode.window.showInformationMessage(`★ Day ${v.day} part one solved. Start part two?`, 'Start part 2');
      if (go) aoc(`-y ${v.year} p2 ${v.day}`);
    }, 2500);
  }
}

// ------------------------------------------------------------------ status bar
function makeBar() {
  const item = (prio, command, tooltip) => {
    const it = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, prio);
    it.command = command; it.tooltip = tooltip; context.subscriptions.push(it); return it;
  };
  bar.stars = item(105, 'aoc.calendar.focus', 'Your stars this year — open the calendar');
  bar.day = item(104, 'aoc.openDay', 'Open a day in the AoC layout');
  bar.answer = item(103, 'aoc.submit', 'Submit this answer');
  bar.clock = item(102, 'aoc.newDay', 'Time until the next puzzle unlocks');
  bar.auto = item(101, 'aoc.toggleRunOnSave', 'Run the example on every save');
}
function flash(color) {
  for (const it of [bar.stars, bar.answer]) it.backgroundColor = new vscode.ThemeColor(color);
  setTimeout(() => { for (const it of [bar.stars, bar.answer]) it.backgroundColor = undefined; }, 4000);
}
const hms = ms => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; };
function updateBar() {
  const t = target(), y = t ? t.year : currentYear(), st = stars(y);
  const count = Object.values(st).reduce((n, k) => n + k, 0);
  bar.stars.text = `$(star-full) ${count}`; bar.stars.show();
  if (t) { bar.day.text = `AoC ${t.year} · Day ${t.day} · Part ${t.part}`; bar.day.show(); } else bar.day.hide();
  const last = readJson(aocPath('last_run.json'), null);
  const solved = last && (st[last.day] || 0) >= last.part;
  if (last && last.year === y) {
    bar.answer.text = solved ? `$(pass-filled) ${last.answer}` : `$(rocket) ${last.answer}  Submit`;
    bar.answer.tooltip = solved ? `Day ${last.day} part ${last.part}: solved` : `Submit ${last.answer} for day ${last.day} part ${last.part}`;
    bar.answer.show();
  } else bar.answer.hide();
  updateClock();
  bar.auto.text = cfg().get('runOnSave') ? '$(sync) example on save' : '$(sync-ignored) example on save';
  bar.auto.show();
}
let lastNext = null;
function updateClock() {
  const n = nextUnlock();
  if (n) { bar.clock.text = `$(watch) Day ${n.day} in ${hms(n.at - Date.now())}`; bar.clock.show(); } else bar.clock.hide();
  // the moment a day unlocks (record the new state first: refresh() comes back here)
  const unlocked = lastNext && (!n || n.day !== lastNext.day) && Date.now() - lastNext.at < 60000 ? lastNext : null;
  lastNext = n;
  if (unlocked) {
    refresh({ type: 'unlock', day: unlocked.day, year: unlocked.year });
    vscode.window.showInformationMessage(`🎄 Day ${unlocked.day} is open`, 'Start').then(go => { if (go) aoc(`-y ${unlocked.year} new ${unlocked.day}`); });
  }
}

// ------------------------------------------------------------------ calendar view
// what the calendar's buttons show: the answer waiting to be submitted, part 2 or not
function actionState() {
  const t = target(), last = readJson(aocPath('last_run.json'), null);
  const st = last ? stars(last.year) : {};
  const pending = last && (st[last.day] || 0) < last.part ? last.answer : null;
  return {
    day: t ? t.day : null, part: t ? t.part : null, answer: pending,
    part2: !!(t && t.part === 1 && (stars(t.year)[t.day] || 0) >= 1 && !partFile(t.year, t.day, 2)),
  };
}
function calendarData() {
  const all = calendarYears(), y = all.includes(calYear) ? calYear : currentYear();
  const n = dayCount(y), st = stars(y), have = new Set(daysOf(y)), now = Date.now();
  const next = nextUnlock(now);
  const t = target();
  return {
    type: 'data', year: y, years: all, now,
    next: next && next.year === y ? { day: next.day, at: next.at } : null,
    current: t && t.year === y ? t.day : null,
    actions: actionState(),
    days: Array.from({ length: n }, (_, i) => {
      const d = i + 1;
      return { day: d, stars: st[d] || 0, exists: have.has(d), open: unlockAt(y, d) <= now,
               p1: have.has(d) && !!partFile(y, d, 1), p2: have.has(d) && !!partFile(y, d, 2) };
    }),
  };
}
class Calendar {
  resolveWebviewView(view) {
    calendarView = view;
    view.webview.options = { enableScripts: true };
    view.webview.html = fs.readFileSync(path.join(context.extensionPath, 'media', 'calendar.html'), 'utf8');
    view.webview.onDidReceiveMessage(m => {
      if (m.type === 'ready') { view.webview.postMessage(calendarData()); refreshStars(false); }
      else if (m.type === 'year') { calYear = m.year; view.webview.postMessage(calendarData()); }
      else if (m.type === 'sync') refreshStars(true);
      else if (m.type === 'cmd' && /^aoc\.\w+$/.test(m.id)) vscode.commands.executeCommand(m.id);
      else if (m.type === 'open') openDay(m.year, m.day, m.part);
    });
    view.onDidDispose(() => { calendarView = null; });
  }
}
function refresh(event) {
  updateBar();
  if (calendarView) {
    calendarView.webview.postMessage(calendarData());
    if (event) calendarView.webview.postMessage({ ...event, kind: event.type, type: 'event' });
  }
}

// ------------------------------------------------------------------ ✦
// memes/ at the root of the repo: a random one in a new tab next to the puzzle,
// never the same twice until they've all been seen. Click it for another.
const MEME_EXT = /\.(png|jpe?g|gif|webp|svg|avif|webm)$/i;
function nextMeme() {
  const dir = path.join(root, 'memes');
  let files = [];
  try { files = fs.readdirSync(dir).filter(f => MEME_EXT.test(f)).sort(); } catch { /* no folder yet */ }
  if (!files.length) return null;
  let bag = (context.workspaceState.get('aoc.memeBag') || []).filter(f => files.includes(f));
  if (!bag.length) {  // a fresh shuffled round
    bag = files.slice();
    for (let i = bag.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [bag[i], bag[j]] = [bag[j], bag[i]]; }
  }
  const f = bag.shift();
  context.workspaceState.update('aoc.memeBag', bag);
  return path.join(dir, f);
}
function memeHtml(webview, file) {
  const src = webview.asWebviewUri(vscode.Uri.file(file));
  const media = /\.webm$/i.test(file)
    ? `<video src="${src}" autoplay loop playsinline></video>`
    : `<img src="${src}" alt="">`;
  return `<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${webview.cspSource}; media-src ${webview.cspSource}; style-src 'unsafe-inline'; script-src 'unsafe-inline';">
<style>
  html,body{margin:0;height:100%;background:radial-gradient(ellipse at center,#1b1a17 0%,#0d0d0c 70%);overflow:hidden;cursor:pointer}
  body{display:grid;place-items:center}
  img,video{max-width:92vw;max-height:88vh;border-radius:10px;box-shadow:0 30px 80px rgba(0,0,0,.6),0 0 0 1px rgba(255,255,255,.06);
    animation:in .55s cubic-bezier(.2,1.4,.4,1) both}
  @keyframes in{from{opacity:0;transform:scale(.86) rotate(-2deg)}to{opacity:1;transform:none}}
  .hint{position:fixed;bottom:14px;left:0;right:0;text-align:center;font:11px/1 ui-monospace,monospace;letter-spacing:.2em;
    color:#d8b25a;opacity:0;animation:hint 4s 1.2s both}
  @keyframes hint{0%,100%{opacity:0}20%,70%{opacity:.55}}
</style></head><body>${media}<div class="hint">\u2726 CLICK FOR ANOTHER \u2726</div>
<script>const vs = acquireVsCodeApi(); document.body.onclick = () => vs.postMessage({ type: 'again' });</script>
</body></html>`;
}
let surprise = null;  // the meme a run opened by itself: the next run closes it
function showMeme(opts = {}) {
  const file = nextMeme();
  if (!file) return opts.quiet ? null : vscode.window.showInformationMessage('\u2726 Put some images in a memes/ folder at the root of the repo.');
  const dir = path.join(root, 'memes');
  const p = vscode.window.createWebviewPanel('aoc.meme', '\u2726', { viewColumn: vscode.ViewColumn.Two, preserveFocus: !!opts.quiet },
    { enableScripts: true, localResourceRoots: [vscode.Uri.file(dir)] });
  p.iconPath = vscode.Uri.file(path.join(context.extensionPath, 'media', 'star.svg'));
  p.webview.html = memeHtml(p.webview, file);
  p.webview.onDidReceiveMessage(m => { if (m && m.type === 'again') { const f = nextMeme(); if (f) p.webview.html = memeHtml(p.webview, f); } });
  return p;
}
// after each run: now and then a meme pops up (without taking the focus); the next run takes it away
function memeOnRun() {
  if (surprise) { surprise.dispose(); return; }
  if (Date.now() < verdictUntil || Math.random() >= cfg().get('memeChance', 0.1)) return;
  surprise = showMeme({ quiet: true });
  if (surprise) surprise.onDidDispose(() => { surprise = null; });
}

// ------------------------------------------------------------------ ★ first try
// a right answer on the first submit: the editor area is taken over, your code (as it was on
// screen) is blown apart by fireworks, then flies back into place. 1 in 20: the legendary version.
function codeOnScreen(max = 90) {
  const ed = vscode.window.activeTextEditor || vscode.window.visibleTextEditors.find(e => e.document.fileName.endsWith('.py'));
  if (!ed) return { lines: [], first: 0, editor: null };
  const r = ed.visibleRanges[0], first = r ? r.start.line : 0, doc = ed.document, lines = [];
  for (let i = first; i < Math.min(doc.lineCount, first + max); i++) lines.push(doc.lineAt(i).text.replace(/\t/g, '    '));
  return { lines, first, editor: ed };
}
function editorFont() {
  const e = vscode.workspace.getConfiguration('editor');
  return { fontFamily: e.get('fontFamily'), fontSize: e.get('fontSize'), lineHeight: e.get('lineHeight') };
}
async function takeover(id, title, htmlFile, column, onMsg, maximize = true) {
  const p = vscode.window.createWebviewPanel(id, title, { viewColumn: column || vscode.ViewColumn.One, preserveFocus: false },
    { enableScripts: true, retainContextWhenHidden: true });
  p.iconPath = vscode.Uri.file(path.join(context.extensionPath, 'media', 'star.svg'));
  p.webview.html = fs.readFileSync(path.join(context.extensionPath, 'media', htmlFile), 'utf8');
  let maxed = false;
  if (maximize) { try { await vscode.commands.executeCommand('workbench.action.toggleMaximizeEditorGroup'); maxed = true; } catch { /* older VS Code */ } }
  p.webview.onDidReceiveMessage(m => onMsg(m, p));
  p.reveal(p.viewColumn, false);  // focus the webview so keys reach it straight away
  return new Promise(done => p.onDidDispose(async () => {
    if (maxed) { try { await vscode.commands.executeCommand('workbench.action.toggleMaximizeEditorGroup'); } catch { /* */ } }
    if (maxed) { try { await layout(); } catch { /* */ } }
    done();
  }));
}
// webviews can't play sound unless clicked: the page renders the soundtrack, the system plays it
function playWav(b64, ready) {
  const file = path.join(require('os').tmpdir(), `aoc-fireworks-${process.pid}.wav`);
  fs.writeFileSync(file, Buffer.from(b64, 'base64'));
  const { spawn } = require('child_process');
  let proc = null;
  try {
    if (process.platform === 'win32') {
      // load first, say "ready", wait for the go: the picture and the sound start together
      const ps = `$p = New-Object System.Media.SoundPlayer '${file.replace(/'/g, "''")}'; $p.Load(); [Console]::Out.WriteLine('ready'); [Console]::Out.Flush(); [void][Console]::In.ReadLine(); $p.PlaySync()`;
      proc = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', ps], { windowsHide: true });
      let said = false;
      proc.stdout.on('data', d => { if (!said && String(d).includes('ready')) { said = true; proc.stdin.write('\n'); ready(); } });
    } else {
      proc = spawn(process.platform === 'darwin' ? 'afplay' : 'paplay', [file]);
      ready();
    }
    proc.on('error', () => ready());
  } catch { ready(); }
  return () => { try { proc && proc.kill(); } catch { /* already over */ } };
}
async function fireworks(v) {
  const { editor } = codeOnScreen();
  const mega = Math.random() < 0.05;
  let stopSound = () => {};
  await takeover('aoc.fireworks', '\u2605', 'fireworks.html', editor ? editor.viewColumn : vscode.ViewColumn.One, (m, p) => {
    if (m.type === 'ready') p.webview.postMessage({ type: 'go', answer: v.answer, day: +v.day, part: +v.part, mega });
    else if (m.type === 'audio') { stopSound = playWav(m.data, () => p.webview.postMessage({ type: 'start' })); p.onDidDispose(() => stopSound()); }
    else if (m.type === 'done') p.dispose();
  });
}

// ------------------------------------------------------------------ your code is the level
// The game draws your code exactly as the editor does: the active colour theme's own token colours,
// your font, size, line height, the same lines on screen. Then you shoot it.
function readJsonc(file) {
  const txt = fs.readFileSync(file, 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:"'\\])\/\/.*$/gm, '$1').replace(/,(\s*[}\]])/g, '$1');
  return JSON.parse(txt);
}
function loadTheme(file, seen = new Set()) {  // follows "include", later files override earlier ones
  if (seen.has(file)) return { colors: {}, tokenColors: [] };
  seen.add(file);
  let t; try { t = readJsonc(file); } catch { return { colors: {}, tokenColors: [] }; }
  const base = t.include ? loadTheme(path.join(path.dirname(file), t.include), seen) : { colors: {}, tokenColors: [] };
  let tc = t.tokenColors || [];
  if (typeof tc === 'string') { try { tc = loadTheme(path.join(path.dirname(file), tc), seen).tokenColors; } catch { tc = []; } }
  return { colors: { ...base.colors, ...(t.colors || {}) }, tokenColors: [...base.tokenColors, ...tc], type: t.type || base.type };
}
function themeInfo() {
  const name = vscode.workspace.getConfiguration('workbench').get('colorTheme');
  for (const ext of vscode.extensions.all) {
    for (const t of ((ext.packageJSON.contributes || {}).themes || [])) {
      if (t.id === name || t.label === name) return loadTheme(path.join(ext.extensionPath, t.path));
    }
  }
  return { colors: {}, tokenColors: [] };
}
function scopeColor(theme, scope, fallback) {  // the most specific rule whose scope is a prefix of ours
  let best = null, bestLen = -1;
  for (const r of theme.tokenColors) {
    if (!r.settings || !r.settings.foreground) continue;
    const scopes = Array.isArray(r.scope) ? r.scope : String(r.scope || '').split(',');
    for (let sc of scopes) {
      sc = sc.trim(); if (!sc || sc.includes(' ')) continue;  // no descendant selectors
      if ((scope === sc || scope.startsWith(sc + '.')) && sc.length >= bestLen) { best = r.settings.foreground; bestLen = sc.length; }
    }
  }
  return best || fallback;
}
function gameTheme() {
  const th = themeInfo(), c = th.colors, fg = c['editor.foreground'] || '#d4d4d4';
  const tok = {
    comment: scopeColor(th, 'comment.line.number-sign.python', '#6a9955'),
    string: scopeColor(th, 'string.quoted.double.python', '#ce9178'),
    number: scopeColor(th, 'constant.numeric.dec.python', '#b5cea8'),
    control: scopeColor(th, 'keyword.control.flow.python', '#c586c0'),
    import: scopeColor(th, 'keyword.control.import.python', '#c586c0'),
    storage: scopeColor(th, 'storage.type.function.python', '#569cd6'),
    logical: scopeColor(th, 'keyword.operator.logical.python', '#569cd6'),
    constant: scopeColor(th, 'constant.language.python', '#569cd6'),
    funcName: scopeColor(th, 'entity.name.function.python', '#dcdcaa'),
    builtin: scopeColor(th, 'support.function.builtin.python', '#dcdcaa'),
    klass: scopeColor(th, 'entity.name.type.class.python', '#4ec9b0'),
    variable: scopeColor(th, 'variable.other.python', scopeColor(th, 'variable', '#9cdcfe')),
    param: scopeColor(th, 'variable.parameter.function.language.python', '#9cdcfe'),
    operator: scopeColor(th, 'keyword.operator.python', fg),
  };
  return { bg: c['editor.background'] || '#1e1e1e', fg, lineNo: c['editorLineNumber.foreground'] || '#858585',
    lineNoActive: c['editorLineNumber.activeForeground'] || '#c6c6c6', dark: th.type !== 'light', tok };
}
function editorLook() {
  const e = vscode.workspace.getConfiguration('editor');
  const fontSize = e.get('fontSize') || 14, lh = e.get('lineHeight') || 0;
  return {
    fontFamily: e.get('fontFamily'), fontSize, fontWeight: e.get('fontWeight') || 'normal', letterSpacing: e.get('letterSpacing') || 0,
    // VS Code: 0 = automatic (about 1.35 x the size, rounded), < 8 = a multiple of the size
    lineHeight: lh === 0 ? Math.round(fontSize * 1.35) : lh < 8 ? Math.round(fontSize * lh) : lh,
    lineNumbers: e.get('lineNumbers') !== 'off', glyphMargin: e.get('glyphMargin') !== false, folding: e.get('folding') !== false,
    minChars: e.get('lineNumbersMinChars') || 5, decorations: 10,
    breadcrumbs: vscode.workspace.getConfiguration('breadcrumbs').get('enabled') !== false,
  };
}
let lastActivity = Date.now(), gameBar = null, gameOpen = false, idleFired = false;
async function playCode(auto) {
  if (gameBar) gameBar.hide();
  if (gameOpen) return;
  const { editor } = codeOnScreen();
  if (!editor) return vscode.window.showInformationMessage('\u2726 Open a file first: it becomes the level.');
  const doc = editor.document, lines = [];
  for (let i = 0; i < doc.lineCount; i++) lines.push(doc.lineAt(i).text);
  const file = path.basename(doc.fileName), key = 'aoc.score.' + doc.fileName;
  const first = editor.visibleRanges[0] ? editor.visibleRanges[0].start.line : 0, cursor = editor.selection.active.line;
  let theme; try { theme = gameTheme(); } catch { theme = null; }
  // a tab in the same group, no maximize: it opens right where your code was, at the same place
  gameOpen = true;
  try { await takeover('aoc.game', file, 'game.html', editor.viewColumn, (m, p) => {
    if (m.type === 'ready') p.webview.postMessage({ type: 'level', lines, file, first, cursor, look: editorLook(), theme, wait: auto === true,
      tune: { difficulty: cfg().get('game.difficulty', 'normal'), ...(cfg().get('game.tuning') || {}) },
      best: context.workspaceState.get(key) || null });
    else if (m.type === 'best') context.workspaceState.update(key, m.score);
    else if (m.type === 'close') p.dispose();
  }, false); } finally { gameOpen = false; }
  lastActivity = Date.now();
}
// after a few quiet minutes (aoc.game.idleMinutes) the game opens by itself, paused until you press a key
// (the 🚀 in the status bar stays as a manual way in)
function idleInvite() {
  if (!gameBar) { gameBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, -1000);
    gameBar.text = '$(rocket)'; gameBar.tooltip = 'your code is a level'; gameBar.command = 'aoc.play'; context.subscriptions.push(gameBar); }
  const mins = cfg().get('game.idleMinutes', 10);  // 0 = never
  const idle = mins > 0 && Date.now() - lastActivity > mins * 60 * 1000;
  if (idle) gameBar.show(); else { gameBar.hide(); idleFired = false; }
  if (idle && !idleFired && !gameOpen && codeOnScreen().editor) { idleFired = true; playCode(true); }
}

// ------------------------------------------------------------------ commands
function registerCommands() {
  const cmd = (id, fn) => context.subscriptions.push(vscode.commands.registerCommand(id, fn));
  cmd('aoc.meme', () => showMeme());
  cmd('aoc.play', playCode);
  cmd('aoc.fireworks', () => fireworks({ day: 1, part: 1, answer: '1844' }));
  const need = () => { const t = target(); if (!t) vscode.window.showInformationMessage('No day yet: AoC: New day'); return t; };
  cmd('aoc.run', () => { const t = need(); if (t) aoc(`-y ${t.year} run ${t.day} ${t.part}`); });
  cmd('aoc.runExample', () => { const t = need(); if (t) aoc(`-y ${t.year} run ${t.day} ${t.part} -e`); });
  cmd('aoc.submit', async () => {
    const last = readJson(aocPath('last_run.json'), null);
    if (!last) return vscode.window.showInformationMessage('Nothing to submit yet: run a solution on the real input first.');
    const ok = await vscode.window.showInformationMessage(
      `Submit ${last.answer} for ${last.year} day ${last.day}, part ${last.part}?`, { modal: true }, 'Submit');
    if (ok) aoc(`-y ${last.year} submit -d ${last.day} -p ${last.part} --yes`);
  });
  cmd('aoc.newDay', async () => {
    const y = currentYear(), ds = daysOf(y), next = nextUnlock();
    const guess = next && next.year === y ? Math.max(1, next.day - 1) : (ds.length ? ds[ds.length - 1] + 1 : 1);
    const day = await vscode.window.showInputBox({ prompt: `New day (${y})`, value: String(guess), validateInput: v => /^\d+$/.test(v) ? null : 'a day number' });
    if (day) aoc(`-y ${y} new ${day}`);
  });
  cmd('aoc.openDay', async () => {
    const y = currentYear(), ds = daysOf(y);
    if (!ds.length) return vscode.commands.executeCommand('aoc.newDay');
    const pick = await vscode.window.showQuickPick(ds.slice().reverse().map(d => ({ label: `Day ${d}`, day: d })), { placeHolder: `Open a day of ${y}` });
    if (pick) openDay(y, pick.day);
  });
  cmd('aoc.part2', () => { const t = need(); if (t) aoc(`-y ${t.year} p2 ${t.day}`); });
  cmd('aoc.puzzle', () => showPanel('puzzle', true));
  cmd('aoc.replays', () => showPanel('replays', true));
  cmd('aoc.replaysBrowser', () => aoc(`-y ${replaysYear || currentYear()} viz --browser`));  // reuses a tab already open
  cmd('aoc.toggleRunOnSave', async () => {
    await cfg().update('runOnSave', !cfg().get('runOnSave'), vscode.ConfigurationTarget.Workspace);
    updateBar();
  });
}

// ------------------------------------------------------------------ watchers
function watch(pattern, fn) {
  const w = vscode.workspace.createFileSystemWatcher(new vscode.RelativePattern(root, pattern));
  w.onDidCreate(fn); w.onDidChange(fn);
  context.subscriptions.push(w);
}
function registerWatchers() {
  watch('.aoc/request.json', () => handleRequest().catch(e => vscode.window.showErrorMessage('aoc: ' + e.message)));
  watch('.aoc/puzzle.html', () => render('puzzle'));
  watch('.aoc/puzzles/*.html', () => render('puzzle'));
  watch('.aoc/{last_run,answers,stars}.json', () => refresh());
  watch('challenges_*/*dec/*.py', () => refresh());
  // a run rebuilt the replays page: refresh it and bring it forward (unless a verdict is playing)
  let timer = null;
  watch('viz/*/index.html', uri => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      replaysYear = +path.basename(path.dirname(uri.fsPath));
      if (Date.now() > verdictUntil) showPanel('replays', false);
      render('replays');
      memeOnRun();
    }, 200);
  });
  // example on save
  context.subscriptions.push(vscode.workspace.onDidSaveTextDocument(doc => {
    if (!cfg().get('runOnSave')) return;
    const t = fromFile(doc.uri.fsPath);
    if (t && (t.name.endsWith('.py') || t.name === 'ex.txt')) aoc(`-y ${t.year} run ${t.day} ${t.part} -e`);
  }));
  context.subscriptions.push(vscode.window.onDidChangeActiveTextEditor(() => refresh()));
  // activity: typing, saving, switching files (for the idle invitation)
  const busy = () => { lastActivity = Date.now(); idleFired = false; if (gameBar) gameBar.hide(); };
  context.subscriptions.push(vscode.workspace.onDidChangeTextDocument(busy), vscode.workspace.onDidSaveTextDocument(busy),
    vscode.window.onDidChangeActiveTextEditor(busy));
}

// ------------------------------------------------------------------ entry points
function activate(ctx) {
  const folder = vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders[0];
  if (!folder) return;
  root = folder.uri.fsPath;
  context = ctx;
  fs.mkdirSync(aocPath(), { recursive: true });
  // heartbeat: tells `aoc` an extension is listening (it won't wait for nothing otherwise)
  const beat = () => { try { fs.writeFileSync(aocPath('extension.json'), JSON.stringify({ pid: process.pid, at: Date.now() })); } catch { /* read-only? */ } };
  beat();
  const timers = [setInterval(beat, 20000), setInterval(updateClock, 1000), setInterval(() => idleInvite(), 15000)];
  ctx.subscriptions.push({ dispose: () => timers.forEach(clearInterval) });

  makeBar();
  registerCommands();
  registerWatchers();
  ctx.subscriptions.push(vscode.window.registerWebviewViewProvider('aoc.calendar', new Calendar()));
  updateBar();
  refreshStars(false);  // your real stars, from adventofcode.com
  timers.push(setInterval(() => refreshStars(false), 3600 * 1000));
  handleRequest();  // a request written while VS Code was starting
}
function deactivate() { try { fs.unlinkSync(aocPath('extension.json')); } catch { /* gone */ } }
module.exports = { activate, deactivate, _internals: { fromFile, nextUnlock, stars, calendarData, target } };
