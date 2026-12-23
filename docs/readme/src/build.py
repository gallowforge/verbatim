#!/usr/bin/env python3
"""Draw the README pictures from a real session on the demo data.

  docs/readme/src/build.py        (or: make images)

It builds the synthetic archive of scripts/demo-data.py in a temporary folder, runs the real commands
in a terminal 88 columns wide, and draws what that terminal received: the same characters, the same
colours, nothing added. Output, in docs/readme/:

  hero-dark.webp, hero-light.webp        the session, as a flat terminal window (shown 840 px wide)
  collect-dark.svg, collect-light.svg    how collection works across machines
  social.png                             1280x640: the name, the promise and the same capture

Needs rsync (the demo pulls two machines), rsvg-convert, ImageMagick and the JetBrains Mono font.
"""
import html
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
OUT = HERE.parent
sys.path.insert(0, str(REPO / 'tests'))
from support import in_terminal  # noqa: E402  runs a command with a real terminal as its output

COLUMNS = 88
PROMISE = ['Every conversation you have had with claude.ai, ChatGPT and Claude Code,',
           'kept word for word in one SQLite database you can search.']
# The session of the hero picture: one query that finds the same subject in all three kinds of source,
# then a word typed without its accents, asked of the answers only.
HERO = [['search', 'fts5 tokenizer', '-n', '3'], ['search', 'resume', '--claude']]
SOCIAL = [['search', 'fts5 tokenizer', '-n', '3']]

MONO = "'JetBrainsMono Nerd Font', 'JetBrains Mono', monospace"
SANS = "-apple-system, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
THEMES = {
    # ground, GitHub's border colour, text, dim text, dates, matches, soft fill, accent line
    'dark': dict(bg='#0d1117', border='#30363d', fg='#e6edf3', dim='#8b949e', date='#56d4dd', hit='#e3b341',
                 soft='#161b22', line='#8b949e'),
    'light': dict(bg='#ffffff', border='#d0d7de', fg='#1f2328', dim='#656d76', date='#1b7c83', hit='#9a6700',
                  soft='#f6f8fa', line='#656d76'),
}
# What the tool's escape codes mean (see search() in verbatim.py).
STYLES = {'36': 'date', '1': 'bold', '1;33': 'hit', '2': 'dim', '0': None}
FONT, CELL, LINE, PAD_X, PAD_TOP, PAD_BOTTOM = 15, 9.0, 22, 24, 20, 18  # JetBrains Mono is 0.6 em wide


# ---------------------------------------------------------------- the real session
def demo(tmp):
    """The demo archive, collected. Returns a function that runs one command in a terminal."""
    home = pathlib.Path(tmp) / 'alex'
    subprocess.run([sys.executable, str(REPO / 'scripts' / 'demo-data.py'), str(home)], check=True, capture_output=True)
    env = {'HOME': str(home), 'PATH': f'{home / ".demo" / "bin"}{os.pathsep}{os.environ["PATH"]}', 'LANG': 'C.UTF-8',
           'TERM': 'xterm-256color', 'TZ': 'UTC', 'PYTHONDONTWRITEBYTECODE': '1'}
    root = home / 'verbatim'
    subprocess.run([str(root / 'verbatim'), 'collect'], check=True, capture_output=True, env=env, cwd=root)
    return lambda args: in_terminal([str(root / 'verbatim'), *args], env, root, COLUMNS)


def spans(text):
    """Terminal output as lines of (characters, style)."""
    lines = []
    for raw in text.rstrip('\n').split('\n'):
        line, style = [], None
        for piece in re.split(r'(\x1b\[[0-9;]*m)', raw):
            code = re.fullmatch(r'\x1b\[([0-9;]*)m', piece)
            if code:
                style = STYLES[code.group(1)]
            elif piece:
                line.append((piece, style))
        if sum(len(t) for t, _ in line) > COLUMNS:
            sys.exit(f'a line is wider than the {COLUMNS} columns of the picture:\n{raw}')
        lines.append(line)
    return lines


def shown(command):
    """The command line as typed: an argument with a space in it is quoted."""
    return 'verbatim ' + ' '.join(f'"{a}"' if ' ' in a else a for a in command)


def session(run, commands):
    lines = []
    for command in commands:
        lines.append([('$ ', 'dim'), (shown(command), 'bold')])
        lines += spans(run(command))
    return lines


# ---------------------------------------------------------------- drawing
def terminal(lines, c, x=0, y=0, scale=1):
    """A flat terminal window as SVG: one hairline, round corners, the text on a 9 px grid."""
    width = PAD_X * 2 + COLUMNS * CELL
    height = PAD_TOP + len(lines) * LINE + PAD_BOTTOM
    out = [f'<g transform="translate({x} {y}) scale({scale})">',
           f'<rect x="0.5" y="0.5" width="{width - 1:g}" height="{height - 1:g}" rx="10" fill="{c["bg"]}" stroke="{c["border"]}"/>',
           f'<g font-family="{MONO}" font-size="{FONT}" fill="{c["fg"]}" xml:space="preserve">']
    for row, line in enumerate(lines):
        col, base = 0, PAD_TOP + row * LINE + 16
        for text, style in line:
            look = {'date': f' fill="{c["date"]}"', 'bold': ' font-weight="700"', 'hit': f' fill="{c["hit"]}" font-weight="700"',
                    'dim': f' fill="{c["dim"]}"', None: ''}[style]
            out.append(f'<text x="{PAD_X + col * CELL:g}" y="{base}"{look}>{html.escape(text)}</text>')
            col += len(text)
    return '\n'.join(out + ['</g>', '</g>']), width, height


def svg(body, width, height):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}" height="{height:g}" '
            f'viewBox="0 0 {width:g} {height:g}">\n{body}\n</svg>\n')


def raster(markup, path, zoom=2):
    """SVG to a lossless WebP or a PNG, at twice the size it is shown."""
    with tempfile.TemporaryDirectory() as tmp:
        src, png = pathlib.Path(tmp) / 'in.svg', pathlib.Path(tmp) / 'out.png'
        src.write_text(markup, encoding='utf-8')
        subprocess.run(['rsvg-convert', '-z', str(zoom), str(src), '-o', str(png)], check=True)
        if path.suffix == '.webp':
            subprocess.run(['magick', str(png), '-define', 'webp:lossless=true', '-define', 'webp:method=6', str(path)], check=True)
        else:
            subprocess.run(['magick', str(png), '-strip', '-define', 'png:compression-level=9', str(path)], check=True)


def social(lines):
    """1280x640 on the product's dark ground: the name, the promise, the capture straight on."""
    c = THEMES['dark']
    window, w, h = terminal(lines, c, 64, 226, 1152 / (PAD_X * 2 + COLUMNS * CELL))
    body = [f'<rect width="1280" height="640" fill="{c["bg"]}"/>',
            f'<text x="61" y="108" font-family="{MONO}" font-size="72" font-weight="700" fill="{c["fg"]}">Verbatim</text>']
    for i, line in enumerate(PROMISE):
        body.append(f'<text x="64" y="{158 + i * 34}" font-family="{MONO}" font-size="26" fill="{c["dim"]}">{html.escape(line)}</text>')
    return svg('\n'.join(body + [window]), 1280, 640)


def diagram(c):
    """How collection works across machines: flat boxes, straight lines, no decoration."""
    def box(x, y, w, title, sub, mono=True):
        return (f'<rect x="{x + .5}" y="{y + .5}" width="{w - 1}" height="63" rx="8" fill="{c["soft"]}" stroke="{c["border"]}"/>'
                f'<text x="{x + 16}" y="{y + 27}" font-weight="600" fill="{c["fg"]}">{html.escape(title)}</text>'
                f'<text x="{x + 16}" y="{y + 48}" font-size="12.5" fill="{c["dim"]}"'
                + (f' font-family="{MONO}"' if mono else '') + f'>{html.escape(sub)}</text>')

    def line(d):
        return f'<path d="{d}" fill="none" stroke="{c["line"]}" stroke-width="1.25"/>'

    def head(x, y, down=False):  # an arrow head whose tip is at x, y
        d = f'M{x - 4.5} {y - 8} L{x} {y} L{x + 4.5} {y - 8} Z' if down else f'M{x - 8} {y - 4.5} L{x} {y} L{x - 8} {y + 4.5} Z'
        return f'<path d="{d}" fill="{c["line"]}"/>'

    def label(x, y, text):
        return f'<text x="{x}" y="{y}" font-size="12.5" fill="{c["dim"]}">{html.escape(text)}</text>'

    lw, hub, inner, iw, right, rw = 220, 350, 366, 218, 640, 200
    parts = [f'<g font-family="{SANS}" font-size="14.5">',
             label(0, 14, 'Where your chats are'), label(hub, 14, 'One machine runs verbatim collect'), label(right, 14, 'What you use'),
             box(0, 30, lw, 'Laptop', '~/.claude/projects'),
             box(0, 110, lw, 'Desktop', '~/.claude/projects'),
             box(0, 214, lw, 'claude.ai export', 'data-…-batch-0000.zip'),
             box(0, 294, lw, 'ChatGPT export', 'conversations.json in a .zip', mono=False),
             f'<rect x="{hub + .5}" y="30.5" width="249" height="327" rx="8" fill="none" stroke="{c["border"]}"/>',
             box(inner, 46, iw, 'sources/', 'raw copies, never edited', mono=False),
             box(inner, 150, iw, 'verbatim.db', 'SQLite with an FTS5 index', mono=False),
             box(inner, 230, iw, 'chats/', 'one Markdown file per chat', mono=False),
             label(inner, 322, 'Runs on a timer. A source that'), label(inner, 340, 'did not change is skipped.'),
             # the two machines join and enter sources/ over SSH
             line(f'M{lw} 62 H250 M{lw} 142 H250 V62 M250 68 H{inner - 7}'), head(inner, 68), label(258, 58, 'rsync over SSH'),
             # the two exports join and enter sources/ through the inbox folder
             line(f'M{lw} 246 H290 M{lw} 326 H290 V92 H{inner - 7}'), head(inner, 92), label(300, 112, 'inbox/'),
             # sources/ feeds the database; the database and the Markdown copies are what you read
             line(f'M{inner + iw / 2} 110 V143'), head(inner + iw / 2, 150, down=True),
             line(f'M{inner + iw} 182 H{right - 7}'), head(right, 182),
             line(f'M{inner + iw} 262 H{right - 7}'), head(right, 262),
             box(right, 150, rw, 'verbatim search', 'stats, check, show'),
             box(right, 230, rw, 'Your editor or grep', 'plain files, synced anywhere', mono=False),
             '</g>']
    return svg('\n'.join(parts), 840, 358)


def main():
    for tool in ('rsync', 'rsvg-convert', 'magick', 'fc-list'):
        if not shutil.which(tool):
            sys.exit(f'{tool} is not installed; see the top of {pathlib.Path(__file__).name}')
    if 'JetBrainsMono' not in subprocess.run(['fc-list', ':', 'family'], capture_output=True, text=True).stdout.replace(' ', ''):
        sys.exit('the JetBrains Mono font is not installed; the pictures would be drawn in another face')
    with tempfile.TemporaryDirectory(prefix='verbatim-images-') as tmp:
        run = demo(tmp)
        hero, card = session(run, HERO), session(run, SOCIAL)
    for name, c in THEMES.items():
        window, w, h = terminal(hero, c)
        raster(svg(window, w, h), OUT / f'hero-{name}.webp')
        (OUT / f'collect-{name}.svg').write_text(diagram(c), encoding='utf-8')
    raster(social(card), OUT / 'social.png', zoom=1)
    (OUT / 'hero.txt').write_text('\n'.join(''.join(t for t, _ in line) for line in hero) + '\n', encoding='utf-8')
    for p in sorted(OUT.iterdir()):
        if p.is_file():
            print(f'{p.stat().st_size / 1024:7.1f} kB  {p.relative_to(REPO)}')


if __name__ == '__main__':
    main()
