# Verbatim: how the README looks

Verbatim has no screen. It is a command, and what a reader needs to see is what the command prints. So the page shows real output and very little else.

## README images

- **One picture of a session: the hero.** A real terminal session on the demo archive, drawn as a flat terminal window: the characters and colours the terminal received, on an 88-column grid, in JetBrains Mono. No tilt, no glow, no shadow, no window buttons, nothing added on top. One hairline in GitHub's border colour (`#30363d` dark, `#d0d7de` light), corners rounded by 10 px, transparent outside. It ships as `hero-dark.webp` and `hero-light.webp`, lossless, drawn at twice the 840 px it is shown at, and switched with `<picture>` and `prefers-color-scheme`.
- **One diagram.** `collect-dark.svg` and `collect-light.svg`: flat boxes and straight lines showing how sessions and exports reach the archive. It says what no session can show at a glance.
- **Every other session is text.** A fenced `console` block with the real output, which a reader can select and a search engine can read. `tests/test_readme.py` runs each one again on the demo archive and fails when the page and the tool disagree. It also checks the text of the hero (`hero.txt`).
- **`social.png`** (1280x640): the dark ground `#0d1117`, the name and the one-sentence promise in JetBrains Mono, and the same real capture, straight on.

## Colour

Only the colours the tool itself prints: dates in cyan, matches in bold yellow, paths dimmed, titles bold. Dark `#0d1117` ground with `#e6edf3` text; light `#ffffff` ground with `#1f2328` text.

## Truth

The chats are invented (`scripts/demo-data.py`: a user called Alex, three machines, example.com). The commands and their output are real. No number is written into a picture.

## Rebuild

`make images` runs `docs/readme/src/build.py`. It builds the demo archive in a temporary folder, runs the commands in a real terminal 88 columns wide, and writes every file in this folder except this one. It needs `rsync`, `rsvg-convert`, ImageMagick and the JetBrains Mono font.
