# Verbatim

Every conversation you have had with claude.ai, ChatGPT and Claude Code, kept word for word in one SQLite database you can search.

[![CI](https://img.shields.io/github/actions/workflow/status/gallowforge/verbatim/ci.yml?branch=main&label=CI)](https://github.com/gallowforge/verbatim/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/gallowforge/verbatim)](https://github.com/gallowforge/verbatim/releases)
[![Licence](https://img.shields.io/github/license/gallowforge/verbatim)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.webp">
  <img src="docs/readme/hero-light.webp" alt="A terminal. The command verbatim search &quot;fts5 tokenizer&quot; lists three hits: one from a ChatGPT export, one from a claude.ai export and one from a Claude Code session on a laptop, each with its date, the matching words in context and the path of its Markdown file. A second search, for resume, finds an answer that contains the word résumé." width="840">
</picture>

[Quickstart](#quickstart) · [How it works](#how-it-works) · [Supported formats](docs/FORMATS.md) · [How it is tested](#how-it-is-tested) · [Limits](#limits)

## The problem

The answer you need is in a chat you had months ago, and you do not remember where. It may be on claude.ai, in ChatGPT, or in a Claude Code session on another machine. Each of them searches only itself. Claude Code deletes session files older than 30 days unless you change a setting, and a chat you delete on a website is gone.

Verbatim copies all of it into one folder on a machine you own and keeps it exactly as it was said: your words, the answers, the thinking, every tool call and its output, every edited prompt and regenerated answer. The text goes into one SQLite database with a full-text index, every chat also gets a Markdown file, and the raw files it copied are never edited. It is one Python file that uses only the standard library.

## One search across every source

The chats in this README are invented. `scripts/demo-data.py` builds a user called Alex with three machines, a claude.ai export and a ChatGPT export, and every session below is the real output of the real commands on that data. The tests run them again and compare, so the blocks cannot drift from the tool.

<!-- verified by tests/test_readme.py -->
```console
$ ./verbatim search "fts5 tokenizer" -n 3
2025-10-30 chatgpt-alex · Accent-insensitive search in SQLite [assistant/text]
   The simplest way is an FTS5 table whose tokenizer removes diacritics:  ```sql CREATE VIRTUAL TABLE docs USING fts5…
   chats/chatgpt-alex/2025/2025-10-30 Accent-insensitive search in SQLite [fa8d008d].md
2026-01-18 claude-web · Finding José when searching for jose [user/text]
   …Which FTS5 tokenizer should I use?
   chats/claude-web/2026/2026-01-18 Finding José when searching for jose [2577d174].md
2026-02-11 claude-code-laptop · Notes CLI: full-text search [assistant/text]
   …An FTS5 index over `notes(title, body)` with the `unicode61 remove_diacritics 2` tokenizer, so accents fold. 2…
   chats/claude-code-laptop/2026/2026-02-11 Notes CLI full-text search [990035b6].md
```

Each result is three lines: when and where it was said and by whom, the words around the match, and the file to open. Best match first. The filters ask the questions you actually have:

<!-- verified by tests/test_readme.py -->
```console
$ ./verbatim search healthcheck --me
2025-11-14 chatgpt-alex · Docker healthcheck: curl or wget? [user/text]
   Alpine-based image, no curl. What's the smallest healthcheck for a web app on port 8000?
   chats/chatgpt-alex/2025/2025-11-14 Docker healthcheck curl or wget [590919f7].md
2026-02-03 claude-code-server · Healthcheck for the app container [user/text]
   Now give the app container a healthcheck too. It serves /healthz on port 8000, and the image has…
   chats/claude-code-server/2026/2026-02-02 Healthcheck for the app container [5562fa10].md
2026-02-02 claude-code-server · Add a Postgres healthcheck to the compose stack [user/text]
   Add a healthcheck to Postgres in the compose stack so the app only starts once the database is…
   chats/claude-code-server/2026/2026-02-02 Add a Postgres healthcheck to the compose stack [17a85024].md
$ ./verbatim search --raw "NEAR(accent* fold*, 4)" --claude
2026-01-18 claude-web · Finding José when searching for jose [assistant/text]
   …Accents are folded first, then each English word is reduced to its stem.
   chats/claude-web/2026/2026-01-18 Finding José when searching for jose [2577d174].md
2026-02-11 claude-code-laptop · Notes CLI: full-text search [assistant/text]
   …An FTS5 index over `notes(title, body)` with the `unicode61 remove_diacritics 2` tokenizer, so accents fold. 2…
   chats/claude-code-laptop/2026/2026-02-11 Notes CLI full-text search [990035b6].md
```

| Flag | Keeps |
| --- | --- |
| `--me` | Only what you typed |
| `--claude` | Only the assistant's answers |
| `--talk` | Conversation only: no tool calls, tool output or thinking |
| `--source chatgpt` | Sources starting with that name: `claude-web`, `claude-code-<machine>`, `chatgpt-<account>` |
| `--since 2026-01-01` | Messages from that day on |
| `--newest` | Newest first instead of best first |
| `--raw` | FTS5 syntax as you type it: `NEAR`, `OR`, `NOT`, `prefix*`, `"an exact phrase"` |
| `-n 50` | More results (20 by default) |

Accents are folded, so `resume` finds résumé and `jose` finds José. In a terminal the matches are coloured and each snippet is cut to the width of the window; piped into another program the output is plain text.

## Collection that runs by itself

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/collect-dark.svg">
  <img src="docs/readme/collect-light.svg" alt="A diagram. On the left, a laptop and a desktop, each with a .claude/projects folder, and a claude.ai export and a ChatGPT export. The two machines are read with rsync over SSH and the two exports are dropped in the inbox folder. Both paths end in the sources folder on the one machine that runs verbatim collect. From there the tool fills verbatim.db, which verbatim search reads, and the chats folder of Markdown files, which any editor can read." width="840">
</picture>

One command does all of it. It copies the Claude Code sessions of this machine and of every machine you list, files whatever you dropped in `inbox/`, and imports only what changed:

<!-- verified by tests/test_readme.py -->
```console
$ ./verbatim collect
claude-code desktop: pulled from desktop-lan
claude-code laptop: pulled from laptop
claude-code server: pulled from local
inbox: chatgpt-export.zip → ChatGPT account "alex"
inbox: data-2026-03-14-09-30-00-batch-0000.zip → claude.ai export 2026-03-14-0930
10 changed, 0 removed, 0 unchanged sources
  chatgpt-alex: 5
  claude-code-desktop: 3
  claude-code-laptop: 2
  claude-code-server: 3
  claude-web: 4
$ ./verbatim build
0 changed, 0 removed, 10 unchanged sources
```

In the demo the laptop does not answer on its first address, so the second one is tried. A machine that is switched off is skipped and tried again on the next run. Nothing is ever deleted from the copies: when Claude Code prunes its old sessions, the archive still has them. Put the command on a timer (see the [quickstart](#quickstart)) and the archive stays current without you.

<!-- verified by tests/test_readme.py -->
```console
$ ./verbatim stats
chatgpt-alex           chats=5     messages=13     with-branches=1    2025-10-21 → 2026-01-27
claude-code-desktop    chats=3     messages=15     with-branches=0    2025-12-15 → 2026-01-09
claude-code-laptop     chats=2     messages=16     with-branches=0    2026-02-11 → 2026-03-05
claude-code-server     chats=3     messages=22     with-branches=0    2026-02-02 → 2026-03-12
claude-web             chats=4     messages=14     with-branches=1    2025-11-02 → 2026-02-21
claude-code-desktop    files=1 saved=1
flags: {'archived': 1, 'subagent': 1, 'tool_errors': 2}
```

## A Markdown copy of every chat

Every conversation is also one plain file, at `chats/<source>/<year>/<date> <title> [id].md`, with the facts about it at the top. You can read it, grep it and sync it with no tool at all. This is the start of the claude.ai chat found above:

<!-- verified by tests/test_readme.py: chats/claude-web/2026/2026-01-18 Finding José when searching for jose [2577d174].md -->
```markdown
---
title: "Finding José when searching for jose"
source: "claude-web"
id: "2577d174-f120-5210-a870-992a9d3161b1"
created: "2026-01-18T20:41:00.000Z"
updated: "2026-01-18T20:49:35.055Z"
url: "https://claude.ai/chat/2577d174-f120-5210-a870-992a9d3161b1"
messages: 6
branches: 1
---

# Finding José when searching for jose

### Alex · 2026-01-18 20:44

I have a notes table and want full-text search where 'jose' also finds 'José'. Which FTS5 tokenizer should I use?
```

Thinking, tool calls and tool output are folded away under a summary line. A prompt you edited and the answer it first got are kept, listed after the main line under "Other branches". `INDEX.md` lists every chat with a link, and `verbatim show 2577d174` prints the path of one.

## It tells you when it is safe to delete

Before you delete your history on a website, ask whether the archive really holds all of it. `verbatim check` first proves the database is sound (SQLite's own integrity check, the search index compared with the stored text, every Markdown copy present) and then compares the newest export of each account with what was imported:

<!-- verified by tests/test_readme.py -->
```console
$ ./verbatim check
Database (verbatim.db, 17 chats):
  SOUND: SQLite integrity check passed, the search index matches the stored text,
      and every Markdown copy is on disk

Safe-to-delete check (newest export vs what the archive holds):

  chatgpt-alex: export has 5 chats, archive has 5; newest export is 0 days old
      files: 0 referenced, 0 without the original file
      SAFE: every chat in the export is in the archive
  claude-web: export has 4 chats, archive has 4; newest export is 0 days old
      files: 0 referenced, 0 without the original file
      SAFE: every chat in the export is in the archive
```

It exits with status 1 when the database is damaged or a chat is missing, so a script can act on it. With a damaged database it refuses to call anything safe.

## A broken download costs nothing

Exports are large and downloads get cut short. Here a second ChatGPT export, whose `conversations.json` stops half way, and a zip from another service were dropped in the inbox:

<!-- verified by tests/test_readme.py: a damaged download -->
```console
$ ./verbatim collect
claude-code desktop: pulled from desktop-lan
claude-code laptop: pulled from laptop
claude-code server: pulled from local
inbox: could not import chatgpt-export-2.zip: conversations.json is cut off or damaged (Unterminated string starting at: line 1 column 6977 (char 6976)). It stays in the inbox; replace it with a fresh download.
inbox: left takeout.zip alone: a zip, but not an export this version reads (no conversations.json holding "chat_messages" for claude.ai or "mapping" for ChatGPT)
```

The command exits with status 1. Nothing from the broken file reached the archive, and the 17 chats already in it are untouched. The same rule holds everywhere: a source is read completely before anything it replaces is removed, and each source is imported inside its own transaction. [Supported formats](docs/FORMATS.md) lists what each importer reads and what it does with everything else.

## Why it is different

- **Word for word.** Nothing is summarised, corrected or dropped. Thinking, tool calls, tool output and abandoned branches are all kept. Text that Claude Code writes into your side of a session (system reminders, command output) is stored too, and only kept out of the search results and the Markdown.
- **The raw files are the archive.** Everything is copied into `sources/` and left alone. The database and the Markdown files are built from them, and `verbatim build --full` builds them again from nothing.
- **Nothing to install, nothing to run.** One Python file and the SQLite that Python ships with. No package, no service, no account, no container.
- **It stays on your machines.** Verbatim opens no network connection of its own. The only traffic is `rsync` over SSH between machines you listed. The one exception is the optional `mine.py`, which is off unless you set it up.
- **It does not lock you in.** The Markdown copies open in any text editor and the database in any SQLite client. Neither needs Verbatim.

## Quickstart

You need Python 3.9 or newer. Most Linux systems have it, and on macOS it comes with Apple's command line tools. Nothing else is installed.

```bash
git clone https://github.com/gallowforge/verbatim.git ~/verbatim
cd ~/verbatim
./verbatim collect
./verbatim search "words you remember"
```

The first `collect` imports this machine's Claude Code sessions from `~/.claude/projects`. If you do not use Claude Code it says so and carries on. Then add the rest:

1. **Website history.** Request an export in the settings of claude.ai (under Privacy) or ChatGPT (under Data controls). Move the zip you are sent into `~/verbatim/inbox/` and run `./verbatim collect` again. Do the same with each newer export: chats are never duplicated.
2. **Other machines.** Copy `verbatim.config.example.json` to `verbatim.config.json`. List each machine with the SSH names it answers to, and name the one machine that collects as the `hub`. This needs `rsync` and key-based SSH on both ends.
3. **Every hour.** Install the timer for your system.

```bash
# Linux (systemd)
mkdir -p ~/.config/systemd/user
cp contrib/systemd/verbatim-collect.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now verbatim-collect.timer
```

```bash
# macOS (launchd)
cp contrib/launchd/dev.gallowforge.verbatim.collect.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.gallowforge.verbatim.collect.plist
```

Both expect the repository at `~/verbatim`; change the one path in the file if yours is elsewhere. To type `verbatim` from any folder, link it into a folder on your `PATH`: `ln -s ~/verbatim/verbatim ~/.local/bin/verbatim`.

To try it on invented data first, without touching your own files:

```bash
python3 scripts/demo-data.py /tmp/verbatim-demo
cd /tmp/verbatim-demo/verbatim
export HOME=/tmp/verbatim-demo PATH=/tmp/verbatim-demo/.demo/bin:$PATH
./verbatim collect
./verbatim search "fts5 tokenizer"
```

The demo's `PATH` holds a stand-in for `ssh` that maps each demo machine to a local folder, so the real `collect` runs and no connection is made. It needs `rsync`. Close that shell when you are done.

**Coming from aih.** Verbatim was called aih before version 2. Pull the new version into the folder you already have. The `aih` command still works, and an existing `archive.db`, `aih.config.json` and the `AIH_*` environment variables are still read, so nothing has to be moved or rebuilt.

## How it works

`verbatim.py` turns every source into the same three kinds of row: conversations, messages (a tree, so edited prompts and regenerated answers survive as branches) and parts (text, thinking, tool calls, tool results, attachments). The parts feed an FTS5 index and the Markdown copies.

| Question | Method |
| --- | --- |
| Index | An FTS5 external-content table over part text and chat title, tokenizer `unicode61 remove_diacritics 2`. `system` parts are stored but never indexed. |
| Ranking | FTS5 `rank` (BM25), with a snippet of up to 18 tokens around the match. A chat matched only by its title is listed once, not once per message. |
| Queries | Each word is quoted and the words are ANDed, so punctuation in a query is safe. `--raw` passes FTS5 syntax through. |
| Incremental builds | Every source file is fingerprinted by size and modification time. Only changed sources are imported again, and a Markdown file is rewritten only when its text changed. |
| No loss on failure | A source is read completely before the rows it replaces are dropped, inside a savepoint. A full rebuild writes a new database beside the old one and swaps them only when every source was read. |
| Other machines | `rsync -a` over `ssh -o BatchMode=yes`, `*.jsonl` only, never `--delete`. Host names are tried in order until one answers. |
| Resumed sessions | An `owners` table maps each message to the first session that had it, so a resumed Claude Code session stores each message once. |
| Repeated exports | All ChatGPT exports of one account are merged by conversation id, newest copy first. claude.ai exports are merged the same way, later exports winning. |
| Deleted chats | claude.ai exports still list chats you deleted, as empty shells. They are not imported and their ids are remembered. |
| One writer | With `hub` set, any other machine refuses `collect` and `build` unless you pass `--force`. It can still search a synced copy, which is opened read-only. |

<details>
<summary><b>Commands</b></summary>
<br>

| Command | What it does |
| --- | --- |
| `verbatim collect [--quiet]` | Copy Claude Code sessions from every machine, file the inbox, import what changed |
| `verbatim build [--full]` | Import changed sources, or rebuild everything from `sources/` with `--full` |
| `verbatim search "words"` | Ranked full-text search, with the flags listed above |
| `verbatim show <id>` | Print the path of a chat's Markdown file, from the first characters of its id |
| `verbatim stats` | Chats, messages, branches and date range per source |
| `verbatim check` | Is the database sound, and is every chat of the newest export in it? |
| `verbatim ingest [dir]` | Unpack bundles of original claude.ai uploads (see [Supported formats](docs/FORMATS.md)) |
| `mine.py run [N]`, `mine.py status` | Optional fact mining, and its progress |

Every command exits with status 0 on success, 1 when something could not be done, and 2 for a command line it does not understand. You can also query the database directly, for example the ten longest Claude Code sessions:

```bash
sqlite3 verbatim.db "SELECT title, n_messages FROM conversations WHERE source LIKE 'claude-code-%' ORDER BY n_messages DESC LIMIT 10"
```

</details>

<details>
<summary><b>Database schema</b></summary>
<br>

| Table | Holds |
| --- | --- |
| `conversations` | One row per chat: source, title, created, updated, model, URL, Markdown path, message and branch counts, flags, extra (JSON) |
| `messages` | The message tree: id, parent, role, created, and whether it is on the main line |
| `parts` | The text, one row per block: `text`, `thinking`, `tool_use`, `tool_result`, `attachment`, `system` |
| `files` | Uploaded and generated files, and where the original is stored when there is one |
| `parts_fts` | The FTS5 index over part text and chat title |
| `units`, `owners` | Source fingerprints for incremental builds, and the first owner of each message |

</details>

<details>
<summary><b>Configuration</b></summary>
<br>

Everything works without a config file. For several machines or for mining, copy `verbatim.config.example.json` to `verbatim.config.json`.

| Key | Default | Meaning |
| --- | --- | --- |
| `user_name` | `You` | Heading for your messages in the Markdown files |
| `machines` | this machine only | Machine name to SSH names, tried in order. `"name:/a/path/"` reads another folder on that machine |
| `hostnames` | none | What a machine calls itself (its hostname) to the name you gave it, so the local machine is read directly |
| `hub` | none | The only machine allowed to write |
| `inbox` | `inbox/` in the archive | Where exports are dropped |
| `big_session_mb`, `big_session_hold_hours` | 20, 6 | A session file larger than this that is still growing is imported at most this often |
| `mining.*` | see the example | Settings for `mine.py` |

| Environment variable | Meaning |
| --- | --- |
| `VERBATIM_HOME` | The archive folder, when it should not be the folder that holds `verbatim.py` |
| `VERBATIM_CONFIG` | Another config file |
| `VERBATIM_INBOX` | Another inbox folder |
| `CLAUDE_CONFIG_DIR` | Honoured: this machine's sessions are read from `projects` inside it |
| `NO_COLOR`, `CLICOLOR_FORCE` | Turn colour off, or on when piping |

</details>

<details>
<summary><b>Optional fact mining, and what leaves your machine</b></summary>
<br>

`mine.py` is separate and off unless you set it up. It reads only your own messages, asks one model to extract dated facts and a second one to check them against a Markdown profile you maintain, and writes new facts and real conflicts as notes for you to review. It never edits the profile. It is the one part that sends text to a model, through the Claude Code command line tool, which you must have installed for it.

Everything else stays on your machines. The `.gitignore` blocks the database, `chats/`, `sources/`, `inbox/`, `mining/` and your config, so a fork of this repository cannot carry an archive with it. [`CLAUDE.md`](CLAUDE.md) is a note for coding agents working in an archive folder: treat it as evidence, never edit `sources/`, never publish it.

</details>

## Measured

On a synthetic archive of 2,000 conversations in the three real formats (700 claude.ai, 500 ChatGPT, 800 Claude Code sessions; 49,509 messages, 4.8 million words), on a desktop PC, with Python 3.14 and SQLite 3.54:

| What | Result |
| --- | --- |
| First import of everything | 6.6 to 7.0 s |
| Full rebuild (`build --full`) | 6.4 to 6.7 s |
| `collect` or `build` with nothing changed | 0.05 s |
| `build` after one session grew | 0.07 to 0.09 s |
| `search`, the whole command | 50 to 53 ms median, 69 ms slowest, over 50 runs of 10 different queries |
| `check` | 0.6 s |
| Size on disk | sources 54 MB, database 76 MB, Markdown copies 27 MB |

Every time is the wall-clock time of the whole command, started as a new process; the ranges are three runs. `make bench` writes the archive and prints these numbers for your machine.

## How it is tested

One command runs everything CI runs:

```bash
make verify
```

It compiles every Python file and runs the 455 tests below with every warning turned into an error. The tests use only the standard library. Each one builds a throwaway archive from invented files in the real formats and runs the real commands on it.

| Suite | Tests | What it proves | Command |
| --- | --- | --- | --- |
| claude.ai importer | 20 | Text, thinking, tool calls, attachments, file references, branches, deleted chats, exports with and without parent ids | `python3 -m unittest discover -s tests -p test_claude_web.py` |
| ChatGPT importer | 19 | The `mapping` tree, regenerated answers, code and its output, images, split and repeated exports, two accounts | `python3 -m unittest discover -s tests -p test_chatgpt.py` |
| Claude Code importer | 19 | Sessions, subagents, pasted images, system noise, resumed sessions, titles | `python3 -m unittest discover -s tests -p test_claude_code.py` |
| Build | 22 | Collecting twice changes nothing, changed sources only, removed sources, the atomic full rebuild, upgrades of an old database | `python3 -m unittest discover -s tests -p test_build.py` |
| Damage | 29 | Truncated exports, damaged zips, what lies beside them, unknown formats, half an emoji, cut-off lines, a missing parent, a broken config | `python3 -m unittest discover -s tests -p test_damage.py` |
| Markdown copy | 13 | Front matter, folding, branches, renamed chats, links to files, unsafe titles | `python3 -m unittest discover -s tests -p test_markdown.py` |
| Search | 41 | Matching, BM25 order, title matches, quoting, FTS5 syntax, every filter, colour, terminal width, read-only copies | `python3 -m unittest discover -s tests -p test_search.py` |
| Check | 15 | Safe and not safe, the integrity check, a damaged index, a missing Markdown file, a damaged database file | `python3 -m unittest discover -s tests -p test_check.py` |
| Collect | 37 | This machine, other machines over a stand-in SSH, fallback names, the hub rule, every kind of file in the inbox | `python3 -m unittest discover -s tests -p test_collect.py` |
| Names and upgrade | 14 | `verbatim` and `aih` are one program; an archive made by aih keeps working, files and settings included | `python3 -m unittest discover -s tests -p test_rename.py` |
| End to end | 31 | The whole demo: three machines, two exports, every command | `python3 -m unittest discover -s tests -p test_demo.py` |
| This README | 14 | Every session, count and link on this page, against the tool and the files | `python3 -m unittest discover -s tests -p test_readme.py` |
| Whole records | 38 | Every field, database row and Markdown line of chats that use everything in each format | `python3 -m unittest discover -s tests -p test_records.py` |
| Whole outputs | 88 | What every command prints, line by line, and each decision of an import at its boundary | `python3 -m unittest discover -s tests -p test_output.py` |
| Mining | 24 | `mine.py` against a stand-in for the model: what is sent, what is never sent, what is written | `python3 -m unittest discover -s tests -p test_mine.py` |
| Shipped files | 17 | The systemd units (checked by `systemd-analyze` where it exists), the launchd agent, the example config, the launchers, the sandbox of the mutation run | `python3 -m unittest discover -s tests -p test_contrib.py` |
| Helpers | 14 | File names, fences, time stamps, fingerprints, the SQLite check | `python3 -m unittest discover -s tests -p test_helpers.py` |

[CI](https://github.com/gallowforge/verbatim/actions/workflows/ci.yml) runs `make verify` on Linux with the oldest supported Python and the newest, and on macOS with the Python that macOS ships.

## Limits

- **Platforms.** Developed and proven on Linux (x86-64), where the suite passes on Python 3.9 to 3.15. On macOS (Apple silicon) the same suite passes in CI with the Python and `rsync` that macOS ships and nothing installed. The launchd agent is parsed and its command run in the tests, and has not been loaded on a Mac. Windows is not supported: the launchers are symbolic links and collection uses `rsync` and SSH. Under WSL it is a Linux program; that is not tested.
- **SQLite.** It needs SQLite 3.27 or newer with FTS5 inside Python, which is what Python has shipped for years. If yours lacks it, the first command says so. The suite ran on SQLite 3.50 to 3.54; older ones are covered by that rule, not by a test run.
- **Formats.** The vendors do not version their exports and can change them without notice. Verbatim reads the structures in [Supported formats](docs/FORMATS.md), tested on invented files in those structures. A file in another structure is refused by name and nothing is lost, but it is not imported until Verbatim learns it. Team and Enterprise ChatGPT exports are not tested.
- **Files and images.** A claude.ai export does not contain the files you uploaded, only their names. Images in Claude Code sessions and files inside a ChatGPT export are kept. The contents of images are not searched.
- **Not imported.** claude.ai projects and memories, ChatGPT custom instructions, shared links and feedback. They stay in `sources/` as the vendor wrote them.
- **Claude Code branches.** A session you rewound is read as one straight line. Abandoned turns are kept but not marked.
- **Search.** It matches whole words, with accents folded. There is no stemming, no typo tolerance and no search by meaning. Languages written without spaces between words are indexed as runs of characters and search poorly.
- **Change detection.** A source file is judged by its size and modification time. A change that alters neither is missed until `verbatim build --full`.
- **One writer.** It is a personal archive on one machine, not a server. There are no accounts and no locking between machines beyond the `hub` rule.
- **Not encrypted.** The database, the Markdown files and the raw copies are plain files holding private conversations. Keep them on an encrypted disk and out of any public sync.
- **Deleted chats.** A claude.ai chat you deleted is kept out of the archive, but the export zip you dropped stays in `inbox/.imported/` for 30 days before it is removed.
- **Scale.** The figures above are for 2,000 conversations. Larger archives work the same way; the largest one measured for this page had 8,000 conversations (203,623 messages, a 313 MB database): a full rebuild took 30 s and a search 68 ms.

## Security, changelog, licence

[CONTRIBUTING.md](CONTRIBUTING.md) says how to set up a clone, run the tests and send a change. Report a vulnerability as described in [SECURITY.md](SECURITY.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md). The licence is [MIT](LICENSE).

Made by [Ali Husain](https://gallowforge.dev).
