#!/usr/bin/env python3
"""Measure Verbatim on a synthetic archive of realistic size.

Writes 2,000 invented conversations in the three real formats (a claude.ai export, a ChatGPT export and
Claude Code sessions from two machines), then times the real commands on them:

  scripts/bench.py                 2,000 conversations, in a temporary folder that is removed afterwards
  scripts/bench.py -n 500          a smaller archive
  scripts/bench.py --keep DIR      leave the archive in DIR to look at
  scripts/bench.py --json          print the numbers as JSON

Every time is the wall-clock time of the whole command, started as a new process, the way you would
run it. The text is random words with a natural frequency curve, so the index has common and rare terms.
"""
import argparse
import json
import os
import pathlib
import platform
import random
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import types

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'tests'))
import support  # noqa: E402  the builders for source files in the real formats

WORDS = (
    'the a to and of in is it for that you with on this be as are can if not use your or but at from by an '
    'will so when what all one have more which then there would only file run need just like time add each '
    'make way want new same should first set work data value error code line test list name case build start '
    'change check call return output input query index table row column search token tokenizer fts5 sqlite '
    'database schema migration backup restore server client proxy caddy nginx certificate renewal tls dns port '
    'docker compose container image volume network healthcheck restart service timer systemd cron journal log '
    'rust lifetime borrow struct trait async await future python asyncio task group gather exception typescript '
    'react component state hook css grid flex layout breakpoint media query git rebase merge branch commit push '
    'postgres explain analyze partial btree vacuum cache latency throughput memory cpu thread process signal '
    'kernel linux shell bash script variable path config yaml json toml parse format regex unicode accent '
    'diacritics ranking bm25 snippet highlight prefix phrase near match prompt model answer context window'
).split()
WEIGHTS = [1 / (i + 1) ** 0.9 for i in range(len(WORDS))]

# What a person would type: a common word, two words, a phrase, a rare word, and the filters.
QUERIES = [
    ['docker'], ['certificate renewal'], ['"partial btree"'], ['diacritics'], ['healthcheck', '--me'],
    ['tokenizer', '--claude'], ['lifetime borrow', '--source', 'chatgpt'], ['--raw', 'NEAR(caddy tls, 6)'],
    ['--raw', 'tokeni*'], ['vacuum', '--since', '2025-06-01', '--newest'],
]


def prose(rnd, low, high):
    return ' '.join(rnd.choices(WORDS, WEIGHTS, k=rnd.randint(low, high))).capitalize() + '.'


def title(rnd):
    return ' '.join(rnd.choices(WORDS[40:], k=rnd.randint(3, 6))).capitalize()


def day(i, total):
    """Spread the conversations over two years."""
    minutes = int(i / total * 730 * 24 * 60)
    d, rest = divmod(minutes, 24 * 60)
    y, doy = (2024, d) if d < 366 else (2025, d - 366)
    import datetime as dt
    date = dt.date(y, 1, 1) + dt.timedelta(days=doy)
    return f'{date} {rest // 60:02d}:{rest % 60:02d}'


def write_sources(ar, n, seed=7):
    """n conversations: 35% claude.ai, 25% ChatGPT, 40% Claude Code sessions on two machines."""
    rnd = random.Random(seed)
    n_web, n_gpt = n * 35 // 100, n * 25 // 100
    n_cc = n - n_web - n_gpt

    web = []
    for i in range(n_web):
        turns = []
        for t in range(rnd.choice((2, 4, 6, 8, 12, 16, 24))):
            turns.append(('human', prose(rnd, 8, 60)) if t % 2 == 0 else ('assistant', prose(rnd, 60, 420)))
        if i % 9 == 0 and len(turns) >= 4:  # an edited prompt: a second answer to an earlier turn
            turns.append(('human', prose(rnd, 8, 40), {'after': 1}))
            turns.append(('assistant', prose(rnd, 60, 300)))
        web.append(support.web_chat(f'bench/web/{i}', title(rnd), turns, day(i, n_web)))
    support.web_export(ar, web)

    gpt = []
    for i in range(n_gpt):
        turns = []
        for t in range(rnd.choice((2, 2, 4, 6, 10, 14))):
            turns.append(('user', prose(rnd, 8, 50)) if t % 2 == 0 else ('assistant', prose(rnd, 50, 380)))
        gpt.append(support.gpt_chat(f'bench/gpt/{i}', title(rnd), turns, day(i, n_gpt)))
    support.gpt_export(ar, gpt)

    for i in range(n_cc):
        s = support.Transcript(f'bench/cc/{i}', day(i, n_cc), title=title(rnd))
        for _ in range(rnd.choice((2, 3, 5, 8, 12, 20))):  # a prompt, then tool calls and an answer
            s.user(prose(rnd, 8, 60))
            for _ in range(rnd.randint(0, 4)):
                call = s.tool('Bash', command=' '.join(rnd.choices(WORDS[60:], k=rnd.randint(2, 7))))
                s.assistant(prose(rnd, 5, 30), call)
                s.result(call, '\n'.join(prose(rnd, 4, 16) for _ in range(rnd.randint(1, 30))))
            s.assistant(prose(rnd, 40, 300))
        s.into(ar, machine='desk' if i % 3 else 'laptop')
    return {'claude.ai': n_web, 'ChatGPT': n_gpt, 'Claude Code': n_cc}


def run(ar, *args):
    """Run one command as a new process; returns (seconds, output)."""
    env = {'HOME': str(ar.home), 'PATH': os.environ['PATH'], 'LANG': 'C.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1'}
    t = time.perf_counter()
    r = subprocess.run([sys.executable, str(ar.root / 'verbatim'), *args], capture_output=True, text=True, env=env)
    took = time.perf_counter() - t
    if r.returncode != 0:
        sys.exit(f'verbatim {" ".join(args)} exited {r.returncode}\n{r.stdout}\n{r.stderr}')
    return took, r.stdout


def folder_bytes(path):
    return sum(p.stat().st_size for p in pathlib.Path(path).rglob('*') if p.is_file())


def measure(base, n):
    ar = types.SimpleNamespace(home=base, root=base / 'verbatim', machine='desk')
    ar.sources = ar.root / 'sources'
    ar.root.mkdir(parents=True)
    shutil.copy2(REPO / 'verbatim.py', ar.root / 'verbatim.py')
    os.symlink('verbatim.py', ar.root / 'verbatim')
    support.write_json(ar.root / 'verbatim.config.json', {'user_name': 'Alex', 'hostnames': {platform.node(): 'desk'}})
    split = write_sources(ar, n)

    out = {'conversations': n, 'by_source': split, 'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version,
           'system': platform.system(), 'sources_mb': folder_bytes(ar.sources) / 1e6}
    out['first_build_s'], _ = run(ar, 'build')
    out['no_change_build_s'], text = run(ar, 'build')
    assert text.startswith('0 changed'), text

    one = next((ar.sources / 'claude-code' / 'desk').rglob('*.jsonl'))  # one session got longer
    with open(one, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'type': 'user', 'uuid': support.uid('bench/extra'), 'parentUuid': None, 'sessionId': one.stem,
                            'timestamp': '2026-01-01T00:00:00.000Z', 'message': {'role': 'user', 'content': 'one more line'}}) + '\n')
    out['one_changed_session_build_s'], text = run(ar, 'build')
    assert text.startswith('1 changed'), text
    out['full_rebuild_s'], _ = run(ar, 'build', '--full')
    out['check_s'], text = run(ar, 'check')
    assert 'SOUND' in text, text

    times = []
    for q in QUERIES:
        for _ in range(5):
            took, text = run(ar, 'search', *q)
            assert text.strip(), q
            times.append(took)
    out['searches'] = len(times)
    out['search_median_ms'] = statistics.median(times) * 1000
    out['search_slowest_ms'] = max(times) * 1000
    out['python_start_ms'] = statistics.median(
        (lambda t: (subprocess.run([sys.executable, '-c', 'pass']), time.perf_counter() - t)[1])(time.perf_counter())
        for _ in range(15)) * 1000

    db = sqlite3.connect(ar.root / 'verbatim.db')
    out['messages'] = db.execute('SELECT count(*) FROM messages').fetchone()[0]
    out['parts'] = db.execute('SELECT count(*) FROM parts').fetchone()[0]
    out['words'] = db.execute("SELECT sum(length(text) - length(replace(text, ' ', '')) + 1) FROM parts").fetchone()[0]
    db.close()
    out['database_mb'] = (ar.root / 'verbatim.db').stat().st_size / 1e6
    out['markdown_mb'] = folder_bytes(ar.root / 'chats') / 1e6
    out['markdown_files'] = sum(1 for _ in (ar.root / 'chats').rglob('*.md'))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-n', type=int, default=2000, help='how many conversations (default 2000)')
    ap.add_argument('--keep', metavar='DIR', help='build the archive in this empty folder and leave it there')
    ap.add_argument('--json', action='store_true', help='print the numbers as JSON')
    a = ap.parse_args()
    if a.keep:
        base = pathlib.Path(a.keep).resolve()
        if base.exists() and any(base.iterdir()):
            sys.exit(f'{base} is not empty')
        base.mkdir(parents=True, exist_ok=True)
        r = measure(base, a.n)
    else:
        with tempfile.TemporaryDirectory(prefix='verbatim-bench-') as tmp:
            r = measure(pathlib.Path(tmp).resolve(), a.n)
    if a.json:
        print(json.dumps(r, indent=2))
        return
    s = r['by_source']
    print(f"archive      {r['conversations']:,} conversations ({s['claude.ai']:,} claude.ai, {s['ChatGPT']:,} ChatGPT, "
          f"{s['Claude Code']:,} Claude Code)")
    print(f"             {r['messages']:,} messages, {r['parts']:,} parts, {r['words'] / 1e6:.1f} million words")
    print(f"sizes        sources {r['sources_mb']:.0f} MB, database {r['database_mb']:.0f} MB, "
          f"{r['markdown_files']:,} Markdown files {r['markdown_mb']:.0f} MB")
    print(f"first build  {r['first_build_s']:.1f} s")
    print(f"full rebuild {r['full_rebuild_s']:.1f} s   (build --full)")
    print(f"next build   {r['no_change_build_s'] * 1000:.0f} ms with nothing changed, "
          f"{r['one_changed_session_build_s'] * 1000:.0f} ms after one session grew")
    print(f"search       {r['search_median_ms']:.0f} ms median, {r['search_slowest_ms']:.0f} ms slowest, over {r['searches']} runs "
          f"of {len(QUERIES)} queries")
    print(f"             (starting Python alone takes {r['python_start_ms']:.0f} ms of that)")
    print(f"check        {r['check_s']:.1f} s")
    print(f"measured on  Python {r['python']}, SQLite {r['sqlite']}, {r['system']}")


if __name__ == '__main__':
    main()
